"""Azure DNS selbst einrichten — Anmeldung des Admins, Einrichtung und Erneuerung der DNS-App.

Der Admin klickt unter Let's Encrypt „Azure DNS einrichten“, meldet sich einmal bei Microsoft an
und wählt die Zone. Die Anwendung legt dann selbst an (REST-Aufrufe im Katalog,
``dns_provider.azure_einrichtung``):

* eine App-Registrierung ``<Name der Anwendung> - AzureDNS`` mit eigenem Zertifikat, kein
  Geheimnis (``anzeigename``; der Name kommt aus ``config.DNS_APP_BASISNAME``, sonst
  ``GATEWAY_NAME``);
* ihren Dienstprinzipal;
* die Rolle „DNS Zone Contributor“ NUR auf der gewählten Zone.

Danach trägt es die Felder des Providers ein (Anmeldung ``zertifikat``) und testet.

WIEDERERKENNEN ÜBER DIE ID, NICHT ÜBER DEN NAMEN
------------------------------------------------
Der Name folgt dem Namen der Anwendung und kann sich ändern. Erneutes Einrichten sucht deshalb
zuerst die gespeicherte App (``AZURE_DNS_APP_OBJEKT_ID`` + ``DNS01_AZURE_CLIENT_ID``, gleicher
Tenant) und gibt ihr den aktuellen Namen; erst dann sucht der Katalog nach dem Namen. Ohne
gespeicherte App wird eine gleichnamige fremde App NICHT übernommen: Der Katalog ersetzte ihre
Zertifikate, und die Anwendung, der sie gehört, verlöre ihren DNS-Zugang (``_eigene_app``).

ANMELDUNG (PKCE, delegiert, hier und nicht im Katalog — sie gehört zur Anwendung)
-------------------------------------------------------------------------------
Client ist die Microsoft-App „Microsoft Graph Command Line Tools“
(``pkce._FALLBACK_CLIENT_ID``), Authority ``organizations``, Rückadresse ``REDIRECT_URI`` =
``http://localhost`` ohne Pfad (nur das kennt deren Registrierung; ein Pfad führt zu
AADSTS50011). Der Admin kopiert die Adresse aus dem Anmeldefenster und fügt sie ein. Die Zone
kann in einem anderen Tenant liegen als die Post.

* Authorize mit den Scopes BEIDER Ressourcen (ARM und Graph): Das holt die Zustimmung für beide
  in einem Dialog.
* Code einlösen nur mit dem ARM-Scope: Mehrere Ressourcen in einer Token-Anfrage lehnt Entra
  mit AADSTS28000 ab.
* Das Graph-Token danach per Refresh-Token derselben Client-ID, im Tenant aus dem ``tid``-Claim
  des ARM-Tokens.

Die Tokens liegen nur im Speicher dieses Prozesses (``_vorgaenge``, 20 Minuten), nie auf der
Platte und nie im Protokoll. Das Refresh-Token wird nach dem einen Abruf verworfen.

EINRICHTEN IM HINTERGRUND
-------------------------
Einrichten dauert mit Test bis zu drei Minuten. ``einrichten_starten`` startet es in einem Thread
und antwortet sofort; ``einrichten_stand`` liefert Zwischenstand und Ergebnis. Eine Anfrage, die
so lange offen bleibt, reißt auf Mobilgeräten ab, während der Server weiterarbeitet.

ERNEUERUNG (ohne Admin, im Tageslauf des Zeitplaners)
----------------------------------------------------
Läuft das Zertifikat der DNS-App in höchstens ``ERNEUERN_AB_TAGEN`` Tagen ab: neues Zertifikat,
Graph ``addKey`` mit dem ALTEN Schlüssel als Besitznachweis, neues PEM speichern, keyId des alten
merken. Entfernt (``removeKey``) wird das alte erst im NÄCHSTEN Tageslauf mit dem neuen
Schlüssel: Direkt nach addKey lehnt Graph ein Token aus dem neuen Schlüssel noch mit 401 ab
(gemessen). Scheitert das Entfernen, wird es am nächsten Tag wiederholt. Jeder Fehler steht in
``AZURE_DNS_APP_LAUF`` und färbt die Anzeige gelb (``zustand``).

Abhängigkeiten: ``tls_vertrauen`` ist optional
(``_tls_pruefung``), ``config.DNS_APP_BASISNAME`` optional (``basisname``); vorausgesetzt werden
``settings_store`` (get/update, MASK, SECRET_KEYS), ``pkce`` (_FALLBACK_CLIENT_ID,
generate_pkce_pair), ``tls_acme_dns`` (namen_aus, provider_aus_einstellungen) und ``dns_provider``.
"""
from __future__ import annotations

import base64
import datetime as _dt
import json
import logging
import re
import secrets
import threading
import time
import urllib.parse

import httpx

import settings_store

log = logging.getLogger(__name__)

