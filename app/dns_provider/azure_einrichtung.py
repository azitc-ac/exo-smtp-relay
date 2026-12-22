# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Alexander Zarenko / Alexander Zarenko IT Consulting (AZITC)
# Teil des gemeinsamen DNS-Provider-Katalogs — siehe __init__.py und KATALOG_VERSION.
"""Azure DNS selbst einrichten: REST-Aufrufe für ARM und Microsoft Graph.

Die Anwendung meldet den Admin an (delegiert, je Anwendung eigen) und reicht hier
nur FERTIGE Tokens bzw. Schlüssel herein. Diese Datei liest keine Einstellungen und
legt nichts ab; das Ergebnis (Client-ID, Schlüssel, Zone …) speichert die Anwendung.

Ablauf der Einrichtung:

1. ``abonnements`` / ``dns_zonen`` (ARM-Token des Admins), ``zone_vorschlagen``;
2. ``zertifikat_erzeugen`` — eigener Schlüssel, nur der öffentliche Teil geht an Entra;
3. ``app_anlegen`` (Graph-Token des Admins) — App-Registrierung mit Zertifikat als
   Anmeldedaten, kein Geheimnis, plus Dienstprinzipal;
4. ``rolle_zuweisen`` (ARM-Token des Admins) — „DNS Zone Contributor“ NUR auf der Zone.

Erneuern ohne Admin: ``schluessel_erneuern`` / ``schluessel_entfernen`` (Graph
``addKey``/``removeKey`` mit Besitznachweis, signiert mit einem gültigen Schlüssel
der App). Das geht nur, solange die App noch ein gültiges Zertifikat hat — also
VOR dem Ablauf; danach nur über eine neue Einrichtung.

Nicht gegen ein echtes Azure erprobt. Alle Aufrufe folgen der Microsoft-Doku
(Quellen an den Funktionen). Jede Funktion nimmt einen ``client`` (httpx.Client)
für Tests; ohne ihn baut sie einen eigenen.
"""
from __future__ import annotations

import base64
import contextlib
import datetime
import hashlib
import time
import uuid

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from .azure import ARM, LOGIN, b64url, jwt_signieren, token_formular
from .basis import DnsProviderFehler, zone_waehlen

GRAPH = "https://graph.microsoft.com/v1.0"
ZEITLIMIT = 20.0
# TLS-Prüfung, wenn eine Funktion ohne ``client`` gerufen wird — wie ``DnsProvider.verify``:
# True = certifi (httpx-Vorgabe) oder ein ssl.SSLContext der Anwendung.
VERIFY = True

# Eingebaute Rolle „DNS Zone Contributor“ (DNS-Zonenmitwirkender). Quelle: Microsoft Learn,
# „Azure built-in roles for Networking“ (learn.microsoft.com/azure/role-based-access-control/
# built-in-roles/networking), Abschnitt DNS Zone Contributor:
# "id": "/providers/Microsoft.Authorization/roleDefinitions/befefa01-2a29-4197-83a8-272ff33ce314"
DNS_ZONE_CONTRIBUTOR = "befefa01-2a29-4197-83a8-272ff33ce314"
ROLLEN_API = "2022-04-01"

# Besitznachweis für addKey/removeKey. Quelle: Microsoft Learn, Graph v1.0 „application: addKey“
# und „Generate PoP tokens for key rolling“ (learn.microsoft.com/graph/application-rollkey-prooftoken):
# aud 00000002-0000-0000-c000-000000000000, nbf, exp = nbf + 10 min, signiert mit dem privaten
# Schlüssel eines gültigen vorhandenen Zertifikats der App.
PROOF_AUD = "00000002-0000-0000-c000-000000000000"
PROOF_GUELTIG_S = 600


class EinrichtungFehler(DnsProviderFehler):
    """Ein Schritt der Einrichtung ist gescheitert. Die Meldung ist für den Admin
    geschrieben; die Antwort des Dienstes steht gekürzt in ``details`` (fürs Protokoll)."""

    def __init__(self, text: str, details: str = ""):
        super().__init__(text)
        self.details = details


class RechteFehlen(EinrichtungFehler):
    """Dem angemeldeten Admin fehlt ein Recht (HTTP 403). Die Meldung nennt die Rolle."""


# ── Hilfen ───────────────────────────────────────────────────────────────────

@contextlib.contextmanager
def _verbindung(client: httpx.Client | None):
    if client is not None:
        yield client
    else:
        with httpx.Client(timeout=ZEITLIMIT, verify=VERIFY) as c:
            yield c