ARM_SCOPE = "https://management.azure.com/user_impersonation"
GRAPH_SCOPE = "https://graph.microsoft.com/Application.ReadWrite.All"
# Authorize: beide Ressourcen → eine Zustimmung für beide.
SCOPES_AUTHORIZE = f"{ARM_SCOPE} {GRAPH_SCOPE} offline_access openid profile"
# Code einlösen: NUR eine Ressource, sonst AADSTS28000.
SCOPES_EINLOESEN = f"{ARM_SCOPE} offline_access"
# Zweites Token per Refresh-Token.
SCOPES_GRAPH = f"{GRAPH_SCOPE} offline_access"
LOGIN = "https://login.microsoftonline.com"
REDIRECT_URI = "http://localhost"
AUTHORITY = "organizations"  # Heimat-Tenant des Kontos; für andere Tenants siehe tenant_angabe

SITZUNG_TTL = 600            # Anmeldefenster offen bis zum Einfügen
VORGANG_TTL = 20 * 60        # Tokens im Speicher; Microsoft stellt sie für 60–90 min aus
ERNEUERN_AB_TAGEN = 30
LAUFZEIT_TAGE = 365
TEST_FRIST_S = 120           # Rolle repliziert: gemessen sofort, trotzdem bis 2 min wiederholen
TEST_ABSTAND_S = 10
ZEITLIMIT = 30.0

# Einstellungen, die nur die Einrichtung schreibt (keine Eingabefelder).
OBJEKT_ID = "AZURE_DNS_APP_OBJEKT_ID"
KEY_ID = "AZURE_DNS_APP_KEY_ID"
KEY_ALT = "AZURE_DNS_APP_KEY_ALT"
LAUF = "AZURE_DNS_APP_LAUF"


def _feld(f: str) -> str:
    return f"DNS01_AZURE_{f.upper()}"


class TenantUngueltig(ValueError):
    """Die Angabe ist weder eine Tenant-ID noch eine Domäne."""


class AnmeldungAbgelaufen(RuntimeError):
    """Sitzung oder Vorgang nicht (mehr) da — der Admin meldet sich einfach erneut an."""


# ── Anmeldung (PKCE) ─────────────────────────────────────────────────────────

_sitzungen: dict[str, dict] = {}
_vorgaenge: dict[str, dict] = {}


def _aufraeumen() -> None:
    jetzt = time.monotonic()
    for s in [s for s, v in _sitzungen.items() if jetzt - v["angelegt"] > SITZUNG_TTL]:
        del _sitzungen[s]
    for s in [s for s, v in _vorgaenge.items() if jetzt - v["angelegt"] > VORGANG_TTL]:
        del _vorgaenge[s]


def client_id() -> str:
    import pkce
    return pkce._FALLBACK_CLIENT_ID


_TENANT = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
                     r"|(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")


def tenant_angabe(wert: str) -> str:
    """Eingabe des Admins → Tenant-ID oder Domäne für die Anmeldeadresse; leer = Heimat-Tenant des Kontos.

    „organizations“ meldet immer im Heimat-Tenant an. Wer im Tenant der Zone nur Gast ist, muss dessen Kennung in
    der Adresse nennen (Microsoft Learn, „OAuth 2.0 authorization code flow“: „you must provide the tenant
    identifier to sign them into the resource tenant“). Der Wert landet im Pfad der Anmeldeadresse, deshalb die
    enge Prüfung."""
    t = (wert or "").strip().lower()
    if t and not _TENANT.fullmatch(t):
        raise TenantUngueltig("Das ist weder eine Tenant-ID noch eine Domäne. Die Tenant-ID steht im Azure-Portal "
                              "unter Microsoft Entra ID → Übersicht.")
    return t


# Was Microsoft bei der Anmeldung im Tenant der Zone meldet, und was der Admin tun kann. Codes und Bedeutung:
# Microsoft Learn, „Microsoft Entra authentication and authorization error codes“.
_ANMELDEFEHLER = (
    (("AADSTS65001", "AADSTS90094"),
     "In diesem Tenant fehlt die Zustimmung zu „Microsoft Graph Command Line Tools“. Dort muss sich einmal ein "
     "Administrator (z. B. „Cloudanwendungsadministrator“) anmelden und zustimmen."),
    (("AADSTS65004",), "Die Zustimmung wurde abgelehnt. Ohne sie kann die Anwendung im Tenant nichts anlegen."),
    (("AADSTS50020", "AADSTS90072"),
     "Dieses Konto gibt es im gewählten Tenant nicht. Ein Konto dieses Tenants verwenden oder sich dort als Gast "
     "einladen lassen."),
    (("AADSTS90002",), "Diesen Tenant gibt es nicht. Bitte Tenant-ID oder Domäne prüfen."),
    (("AADSTS53003",), "Eine Richtlinie für bedingten Zugriff in diesem Tenant verhindert die Anmeldung."),
)


def anmeldefehler_text(beschreibung: str) -> str:
    """Verständlicher Satz zu einer Fehlerbeschreibung von Microsoft; "" = unbekannt, dann gilt deren Wortlaut."""
    gefunden = set(re.findall(r"AADSTS\d+", beschreibung or ""))
    return next((text for codes, text in _ANMELDEFEHLER if gefunden & set(codes)), "")


def anmeldung_starten(redirect_uri: str = REDIRECT_URI, tenant: str = "") -> str:
    """Neue Anmeldesitzung → Anmeldeadresse für das Fenster. `tenant`: Tenant der DNS-Zone, wenn er nicht der
    Heimat-Tenant des Kontos ist. Fehlt dort die Zustimmung, fragt Microsoft sie in demselben Fenster ab."""
    import pkce
    authority = tenant_angabe(tenant) or AUTHORITY
    _aufraeumen()
    state = secrets.token_urlsafe(24)
    verifier, challenge = pkce.generate_pkce_pair()
    _sitzungen[state] = {"verifier": verifier, "redirect_uri": redirect_uri, "authority": authority,
                         "angelegt": time.monotonic()}
    params = {"client_id": client_id(), "response_type": "code", "redirect_uri": redirect_uri,
              "scope": SCOPES_AUTHORIZE, "state": state, "code_challenge": challenge,
              "code_challenge_method": "S256", "prompt": "select_account"}
    return f"{LOGIN}/{authority}/oauth2/v2.0/authorize?" + urllib.parse.urlencode(params)


def _tls_pruefung():
    """Vertrauensanker für ausgehende Verbindungen: ``tls_vertrauen.client_kontext()``, wo die
    Anwendung es hat, sonst die Vorgabe von httpx (certifi). Geprüft wird in beiden Fällen."""
    try:
        import tls_vertrauen
    except ImportError:
        return True
    return tls_vertrauen.client_kontext()


def _verbindung(client: httpx.Client | None) -> httpx.Client:
    if client is not None:
        return client
    return httpx.Client(timeout=ZEITLIMIT, verify=_tls_pruefung())


def _token_fehler(r: httpx.Response, was: str):
    from dns_provider.azure_einrichtung import EinrichtungFehler
    try:
        d = r.json()
    except ValueError:
        d = {}
    beschreibung = str(d.get("error_description") or d.get("error") or f"HTTP {r.status_code}")
    # Erste Zeile genügt (AADSTS-Code und Satz); Trace- und Korrelations-IDs nur in der Rohausgabe.
    return EinrichtungFehler(anmeldefehler_text(beschreibung)
                             or f"{was}: Microsoft meldet {beschreibung.splitlines()[0][:240]}",
                             f"HTTP {r.status_code}: {beschreibung[:600]}")


def _claims(token: str) -> dict:
    """Inhalt eines JWT OHNE Prüfung der Signatur — nur, um den Tenant (tid) zu lesen."""
    try:
        teil = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4)))
    except (IndexError, ValueError):
        return {}


def anmeldung_einloesen(code: str, state: str, *, client: httpx.Client | None = None) -> dict:
    """Code einlösen (nur ARM-Scope), dann Graph-Token per Refresh-Token im Tenant aus ``tid``.
    → {vorgang, tenant}. Wirft AnmeldungAbgelaufen oder EinrichtungFehler."""
    from dns_provider.azure_einrichtung import EinrichtungFehler
    _aufraeumen()
    sitzung = _sitzungen.pop(state, None)
    if sitzung is None:
        raise AnmeldungAbgelaufen("Anmeldesitzung abgelaufen — bitte erneut auf „Azure DNS einrichten“ klicken.")
    c = _verbindung(client)
    try:
        r = c.post(f"{LOGIN}/{sitzung['authority']}/oauth2/v2.0/token", data={
            "client_id": client_id(), "grant_type": "authorization_code", "code": code,
            "redirect_uri": sitzung["redirect_uri"], "code_verifier": sitzung["verifier"],
            "scope": SCOPES_EINLOESEN})
        if r.status_code >= 400 or "access_token" not in _json(r):
            raise _token_fehler(r, "Anmeldung bei Azure")
        arm = _json(r)
        tenant = str(_claims(arm["access_token"]).get("tid") or "")
        if not tenant or not arm.get("refresh_token"):
            raise EinrichtungFehler("Anmeldung bei Azure: Die Antwort enthält keinen Tenant bzw. kein "
                                    "Refresh-Token. Bitte erneut anmelden.")
        r = c.post(f"{LOGIN}/{urllib.parse.quote(tenant)}/oauth2/v2.0/token", data={
            "client_id": client_id(), "grant_type": "refresh_token",
            "refresh_token": arm["refresh_token"], "scope": SCOPES_GRAPH})
        if r.status_code >= 400 or "access_token" not in _json(r):
            raise _token_fehler(r, "Anmeldung bei Microsoft Graph")
        graph = _json(r)["access_token"]
    finally:
        if client is None:
            c.close()
    vorgang = secrets.token_urlsafe(18)
    _vorgaenge[vorgang] = {"arm": arm["access_token"], "graph": graph, "tenant": tenant,
                           "angelegt": time.monotonic(), "zonen": []}
    log.info("Azure-DNS-Einrichtung: Admin angemeldet (Tenant %s), Rechte im ARM-Token: %s",
             tenant, arm.get("scope") or "?")
    return {"vorgang": vorgang, "tenant": tenant}


def _json(r: httpx.Response) -> dict:
    try:
        d = r.json()
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _vorgang(vorgang: str) -> dict:
    _aufraeumen()
    v = _vorgaenge.get(vorgang or "")
    if v is None:
        raise AnmeldungAbgelaufen("Die Anmeldung bei Azure ist abgelaufen — bitte erneut auf "
                                  "„Azure DNS einrichten“ klicken.")
    return v