def _kopf(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"}


def _fehlercode(r: httpx.Response) -> tuple[str, str]:
    """(code, message) aus ``{"error": {...}}`` — ARM und Graph antworten gleich."""
    try:
        e = r.json().get("error")
    except ValueError:
        return "", ""
    if isinstance(e, dict):
        return str(e.get("code") or ""), str(e.get("message") or "")
    return "", ""


def _details(r: httpx.Response) -> str:
    return f"HTTP {r.status_code}: {(r.text or '')[:300]}"


def _pruefen(r: httpx.Response, was: str, rechte_text: str = "") -> None:
    if r.status_code < 400:
        return
    code, _ = _fehlercode(r)
    if r.status_code == 401:
        raise EinrichtungFehler(f"{was}: Die Anmeldung ist abgelaufen oder ungültig. "
                                "Bitte erneut anmelden.", _details(r))
    if r.status_code == 403 and rechte_text:
        raise RechteFehlen(rechte_text, _details(r))
    zusatz = f" (Fehlercode {code})" if code else f" (HTTP {r.status_code})"
    raise EinrichtungFehler(f"{was} ist fehlgeschlagen{zusatz}.", _details(r))


def _schluessel(key_pem: str | bytes) -> rsa.RSAPrivateKey:
    roh = key_pem.encode("ascii") if isinstance(key_pem, str) else key_pem
    try:
        k = serialization.load_pem_private_key(roh, password=None)
    except (ValueError, TypeError):
        raise EinrichtungFehler("Der private Schlüssel der DNS-App ist unlesbar.") from None
    if not isinstance(k, rsa.RSAPrivateKey):
        raise EinrichtungFehler("Der private Schlüssel der DNS-App ist kein RSA-Schlüssel.")
    return k


# ── Schritt 1: Abonnements und Zonen ─────────────────────────────────────────

def abonnements(arm_token: str, *, client: httpx.Client | None = None) -> list[dict]:
    """Alle Abonnements, die der Admin sieht: [{id, name}]."""
    erg: list[dict] = []
    url = f"{ARM}/subscriptions?api-version=2022-12-01"
    with _verbindung(client) as c:
        while url:
            r = c.get(url, headers=_kopf(arm_token))
            _pruefen(r, "Abonnements abfragen")
            daten = r.json()
            erg += [{"id": s.get("subscriptionId", ""), "name": s.get("displayName", "")}
                    for s in daten.get("value") or []]
            url = daten.get("nextLink") or ""
    return erg


def tenants(arm_token: str, *, client: httpx.Client | None = None) -> list[dict]:
    """Tenants, die das Konto kennt: [{id, name, domaene}] (Azure Resource Manager „Tenants - List“). Ob Tenants
    dabei sind, in denen das Konto nur Gast ist, sagt die Doku nicht — die Liste ist eine Hilfe, kein Beleg."""
    erg: list[dict] = []
    url = f"{ARM}/tenants?api-version=2022-12-01"
    with _verbindung(client) as c:
        while url:
            r = c.get(url, headers=_kopf(arm_token))
            _pruefen(r, "Tenants abfragen")
            daten = r.json()
            erg += [{"id": str(t.get("tenantId") or ""), "name": str(t.get("displayName") or ""),
                     "domaene": str(t.get("defaultDomain") or "")}
                    for t in daten.get("value") or [] if t.get("tenantId")]
            url = daten.get("nextLink") or ""
    return erg


ZONEN_ABFRAGE = ("resources | where type =~ 'microsoft.network/dnszones' "
                 "| project id, name, resourceGroup, subscriptionId")


def dns_zonen(arm_token: str, *, client: httpx.Client | None = None) -> list[dict]:
    """Alle öffentlichen DNS-Zonen über alle Abonnements (Azure Resource Graph), seitenweise
    über ``$skipToken``: [{id, name, resourceGroup, subscriptionId}]."""
    erg: list[dict] = []
    url = f"{ARM}/providers/Microsoft.ResourceGraph/resources?api-version=2021-03-01"
    weiter = ""
    with _verbindung(client) as c:
        while True:
            optionen: dict = {"resultFormat": "objectArray"}
            if weiter:
                optionen["$skipToken"] = weiter
            r = c.post(url, headers=_kopf(arm_token), json={"query": ZONEN_ABFRAGE, "options": optionen})
            _pruefen(r, "DNS-Zonen abfragen")
            daten = r.json()
            for z in daten.get("data") or []:
                erg.append({k: str(z.get(k) or "") for k in ("id", "name", "resourceGroup", "subscriptionId")})
            weiter = daten.get("$skipToken") or ""
            if not weiter:
                return erg


def zone_vorschlagen(zonen: list[dict], hostname: str) -> dict | None:
    """Die längste Zone, in der ``hostname`` liegt (auch ``*.name``); sonst None."""
    name = (hostname or "").strip().strip(".").lower()
    if name.startswith("*."):
        name = name[2:]
    if not name:
        return None
    namen = {str(z.get("name", "")).strip(".").lower(): z for z in zonen}
    if name in namen:                     # der Name ist selbst eine Zone (Apex)
        return namen[name]
    treffer = zone_waehlen(name, list(namen))
    return namen.get(treffer) if treffer else None


# ── Schritt 2: eigener Schlüssel ─────────────────────────────────────────────

def zertifikat_erzeugen(name: str, tage: int = 365) -> tuple[str, str, bytes]:
    """Selbstsigniertes Zertifikat, RSA 2048, CN = name. → (key_pem, cert_pem, cert_der)."""
    schluessel = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subjekt = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    jetzt = datetime.datetime.now(datetime.timezone.utc)
    zert = (x509.CertificateBuilder()
            .subject_name(subjekt).issuer_name(subjekt)
            .public_key(schluessel.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(jetzt - datetime.timedelta(minutes=5))
            .not_valid_after(jetzt + datetime.timedelta(days=tage))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(schluessel, hashes.SHA256()))
    key_pem = schluessel.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()).decode("ascii")
    return key_pem, zert.public_bytes(serialization.Encoding.PEM).decode("ascii"), \
        zert.public_bytes(serialization.Encoding.DER)


def _key_credential(cert_der: bytes) -> dict:
    zert = x509.load_der_x509_certificate(cert_der)
    try:
        beginn, ende = zert.not_valid_before_utc, zert.not_valid_after_utc
    except AttributeError:                    # cryptography < 42
        beginn, ende = zert.not_valid_before, zert.not_valid_after
    form = "%Y-%m-%dT%H:%M:%SZ"
    return {"type": "AsymmetricX509Cert", "usage": "Verify",
            "key": base64.b64encode(cert_der).decode("ascii"),
            "displayName": zert.subject.rfc4514_string(),
            "startDateTime": beginn.strftime(form), "endDateTime": ende.strftime(form)}


# ── Schritt 3: App-Registrierung mit Zertifikat ──────────────────────────────

APP_RECHTE = ("Dir fehlt in Microsoft Entra das Recht, App-Registrierungen anzulegen. Nötig ist die "
              "Rolle „Anwendungsentwickler“ oder „Cloudanwendungsadministrator“.")


def app_anlegen(graph_token: str, anzeigename: str, cert_der: bytes, *,
                client: httpx.Client | None = None, warten=time.sleep) -> dict:
    """App-Registrierung ``anzeigename`` mit dem Zertifikat als einziger Anmeldung, plus
    Dienstprinzipal. Gibt es die App (gleicher Anzeigename) schon, wird sie wiederverwendet;
    ihre Zertifikate werden dann durch das neue ERSETZT (PATCH keyCredentials, wie die
    Einrichtung des Gateways), weil der Schlüssel eines alten Laufs nicht mehr vorliegt.

    → {app_id, objekt_id, sp_id, key_id}"""
    kc = _key_credential(cert_der)
    lit = anzeigename.replace("'", "''")           # OData-Zeichenkette
    with _verbindung(client) as c:
        r = c.get(f"{GRAPH}/applications", headers=_kopf(graph_token),
                  params={"$filter": f"displayName eq '{lit}'", "$select": "id,appId"})
        _pruefen(r, "App-Registrierung suchen", APP_RECHTE)
        vorhanden = r.json().get("value") or []
        if vorhanden:
            objekt_id, app_id = vorhanden[0]["id"], vorhanden[0]["appId"]
            r = c.patch(f"{GRAPH}/applications/{objekt_id}", headers=_kopf(graph_token),
                        json={"keyCredentials": [kc]})
            _pruefen(r, "Zertifikat an der App hinterlegen", APP_RECHTE)
            r = c.get(f"{GRAPH}/applications/{objekt_id}", headers=_kopf(graph_token),
                      params={"$select": "keyCredentials"})
            _pruefen(r, "Zertifikat der App lesen", APP_RECHTE)
            keys = r.json().get("keyCredentials") or []
        else:
            r = c.post(f"{GRAPH}/applications", headers=_kopf(graph_token), json={
                "displayName": anzeigename, "signInAudience": "AzureADMyOrg", "keyCredentials": [kc]})
            _pruefen(r, "App-Registrierung anlegen", APP_RECHTE)
            app = r.json()
            objekt_id, app_id = app["id"], app["appId"]
            keys = app.get("keyCredentials") or []
        key_id = str(keys[0].get("keyId") or "") if len(keys) == 1 else ""

        r = c.get(f"{GRAPH}/servicePrincipals", headers=_kopf(graph_token),
                  params={"$filter": f"appId eq '{app_id}'", "$select": "id"})
        _pruefen(r, "Dienstprinzipal suchen", APP_RECHTE)
        sps = r.json().get("value") or []
        if sps:
            sp_id = sps[0]["id"]
        else:
            # Direkt nach dem Anlegen kennt Graph die App mitunter noch nicht (Replikation).
            for versuch in range(4):
                r = c.post(f"{GRAPH}/servicePrincipals", headers=_kopf(graph_token), json={"appId": app_id})
                if r.status_code not in (400, 404) or versuch == 3:
                    break
                warten(5 * (versuch + 1))
            _pruefen(r, "Dienstprinzipal anlegen", APP_RECHTE)
            sp_id = r.json()["id"]
    return {"app_id": app_id, "objekt_id": objekt_id, "sp_id": sp_id, "key_id": key_id}


# ── Schritt 4: Rolle nur auf die Zone ────────────────────────────────────────

def _zone_teile(zone_id: str) -> tuple[str, str]:
    """(subscription, zonenname) aus der Ressourcen-ID einer DNS-Zone. Alles andere — z. B.
    eine Subscription oder Ressourcengruppe als Scope — wird abgewiesen."""
    t = zone_id.strip().strip("/").split("/")
    if (len(t) != 8 or t[0].lower() != "subscriptions" or t[2].lower() != "resourcegroups"
            or t[4].lower() != "providers" or t[5].lower() != "microsoft.network" or t[6].lower() != "dnszones"):
        raise EinrichtungFehler("Die Rolle wird nur auf eine DNS-Zone vergeben; die angegebene "
                                "Ressource ist keine DNS-Zone.", zone_id)
    return t[1], t[7]


def rolle_zuweisen(arm_token: str, zone_id: str, sp_objekt_id: str, *,
                   client: httpx.Client | None = None, warten=time.sleep, wiederholungen: int = 3) -> dict:
    """„DNS Zone Contributor“ für den Dienstprinzipal, Scope = die Zone. → {"neu": bool, "id": …}

    409 RoleAssignmentExists = schon vorhanden = gut. 400 PrincipalNotFound (der neue
    Dienstprinzipal ist noch nicht repliziert) wird bis zu ``wiederholungen``-mal mit Wartezeit
    wiederholt. 403 → RechteFehlen mit der Rolle, die dem Admin fehlt."""
    sub, zone = _zone_teile(zone_id)
    scope = "/" + zone_id.strip().strip("/")
    name = str(uuid.uuid4())
    url = f"{ARM}{scope}/providers/Microsoft.Authorization/roleAssignments/{name}?api-version={ROLLEN_API}"
    rumpf = {"properties": {
        "roleDefinitionId": f"/subscriptions/{sub}/providers/Microsoft.Authorization/roleDefinitions/"
                            f"{DNS_ZONE_CONTRIBUTOR}",
        "principalId": sp_objekt_id, "principalType": "ServicePrincipal"}}
    rechte = (f"Dir fehlt auf der DNS-Zone {zone} das Recht, Rollen zuzuweisen. Nötig ist dort (oder auf "
              "ihrer Ressourcengruppe bzw. dem Abonnement) die Rolle „Besitzer“ (Owner) oder "
              "„Administrator für Benutzerzugriff“ (User Access Administrator).")
    with _verbindung(client) as c:
        for versuch in range(wiederholungen + 1):
            r = c.put(url, headers=_kopf(arm_token), json=rumpf)
            code, _ = _fehlercode(r)
            if r.status_code == 409 and code == "RoleAssignmentExists":
                return {"neu": False, "id": ""}
            if r.status_code == 400 and code == "PrincipalNotFound" and versuch < wiederholungen:
                warten(10 * (versuch + 1))
                continue
            break
        if r.status_code == 400 and code == "PrincipalNotFound":
            raise EinrichtungFehler("Azure kennt die neue DNS-App noch nicht (Verzögerung in Entra). "
                                    "Bitte in ein bis zwei Minuten erneut versuchen.", _details(r))
        _pruefen(r, "Rolle auf der DNS-Zone vergeben", rechte)
        return {"neu": True, "id": str(r.json().get("id") or "")}


# ── Erneuern ohne Admin: addKey / removeKey mit Besitznachweis ───────────────

def proof_token(app_id: str, key_pem: str | bytes, cert_der: bytes, jetzt: int | None = None) -> str:
    """Besitznachweis für addKey/removeKey, signiert mit einem gültigen Schlüssel der App.

    aud/nbf/exp wie die Graph-Doku (application-addkey, application-rollkey-prooftoken).
    iss = Client-ID (``appId``), Kopf RS256 mit ``x5t#S256`` — so am echten Tenant gemessen
    (05.12.2026): addKey 200, removeKey 204."""
    jetzt = int(time.time()) if jetzt is None else int(jetzt)
    kopf = {"alg": "RS256", "typ": "JWT", "x5t#S256": b64url(hashlib.sha256(cert_der).digest())}
    inhalt = {"aud": PROOF_AUD, "iss": app_id, "nbf": jetzt, "exp": jetzt + PROOF_GUELTIG_S}
    return jwt_signieren(kopf, inhalt, _schluessel(key_pem))


def _app_graph_token(c: httpx.Client, tenant: str, app_id: str, key_pem: str | bytes, cert_der: bytes) -> str:
    r = c.post(f"{LOGIN}/{tenant}/oauth2/v2.0/token",
               data=token_formular(tenant, app_id, _schluessel(key_pem), cert_der,
                                   "https://graph.microsoft.com/.default"))
    if r.status_code in (400, 401):
        raise EinrichtungFehler("Die DNS-App konnte sich mit ihrem bisherigen Zertifikat nicht anmelden. "
                                "Ist es schon abgelaufen, die Azure-DNS-Einrichtung erneut ausführen.",
                                _details(r))
    _pruefen(r, "Anmeldung der DNS-App")
    try:
        return r.json()["access_token"]
    except (ValueError, KeyError):
        raise EinrichtungFehler("Anmeldung der DNS-App: keine Token-Antwort.", _details(r)) from None


def schluessel_erneuern(tenant: str, app_id: str, objekt_id: str, alter_key_pem: str | bytes,
                        alter_cert_der: bytes, neuer_cert_der: bytes, *,
                        client: httpx.Client | None = None) -> dict:
    """Neues Zertifikat an die App hängen (Graph v1.0 ``application: addKey``). Die App meldet
    sich mit dem ALTEN Schlüssel an und weist ihn per Besitznachweis nach; laut Doku braucht sie
    dafür kein Recht. → das neue keyCredential (mit ``keyId``)."""
    kc = _key_credential(neuer_cert_der)
    rumpf = {"keyCredential": {k: kc[k] for k in ("type", "usage", "key")},
             "passwordCredential": None,
             "proof": proof_token(app_id, alter_key_pem, alter_cert_der)}
    with _verbindung(client) as c:
        token = _app_graph_token(c, tenant, app_id, alter_key_pem, alter_cert_der)
        r = c.post(f"{GRAPH}/applications/{objekt_id}/addKey", headers=_kopf(token), json=rumpf)
        _pruefen(r, "Neues Zertifikat der DNS-App hinterlegen")
        return r.json()


def schluessel_entfernen(tenant: str, app_id: str, objekt_id: str, key_pem: str | bytes, cert_der: bytes,
                         key_id: str, *, client: httpx.Client | None = None) -> None:
    """Ein Zertifikat der App entfernen (Graph v1.0 ``application: removeKey``, Body keyId +
    proof). Anmeldung und Nachweis mit einem Schlüssel, der gültig BLEIBT (dem neuen)."""
    with _verbindung(client) as c:
        token = _app_graph_token(c, tenant, app_id, key_pem, cert_der)
        r = c.post(f"{GRAPH}/applications/{objekt_id}/removeKey", headers=_kopf(token),
                   json={"keyId": key_id, "proof": proof_token(app_id, key_pem, cert_der)})
        _pruefen(r, "Altes Zertifikat der DNS-App entfernen")