def vorgang_verwerfen(vorgang: str) -> None:
    _vorgaenge.pop(vorgang or "", None)


# ── Zonen ────────────────────────────────────────────────────────────────────

def hostname() -> str:
    """Der Name, für den die Zone gesucht und nach dem die App benannt wird: der erste Name unter
    Let's Encrypt (ohne ``*.``), sonst der öffentliche Hostname. Beide gehen durch
    ``tls_acme_dns.namen_aus`` — ein ungültiger Wert ergibt "" statt eines Namens, der als
    App-Name bei Microsoft landet."""
    import tls_acme_dns
    namen: list[str] = []
    for schluessel in ("LE_DOMAIN", "PUBLIC_HOSTNAME"):
        try:
            namen = tls_acme_dns.namen_aus(settings_store.get(schluessel) or "")
        except ValueError:
            namen = []
        if namen:
            break
    name = namen[0] if namen else ""
    return name[2:] if name.startswith("*.") else name


def _andere_tenants(v: dict, c: httpx.Client) -> list[dict]:
    """Weitere Tenants des Kontos zur Auswahl. Scheitert die Abfrage, bleibt das Eingabefeld."""
    from dns_provider import azure_einrichtung as ae
    try:
        return [t for t in ae.tenants(v["arm"], client=c) if t["id"].lower() != v["tenant"].lower()]
    except (ae.EinrichtungFehler, httpx.HTTPError, ValueError) as exc:
        log.info("Azure-DNS-Einrichtung: weitere Tenants nicht lesbar: %s", exc)
        return []


def zonen(vorgang: str, *, client: httpx.Client | None = None) -> dict:
    """Alle DNS-Zonen, die der Admin sieht, und die Zone, die den Namen abdeckt. → {zonen, vorschlag, andere_tenants}"""
    from dns_provider import azure_einrichtung as ae
    v = _vorgang(vorgang)
    c = _verbindung(client)
    try:
        liste = ae.dns_zonen(v["arm"], client=c)
        treffer = ae.zone_vorschlagen(liste, hostname())
        # Keine passende Zone: Sie liegt wohl in einem anderen Tenant.
        andere = [] if treffer else _andere_tenants(v, c)
    finally:
        if client is None:
            c.close()
    v["zonen"] = liste
    return {"andere_tenants": andere, "zonen": sorted(liste, key=lambda z: z["name"]), "vorschlag": (treffer or {}).get("id", ""),
            "hostname": hostname(), "tenant": v["tenant"]}


def fehlerantwort(d: dict) -> dict:
    """Antwort mit HTTP-Fehlerstatus für die Oberfläche. Deren gemeinsame Abruffunktionen (common.js) lesen den Text aus
    ``error``; ohne ihn stünde dort nur „HTTP 404“ statt des Satzes in ``meldung``."""
    return {**d, "ok": False, "error": d.get("meldung") or "Die Einrichtung ist gescheitert."}


def rueckadresse_einloesen(url: str) -> tuple[dict, int]:
    """Eingefügte Rückadresse → (Antwort für die Oberfläche, HTTP-Status). Wirft wie ``anmeldung_einloesen`` und
    ``zonen``. Passt keine Zone, nennt ``andere_tenants`` die übrigen Tenants des Kontos."""
    params = urllib.parse.parse_qs(urllib.parse.urlparse((url or "").strip()).query)
    if params.get("error"):
        roh = params.get("error_description", [""])[0]
        return {"ok": False, "meldung": anmeldefehler_text(roh) or f"Microsoft meldet: {params['error'][0]}",
                "output": roh}, 400
    code, state = params.get("code", [""])[0], params.get("state", [""])[0]
    if not code or not state:
        return {"ok": False, "meldung": "Die Adresse enthält keinen Code. Bitte die komplette Adresse aus der "
                "Adressleiste des Anmeldefensters kopieren (http://localhost/?code=…&state=…)."}, 400
    vorgang = anmeldung_einloesen(code, state)["vorgang"]
    z = zonen(vorgang)
    if not z["zonen"]:
        vorgang_verwerfen(vorgang)
        return {"ok": False, "andere_tenants": z["andere_tenants"], "tenant": z["tenant"],
                "meldung": f"Im Tenant {z['tenant']} ist keine DNS-Zone sichtbar, auf die du Zugriff hast. Liegt die "
                "Zone in einem anderen Tenant, gib ihn unten an und melde dich erneut an."}, 404
    return {"ok": True, "vorgang": vorgang, **z}, 200


# ── Einrichten ───────────────────────────────────────────────────────────────

NAMENSZUSATZ = " - AzureDNS"


def basisname() -> str:
    """Name der Anwendung, nach dem auch ihre übrigen Apps heißen. ``config.DNS_APP_BASISNAME``
    (Zeichenkette oder Funktion ohne Argumente) legt ihn je Anwendung fest; ohne diese Angabe
    gilt die Einstellung ``GATEWAY_NAME``."""
    import config
    quelle = getattr(config, "DNS_APP_BASISNAME", None)
    name = quelle() if callable(quelle) else quelle
    name = str(name or settings_store.get("GATEWAY_NAME") or "EXO Signature Gateway").strip()
    return name or "EXO Signature Gateway"


def anzeigename() -> str:
    """Name der DNS-App in Entra: ``<Name der Anwendung> - AzureDNS``."""
    return basisname() + NAMENSZUSATZ


def _graph(c: httpx.Client, methode: str, pfad: str, token: str, was: str, **kw) -> httpx.Response:
    from dns_provider import azure_einrichtung as ae
    r = c.request(methode, f"{ae.GRAPH}{pfad}", headers={"Authorization": f"Bearer {token}",
                                                          "Accept": "application/json"}, **kw)
    if r.status_code >= 400 and r.status_code != 404:
        raise ae.EinrichtungFehler(f"{was}: Microsoft Graph antwortet HTTP {r.status_code}",
                                   f"HTTP {r.status_code}: {r.text[:600]}")
    return r


def _eigene_app(graph_token: str, tenant: str, name: str, c: httpx.Client, *,
                warten=time.sleep, versuche: int = 6) -> str:
    """Vor dem Katalog: die gespeicherte App finden und umbenennen; fremde gleichnamige Apps
    ablehnen. → Objekt-ID der eigenen App ("" = keine, der Katalog legt eine an).

    Danach findet ``azure_einrichtung.app_anlegen`` über den Namen genau die eigene App oder
    keine — nie eine fremde."""
    from dns_provider import azure_einrichtung as ae
    objekt_id = (settings_store.get(OBJEKT_ID) or "").strip()
    app_id = (settings_store.get(_feld("client_id")) or "").strip()
    gleicher_tenant = (settings_store.get(_feld("tenant")) or "").strip().lower() == tenant.lower()
    eigene = ""
    if objekt_id and app_id and gleicher_tenant:
        r = _graph(c, "GET", f"/applications/{urllib.parse.quote(objekt_id)}", graph_token,
                   "Bisherige DNS-App lesen", params={"$select": "id,appId,displayName"})
        d = _json(r) if r.status_code < 400 else {}
        if d.get("appId") == app_id:
            eigene = objekt_id
            if d.get("displayName") != name:
                _graph(c, "PATCH", f"/applications/{urllib.parse.quote(objekt_id)}", graph_token,
                       "DNS-App umbenennen", json={"displayName": name})
                log.info("Azure-DNS-Einrichtung: DNS-App %s umbenannt: %r → %r",
                         app_id, d.get("displayName"), name)
    lit = name.replace("'", "''")
    # Die Namenssuche zieht einer Umbenennung verzögert nach. Sähe der Katalog die eigene App
    # unter dem neuen Namen noch nicht, legte er eine zweite an — die alte verwaiste. Deshalb
    # warten, bis die Suche sie findet.
    for versuch in range(versuche):
        r = _graph(c, "GET", "/applications", graph_token, "App-Registrierung suchen",
                   params={"$filter": f"displayName eq '{lit}'", "$select": "id,appId"})
        gleichnamig = [a.get("id") for a in (_json(r).get("value") or [])]
        if not eigene or eigene in gleichnamig or versuch == versuche - 1:
            break
        warten(5 * (versuch + 1))
    if eigene and eigene not in gleichnamig:
        raise ae.EinrichtungFehler(
            f"Die bisherige DNS-App heißt jetzt „{name}“, Microsoft Entra findet sie unter diesem Namen "
            "aber noch nicht. Bitte in einer Minute erneut „Azure DNS einrichten“ ausführen.",
            f"eigene {eigene} nicht in der Namenssuche")
    fremde = [i for i in gleichnamig if i != eigene]
    if fremde:
        raise ae.EinrichtungFehler(
            f"In Microsoft Entra gibt es schon eine App „{name}“, die nicht zu dieser Installation "
            "gehört — vermutlich die einer zweiten Installation mit demselben Namen. Übernähme die "
            "Einrichtung sie, verlöre jene ihren DNS-Zugang. Gib dieser Installation in ihren "
            "Einstellungen einen eigenen Namen, oder lösche die fremde App in Entra, wenn sie "
            "verwaist ist.", f"gleichnamige Apps: {', '.join(gleichnamig)}; eigene: {eigene or '-'}")
    return eigene


def _jetzt_text() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _merke(ok: bool, text: str) -> dict:
    lauf = {"zeit": _jetzt_text(), "ok": bool(ok), "text": str(text)[:400]}
    settings_store.update({LAUF: lauf})
    (log.info if ok else log.warning)("DNS-App (Azure DNS): %s", text)
    return lauf


def _dns_test(zone: str) -> tuple[bool, str]:
    """Der vorhandene „DNS-Provider testen“ (Zonen lesen) mit den GESPEICHERTEN Werten."""
    import dns_provider
    import tls_acme_dns
    try:
        p = tls_acme_dns.provider_aus_einstellungen("azure")
        gefunden = p.zonen()
    except dns_provider.DnsProviderFehler as exc:
        return False, str(exc)
    if zone.strip(".").lower() not in gefunden:
        return False, f"Zone {zone} noch nicht sichtbar (gefunden: {', '.join(gefunden) or 'keine'})"
    return True, f"Verbunden — sichtbar: {', '.join(gefunden)}"


def testen_mit_wiederholung(zone: str, *, frist: float = TEST_FRIST_S, abstand: float = TEST_ABSTAND_S,
                            warten=time.sleep) -> tuple[bool, str, int]:
    """``_dns_test`` bis zur Frist wiederholen (die Rolle braucht ggf. bis zu zwei Minuten).
    → (ok, Text, Versuche)"""
    ende = time.monotonic() + frist
    versuch = 0
    while True:
        versuch += 1
        ok, text = _dns_test(zone)
        if ok or time.monotonic() + abstand > ende:
            return ok, text, versuch
        warten(abstand)


def einrichten(vorgang: str, zone_id: str, *, client: httpx.Client | None = None,
               warten=time.sleep, test_frist: float = TEST_FRIST_S) -> dict:
    """App mit Zertifikat, Dienstprinzipal, Rolle nur auf die Zone; Felder speichern; testen.

    Nur eine Zone aus der Liste des Vorgangs ist erlaubt (keine frei eingegebene Ressourcen-ID).
    → {ok, app_id, anzeigename, zone, rolle_neu, test_ok, test_text, gueltig_bis}.
    Wirft AnmeldungAbgelaufen oder EinrichtungFehler (RechteFehlen) — vor dem Speichern."""
    from cryptography import x509
    from dns_provider import azure_einrichtung as ae
    v = _vorgang(vorgang)
    zone = next((z for z in v.get("zonen") or [] if z.get("id") == zone_id), None)
    if zone is None:
        raise ae.EinrichtungFehler("Diese Zone stand nicht in der Liste — bitte die Zone erneut wählen.")
    name = anzeigename()
    key_pem, cert_pem, cert_der = ae.zertifikat_erzeugen(name, LAUFZEIT_TAGE)
    c = _verbindung(client)
    try:
        _eigene_app(v["graph"], v["tenant"], name, c, warten=warten)
        app = ae.app_anlegen(v["graph"], name, cert_der, client=c, warten=warten)
        rolle = ae.rolle_zuweisen(v["arm"], zone_id, app["sp_id"], client=c, warten=warten)
    finally:
        if client is None:
            c.close()
    settings_store.update({
        "LE_METHODE": "dns01", "DNS01_PROVIDER": "azure",
        _feld("subscription"): zone["subscriptionId"], _feld("resource_group"): zone["resourceGroup"],
        _feld("zone"): zone["name"], _feld("tenant"): v["tenant"], _feld("client_id"): app["app_id"],
        _feld("auth"): "zertifikat", _feld("zertifikat"): key_pem + cert_pem,
        # Das Geheimnis gehörte zu einer anderen App (Anmeldung app) und gilt hier nicht mehr.
        _feld("client_secret"): "",
        OBJEKT_ID: app["objekt_id"], KEY_ID: app["key_id"], KEY_ALT: {}})
    bis = x509.load_der_x509_certificate(cert_der).not_valid_after_utc
    ok, text, versuche = testen_mit_wiederholung(zone["name"], frist=test_frist, warten=warten)
    if ok:
        vorgang_verwerfen(vorgang)
        _merke(True, f"eingerichtet: App {name}, Rolle nur auf der Zone {zone['name']}; "
                     f"Zertifikat gültig bis {bis:%d.%m.%Y}")
    else:
        _merke(False, f"eingerichtet, aber der Test schlägt noch fehl: {text}")
    log.info("Azure-DNS-Einrichtung: App %s (%s), Zone %s, Rolle %s, Test nach %d Versuch(en): %s",
             name, app["app_id"], zone["name"], "neu" if rolle.get("neu") else "schon vorhanden",
             versuche, "ok" if ok else "fehlgeschlagen")
    return {"ok": ok, "app_id": app["app_id"], "anzeigename": name, "zone": zone["name"],
            "rolle_neu": bool(rolle.get("neu")), "test_ok": ok, "test_text": text,
            "gueltig_bis": bis.strftime("%d.%m.%Y")}


# ── Einrichten im Hintergrund ────────────────────────────────────────────────

LAEUFT, FERTIG, FEHLER = "laeuft", "fertig", "fehler"
_laeufe: dict[str, dict] = {}
_laeufe_sperre = threading.Lock()


def fehler_stand(exc: Exception) -> dict:
    """Ein Fehler als {meldung, output, rechte|abgelaufen} — ohne Token, für die Oberfläche."""
    from dns_provider.azure_einrichtung import EinrichtungFehler, RechteFehlen
    if isinstance(exc, AnmeldungAbgelaufen):
        return {"meldung": str(exc), "abgelaufen": True}
    if isinstance(exc, EinrichtungFehler):
        return {"meldung": str(exc), "output": exc.details or "", "rechte": isinstance(exc, RechteFehlen)}
    return {"meldung": f"Unerwarteter Fehler: {type(exc).__name__}", "output": str(exc)[:600]}


def einrichten_starten(vorgang: str, zone_id: str) -> dict:
    """``einrichten`` in einem Thread starten und sofort den Stand liefern. Läuft für diesen
    Vorgang schon einer, kommt dessen Stand zurück — kein zweiter Lauf.
    Wirft AnmeldungAbgelaufen sofort, nicht erst im Thread."""
    _vorgang(vorgang)
    with _laeufe_sperre:
        st = _laeufe.get(vorgang)
        if st and st["zustand"] == LAEUFT:
            return {"zustand": LAEUFT}
        st = {"zustand": LAEUFT, "beginn": time.monotonic()}
        _laeufe[vorgang] = st

    def _lauf():
        try:
            neu = {"zustand": FERTIG, "ergebnis": einrichten(vorgang, zone_id)}
        except Exception as exc:                              # noqa: BLE001
            log.warning("Azure-DNS-Einrichtung: %s", exc)
            neu = {"zustand": FEHLER, **fehler_stand(exc)}
        with _laeufe_sperre:
            _laeufe[vorgang] = {**neu, "beginn": st["beginn"]}

    threading.Thread(target=_lauf, name="azure-dns-einrichten", daemon=True).start()
    return {"zustand": LAEUFT}


def einrichten_stand(vorgang: str) -> dict | None:
    """Stand des Laufs zu einem Vorgang, mit ``sekunden`` seit Beginn — None, wenn es keinen gibt
    (z. B. nach einem Neustart). Abgeschlossene Läufe verfallen nach ``VORGANG_TTL``."""
    with _laeufe_sperre:
        jetzt = time.monotonic()
        for k in [k for k, v in _laeufe.items() if v["zustand"] != LAEUFT and jetzt - v["beginn"] > VORGANG_TTL]:
            del _laeufe[k]
        st = _laeufe.get(vorgang or "")
        if st is None:
            return None
        return {**{k: v for k, v in st.items() if k != "beginn"}, "sekunden": int(jetzt - st["beginn"])}


# ── Zustand für die Oberfläche ───────────────────────────────────────────────

ANZEIGE_FELDER = ("subscription", "resource_group", "zone", "tenant", "client_id", "auth", "client_secret")


def felder_anzeige() -> dict:
    """Die gespeicherten Werte für die Formularfelder nach dem Einrichten — ohne das PEM (es hat
    kein Eingabefeld), ein Geheimnis nur maskiert."""
    aus = {"LE_METHODE": settings_store.get("LE_METHODE"), "DNS01_PROVIDER": settings_store.get("DNS01_PROVIDER")}
    for f in ANZEIGE_FELDER:
        w = settings_store.get(_feld(f)) or ""
        aus[_feld(f)] = settings_store.MASK if (w and _feld(f) in settings_store.SECRET_KEYS) else w
    return aus

def _zertifikat():
    """(Schlüssel, Zertifikat als DER, x509) aus dem gespeicherten PEM — oder None."""
    from cryptography import x509
    from dns_provider import DnsProviderFehler
    from dns_provider.azure import pem_laden
    pem = settings_store.get(_feld("zertifikat")) or ""
    if not pem:
        return None
    try:
        key, der = pem_laden(pem)
    except DnsProviderFehler:
        return None
    return key, der, x509.load_der_x509_certificate(der)


def eingerichtet() -> bool:
    return (settings_store.get(_feld("auth")) or "") == "zertifikat" and bool(settings_store.get(_feld("zertifikat")))


def zustand() -> dict:
    """→ {eingerichtet, gueltig_bis, tage_rest, art, text, lauf} — die Statuszeile an Stelle des PEM-Feldes."""
    lauf = settings_store.get(LAUF) or {}
    if not eingerichtet():
        return {"eingerichtet": False, "gueltig_bis": "", "tage_rest": None, "art": "", "text": "", "lauf": lauf}
    z = _zertifikat()
    if z is None:
        return {"eingerichtet": True, "gueltig_bis": "", "tage_rest": None, "art": "warn", "lauf": lauf,
                "text": "Zertifikat der DNS-App unlesbar — „Azure DNS einrichten“ erneut ausführen."}
    bis = z[2].not_valid_after_utc
    rest = (bis - _dt.datetime.now(_dt.timezone.utc)).days
    datum = f"{bis:%d.%m.%Y}"
    if rest < 0:
        return {"eingerichtet": True, "gueltig_bis": datum, "tage_rest": rest, "art": "warn", "lauf": lauf,
                "text": f"Zertifikat der DNS-App am {datum} abgelaufen — „Azure DNS einrichten“ erneut ausführen."}
    text = f"Zertifikat der DNS-App gültig bis {datum}, wird automatisch erneuert."
    if lauf.get("ok") is False:
        return {"eingerichtet": True, "gueltig_bis": datum, "tage_rest": rest, "art": "warn", "lauf": lauf,
                "text": f"{text} Letzter Versuch fehlgeschlagen: {lauf.get('text') or '?'}"}
    return {"eingerichtet": True, "gueltig_bis": datum, "tage_rest": rest, "art": "success",
            "text": text, "lauf": lauf}


# ── Erneuern im Tageslauf ────────────────────────────────────────────────────

_versuch_tag = ""


def _grund(exc) -> str:
    """Kurzer Grund für die Anzeige. Ein 401 von Graph heißt hier nicht „Admin, melde dich an“,
    sondern: Graph kennt den Schlüssel (noch) nicht — so direkt nach addKey gemessen."""
    if str(getattr(exc, "details", "") or "").startswith("HTTP 401"):
        return "Microsoft Graph lehnt die Anmeldung der DNS-App ab (HTTP 401)"
    return str(exc)


def taeglich() -> dict:
    """Vom Zeitplaner stündlich gerufen, arbeitet höchstens einmal je Kalendertag (wie
    scheduler._tls_pruefen: Der Tagestakt beginnt erst 24 h nach dem Start)."""
    global _versuch_tag
    heute = _dt.date.today().isoformat()
    if _versuch_tag == heute:
        return {"aktion": "heute-schon"}
    _versuch_tag = heute
    return erneuern()


def erneuern(heute: _dt.date | None = None, *, client: httpx.Client | None = None) -> dict:
    """Ein Tageslauf: offenes Entfernen des alten Zertifikats erledigen, sonst bei ≤30 Tagen
    Restlaufzeit ein neues anhängen. → {aktion, …}"""
    from cryptography.hazmat.primitives import serialization
    from dns_provider import azure_einrichtung as ae
    heute = heute or _dt.date.today()
    objekt_id = (settings_store.get(OBJEKT_ID) or "").strip()
    if not eingerichtet() or not objekt_id:
        return {"aktion": "uebersprungen"}
    z = _zertifikat()
    if z is None:
        return {"aktion": "fehler", **_merke(False, "Zertifikat der DNS-App unlesbar — „Azure DNS einrichten“ "
                                                    "erneut ausführen.")}
    key, der, zert = z
    tenant = (settings_store.get(_feld("tenant")) or "").strip()
    app_id = (settings_store.get(_feld("client_id")) or "").strip()
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())

    alt = settings_store.get(KEY_ALT) or {}
    if alt.get("key_id"):
        if heute.isoformat() <= str(alt.get("seit") or "")[:10]:
            return {"aktion": "entfernen-morgen"}
        c = _verbindung(client)
        try:
            ae.schluessel_entfernen(tenant, app_id, objekt_id, key_pem, der, alt["key_id"], client=c)
        except ae.EinrichtungFehler as exc:
            if "No credentials found" not in (exc.details or "") and "HTTP 404" not in (exc.details or ""):
                log.warning("DNS-App (Azure DNS): altes Zertifikat nicht entfernt — %s", exc.details or exc)
                return {"aktion": "entfernen-fehler", **_merke(
                    False, f"Altes Zertifikat der DNS-App noch nicht entfernt ({_grund(exc)}); "
                           "nächster Versuch morgen.")}
        finally:
            if client is None:
                c.close()
        settings_store.update({KEY_ALT: {}})
        return {"aktion": "entfernt", **_merke(True, f"erneuert, gültig bis {zert.not_valid_after_utc:%d.%m.%Y}; "
                                                    "altes Zertifikat entfernt")}

    rest = zert.not_valid_after_utc.date() - heute
    if rest > _dt.timedelta(days=ERNEUERN_AB_TAGEN):
        return {"aktion": "nicht-faellig"}
    if rest < _dt.timedelta(0):
        return {"aktion": "abgelaufen", **_merke(False, "Zertifikat der DNS-App abgelaufen — Selbsterneuerung nicht "
                                                        "mehr möglich. „Azure DNS einrichten“ erneut ausführen.")}
    cn = zert.subject.rfc4514_string().removeprefix("CN=") or anzeigename()
    neu_key, neu_cert, neu_der = ae.zertifikat_erzeugen(cn, LAUFZEIT_TAGE)
    c = _verbindung(client)
    try:
        antwort = ae.schluessel_erneuern(tenant, app_id, objekt_id, key_pem, der, neu_der, client=c)
    except ae.EinrichtungFehler as exc:
        log.warning("DNS-App (Azure DNS): Erneuerung fehlgeschlagen — %s", exc.details or exc)
        return {"aktion": "fehler", **_merke(False, f"Erneuerung fehlgeschlagen, das bisherige Zertifikat bleibt in "
                                                    f"Gebrauch: {_grund(exc)}")}
    finally:
        if client is None:
            c.close()
    alt_id = (settings_store.get(KEY_ID) or "").strip()
    settings_store.update({_feld("zertifikat"): neu_key + neu_cert,
                           KEY_ID: str(antwort.get("keyId") or "").strip(),
                           KEY_ALT: {"key_id": alt_id, "seit": heute.isoformat(),
                                     "bis": zert.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ")}
                           if alt_id else {}})
    from cryptography import x509
    bis = x509.load_der_x509_certificate(neu_der).not_valid_after_utc
    if not alt_id:
        return {"aktion": "erneuert", **_merke(True, f"erneuert, gültig bis {bis:%d.%m.%Y}; das alte Zertifikat ist "
                                                     "hier nicht bekannt und bleibt bis "
                                                     f"{zert.not_valid_after_utc:%d.%m.%Y} eingetragen")}
    return {"aktion": "erneuert", **_merke(True, f"erneuert, gültig bis {bis:%d.%m.%Y}; das alte Zertifikat wird "
                                                 "im nächsten Tageslauf entfernt")}
