"""Azure als Ziel der automatischen Sicherung einrichten und die App des Servers erneuern.

Der Administrator meldet sich einmal bei Microsoft an (dieselbe Anmeldung wie „Azure DNS einrichten“, azure_dns_app), wählt
Abonnement, Ressourcengruppe und Region und klickt „Anlegen“. Erst dann ändert sich etwas in Azure. Angelegt wird:

* Speicherkonto: nur HTTPS, mindestens TLS 1.2, kein öffentlicher Zugriff, keine Kontoschlüssel (nur Entra-Anmeldung);
* Container „sicherungen“; gelöschte Dateien bleiben 14 Tage wiederherstellbar;
* Löschregel: Sicherungen älter als `tage` Tage löscht Azure selbst;
* App „<Name> - Sicherung“ mit Zertifikat, ohne Geheimnis;
* eigene Rolle mit genau einem Recht, `…/blobs/add/action` („neue Datei anlegen“), zugewiesen NUR auf den Container.

Danach belegt `Azure.rechte_pruefen`, dass die App anlegen kann und sonst nichts: Überschreiben, Lesen, Auflisten und Löschen
müssen scheitern. Neue Zuweisungen wirken verzögert, deshalb bis zu zehn Minuten Wiederholung.

Dass `add/action` allein für Put Blob neuer Dateien genügt, nennt Microsoft in der Rechtetabelle von Put Blob. Die Rechteprobe
nach der Einrichtung zeigt, ob das im jeweiligen Konto zutrifft, und sagt es sonst ausdrücklich.

Jeder Schritt erkennt Vorhandenes (PUT ist in Azure idempotent) und lässt sich wiederholen. Die Rolle hat eine feste Kennung je
Speicherkonto, damit sie bei einem zweiten Lauf nicht doppelt entsteht.

Erneuerung: wie bei der DNS-App (`azure_dns_app.erneuern`): Läuft das Zertifikat in höchstens `ERNEUERN_AB_TAGEN` Tagen ab, hängt
der Tageslauf ein neues an (addKey mit dem alten als Nachweis) und entfernt das alte am Tag darauf.

Die Angaben liegen im Zustand der Sicherung (`d["azure"]`, Datei 600, in keinem Backup), nie in settings.json.
"""
from __future__ import annotations

import datetime as _dt
import logging
import re
import secrets
import threading
import time
import urllib.parse
import uuid

import httpx

import azure_dns_app
import sicherung_ziele

log = logging.getLogger("azure_sicherung")

ARM = "https://management.azure.com"
STORAGE_API = "2023-01-01"
GRUPPEN_API = "2021-04-01"
ROLLEN_API = "2022-04-01"
CONTAINER = "sicherungen"
NAMENSZUSATZ = " - Sicherung"
RECHT = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/add/action"
TAGE_VORGABE, TAGE_MIN, TAGE_MAX = 90, 7, 3650
WIEDERHERSTELLBAR_TAGE = 14
LAUFZEIT_TAGE = 365
ERNEUERN_AB_TAGEN = 30
PROBE_FRIST_S, PROBE_ABSTAND_S = 600, 20


class Fehler(RuntimeError):
    """Ein Satz für den Administrator; `details` nur für die aufklappbare Rohausgabe."""

    def __init__(self, text: str, details: str = ""):
        super().__init__(text)
        self.details = details


# ── Anmeldung: dieselbe wie bei Azure DNS ───────────────────────────────────

def anmeldung_starten() -> str:
    return azure_dns_app.anmeldung_starten()


def rueckadresse_einloesen(url: str) -> str:
    """Eingefügte Rückadresse des Anmeldefensters → Vorgang. Wirft Fehler mit einem Satz für den Administrator."""
    from dns_provider.azure_einrichtung import EinrichtungFehler
    angaben = urllib.parse.parse_qs(urllib.parse.urlparse((url or "").strip()).query)
    if angaben.get("error"):
        roh = angaben.get("error_description", [""])[0]
        raise Fehler(azure_dns_app.anmeldefehler_text(roh) or f"Microsoft meldet: {angaben['error'][0]}", roh)
    code, state = angaben.get("code", [""])[0], angaben.get("state", [""])[0]
    if not code or not state:
        raise Fehler("Die Adresse enthält keinen Code. Kopiere die ganze Adresse aus der Adressleiste des Anmeldefensters "
                     "(http://localhost/?code=…&state=…).")
    try:
        return azure_dns_app.anmeldung_einloesen(code, state)["vorgang"]
    except azure_dns_app.AnmeldungAbgelaufen:
        raise Fehler("Die Anmeldung bei Azure ist abgelaufen. Melde dich erneut an.") from None
    except EinrichtungFehler as exc:
        raise Fehler(str(exc), getattr(exc, "details", "")) from None


def _vorgang(vorgang: str) -> dict:
    try:
        return azure_dns_app._vorgang(vorgang)
    except azure_dns_app.AnmeldungAbgelaufen:
        raise Fehler("Die Anmeldung bei Azure ist abgelaufen. Melde dich erneut an.") from None


def _arm(c: httpx.Client, methode: str, pfad: str, token: str, was: str, *, erlaubt=(), **kw) -> httpx.Response:
    r = c.request(methode, ARM + pfad, headers={"Authorization": f"Bearer {token}"}, **kw)
    if r.status_code >= 400 and r.status_code not in erlaubt:
        code = ""
        try:
            code = (r.json().get("error") or {}).get("code", "")
        except ValueError:
            pass
        if r.status_code == 403 or code in ("AuthorizationFailed", "LinkedAuthorizationFailed"):
            raise Fehler(f"{was}: Dir fehlt in Azure das Recht dazu. Nötig ist auf der Ressourcengruppe „Besitzer“ oder "
                         "„Mitwirkender“ zusammen mit „Administrator für Benutzerzugriff“.", f"HTTP {r.status_code}: {r.text[:600]}")
        raise Fehler(f"{was}: Azure antwortet HTTP {r.status_code}{' (' + code + ')' if code else ''}.", r.text[:600])
    return r


def auswahl(vorgang: str, *, client: httpx.Client | None = None) -> dict:
    """Abonnements, je Abonnement die Ressourcengruppen, und ein freier Name für das Speicherkonto."""
    from dns_provider import azure_einrichtung as ae
    v = _vorgang(vorgang)
    c = client or httpx.Client(timeout=30, verify=azure_dns_app._tls_pruefung())
    try:
        abos = ae.abonnements(v["arm"], client=c)
        for a in abos:
            r = _arm(c, "GET", f"/subscriptions/{a['subscriptionId']}/resourcegroups?api-version={GRUPPEN_API}", v["arm"],
                     "Ressourcengruppen lesen", erlaubt=(403,))
            a["gruppen"] = sorted(({"name": g["name"], "location": g.get("location", "")} for g in (r.json().get("value") or [])
                                   if r.status_code < 400), key=lambda g: g["name"].lower())
    finally:
        if client is None:
            c.close()
    v["abos"] = {a["subscriptionId"]: a for a in abos}
    return {"abos": abos, "name": "exosig" + secrets.token_hex(5), "tage": TAGE_VORGABE, "tenant": v["tenant"]}


def name_frei(vorgang: str, abo: str, name: str, *, client: httpx.Client | None = None) -> tuple[bool, str]:
    if not re.fullmatch(r"[a-z0-9]{3,24}", name or ""):
        return False, "Der Name braucht 3 bis 24 Kleinbuchstaben oder Ziffern."
    v = _vorgang(vorgang)
    c = client or httpx.Client(timeout=30, verify=azure_dns_app._tls_pruefung())
    try:
        r = _arm(c, "POST", f"/subscriptions/{abo}/providers/Microsoft.Storage/checkNameAvailability?api-version={STORAGE_API}",
                 v["arm"], "Namen prüfen", json={"name": name, "type": "Microsoft.Storage/storageAccounts"})
    finally:
        if client is None:
            c.close()
    d = r.json()
    return bool(d.get("nameAvailable")), "" if d.get("nameAvailable") else "Den Namen gibt es in Azure schon. Wähle einen anderen."


# ── Anlegen ─────────────────────────────────────────────────────────────────

def anzeigename() -> str:
    return azure_dns_app.basisname() + NAMENSZUSATZ


def rollen_kennung(konto_id: str) -> str:
    """Feste Kennung der eigenen Rolle je Speicherkonto: Ein zweiter Lauf trifft dieselbe Rolle."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "exo-sicherung-anlegen:" + konto_id.lower()))


def _warten_bis_bereit(c, pfad: str, token: str, warten, versuche: int = 40) -> dict:
    for _ in range(versuche):
        r = _arm(c, "GET", pfad, token, "Speicherkonto lesen", erlaubt=(404,))
        d = r.json() if r.status_code == 200 else {}
        zustand = (d.get("properties") or {}).get("provisioningState", "")
        if zustand == "Succeeded":
            return d
        if zustand == "Failed":
            raise Fehler("Azure konnte das Speicherkonto nicht anlegen.", r.text[:600])
        warten(5)
    raise Fehler("Das Speicherkonto ist nach drei Minuten noch nicht bereit. Starte die Einrichtung in ein paar Minuten erneut.")


def anlegen(vorgang: str, abo: str, gruppe: str, region: str, konto: str, tage: int, gespeichert: dict, *,
            client: httpx.Client | None = None, warten=time.sleep, probe_frist: float = PROBE_FRIST_S) -> dict:
    """Alles anlegen und die Rechte belegen. → die Angaben für den Zustand der Sicherung (d["azure"]), samt `rechte`.
    `gespeichert`: bisherige Angaben (d["azure"]) — deren App wird wiederverwendet, eine fremde gleichnamige nie."""
    from dns_provider import azure_einrichtung as ae
    v = _vorgang(vorgang)
    if abo not in (v.get("abos") or {}):
        raise Fehler("Dieses Abonnement stand nicht in der Liste. Wähle es erneut.")
    if not re.fullmatch(r"[-\w._()]{1,90}", gruppe or "") or not re.fullmatch(r"[a-z0-9]{2,40}", region or ""):
        raise Fehler("Ressourcengruppe oder Region ist ungültig.")
    if not re.fullmatch(r"[a-z0-9]{3,24}", konto or ""):
        raise Fehler("Der Name des Speicherkontos braucht 3 bis 24 Kleinbuchstaben oder Ziffern.")
    if not TAGE_MIN <= int(tage) <= TAGE_MAX:
        raise Fehler(f"Aufbewahren geht von {TAGE_MIN} bis {TAGE_MAX} Tagen.")
    rg = f"/subscriptions/{abo}/resourceGroups/{urllib.parse.quote(gruppe)}"
    konto_id = f"{rg}/providers/Microsoft.Storage/storageAccounts/{konto}"
    container_id = f"{konto_id}/blobServices/default/containers/{CONTAINER}"
    name = anzeigename()
    key_pem, cert_pem, cert_der = ae.zertifikat_erzeugen(name, LAUFZEIT_TAGE)
    c = client or httpx.Client(timeout=60, verify=azure_dns_app._tls_pruefung())
    try:
        _arm(c, "PUT", f"{rg}?api-version={GRUPPEN_API}", v["arm"], "Ressourcengruppe anlegen", json={"location": region}) \
            if _arm(c, "GET", f"{rg}?api-version={GRUPPEN_API}", v["arm"], "Ressourcengruppe lesen", erlaubt=(404,)).status_code == 404 else None
        _arm(c, "PUT", f"{konto_id}?api-version={STORAGE_API}", v["arm"], "Speicherkonto anlegen", json={
            "location": region, "kind": "StorageV2", "sku": {"name": "Standard_LRS"},
            "properties": {"supportsHttpsTrafficOnly": True, "minimumTlsVersion": "TLS1_2", "allowBlobPublicAccess": False,
                           "allowSharedKeyAccess": False, "accessTier": "Hot"}})
        _warten_bis_bereit(c, f"{konto_id}?api-version={STORAGE_API}", v["arm"], warten)
        _arm(c, "PUT", f"{konto_id}/blobServices/default?api-version={STORAGE_API}", v["arm"], "Wiederherstellung gelöschter Dateien",
             json={"properties": {"deleteRetentionPolicy": {"enabled": True, "days": WIEDERHERSTELLBAR_TAGE}}})
        _arm(c, "PUT", f"{container_id}?api-version={STORAGE_API}", v["arm"], "Container anlegen",
             json={"properties": {"publicAccess": "None"}})
        _arm(c, "PUT", f"{konto_id}/managementPolicies/default?api-version={STORAGE_API}", v["arm"], "Löschregel anlegen", json={
            "properties": {"policy": {"rules": [{"enabled": True, "name": "sicherungen-loeschen", "type": "Lifecycle", "definition": {
                "filters": {"blobTypes": ["blockBlob"], "prefixMatch": [CONTAINER + "/"]},
                "actions": {"baseBlob": {"delete": {"daysAfterCreationGreaterThan": int(tage)}}}}}]}}})
        rolle = rollen_kennung(konto_id)
        _arm(c, "PUT", f"{rg}/providers/Microsoft.Authorization/roleDefinitions/{rolle}?api-version={ROLLEN_API}", v["arm"],
             "Rolle „nur anlegen“ anlegen", json={"properties": {
                 "roleName": f"{name} ({konto})", "type": "CustomRole",
                 "description": "Darf im Container der Sicherungen nur neue Dateien anlegen.",
                 "permissions": [{"actions": [], "notActions": [], "dataActions": [RECHT], "notDataActions": []}],
                 "assignableScopes": [rg]}})
        _eigene_app_pruefen(c, v, name, gespeichert)
        app = ae.app_anlegen(v["graph"], name, cert_der, client=c, warten=warten)
        _zuweisen(c, v["arm"], container_id, f"{rg}/providers/Microsoft.Authorization/roleDefinitions/{rolle}", app["sp_id"], warten)
    finally:
        if client is None:
            c.close()
    from cryptography import x509
    angaben = {"konto": konto, "container": CONTAINER, "tenant": v["tenant"], "app_id": app["app_id"], "objekt_id": app["objekt_id"],
               "key_id": app["key_id"], "key_alt": {}, "zertifikat": key_pem + cert_pem, "abo": abo, "gruppe": gruppe, "region": region,
               "tage": int(tage), "bis": x509.load_der_x509_certificate(cert_der).not_valid_after_utc.date().isoformat()}
    angaben["rechte"] = rechte_belegen(angaben, warten=warten, frist=probe_frist)
    log.info("Azure-Sicherung eingerichtet: Konto %s, App %s (%s), Rechte %s", konto, name, app["app_id"], angaben["rechte"])
    return angaben


def _eigene_app_pruefen(c, v: dict, name: str, gespeichert: dict) -> None:
    """Gibt es eine gleichnamige App, die nicht die gespeicherte ist, wird sie nicht übernommen (sie gehört wohl einer zweiten
    Installation mit demselben Namen; ihr Zertifikat würde ersetzt)."""
    lit = name.replace("'", "''")
    r = c.get("https://graph.microsoft.com/v1.0/applications", headers={"Authorization": f"Bearer {v['graph']}"},
              params={"$filter": f"displayName eq '{lit}'", "$select": "id,appId"})
    if r.status_code >= 400:
        raise Fehler(f"App-Registrierung suchen: Microsoft Graph antwortet HTTP {r.status_code}.", r.text[:600])
    gleichnamig = [a.get("appId") for a in (r.json().get("value") or [])]
    eigene = (gespeichert or {}).get("app_id") if (gespeichert or {}).get("tenant", "").lower() == v["tenant"].lower() else ""
    fremde = [a for a in gleichnamig if a != eigene]
    if fremde:
        raise Fehler(f"In Microsoft Entra gibt es schon eine App „{name}“, die nicht zu dieser Installation gehört. Gib dieser "
                     "Installation einen eigenen Namen, oder lösche die fremde App in Entra, wenn sie verwaist ist.",
                     f"gleichnamige Apps: {', '.join(gleichnamig)}")


def _zuweisen(c, arm_token: str, scope: str, rolle_id: str, sp_id: str, warten, wiederholungen: int = 6) -> None:
    url = f"{scope}/providers/Microsoft.Authorization/roleAssignments/{uuid.uuid4()}?api-version={ROLLEN_API}"
    rumpf = {"properties": {"roleDefinitionId": rolle_id, "principalId": sp_id, "principalType": "ServicePrincipal"}}
    for versuch in range(wiederholungen + 1):
        r = _arm(c, "PUT", url, arm_token, "Rolle auf dem Container zuweisen", erlaubt=(400, 409), json=rumpf)
        code = ""
        try:
            code = (r.json().get("error") or {}).get("code", "")
        except ValueError:
            pass
        if r.status_code < 400 or code == "RoleAssignmentExists":
            return
        # Neuer Dienstprinzipal bzw. neue Rolle sind noch nicht repliziert.
        if code in ("PrincipalNotFound", "RoleDefinitionDoesNotExist") and versuch < wiederholungen:
            warten(10 * (versuch + 1))
            continue
        raise Fehler(f"Rolle auf dem Container zuweisen: Azure antwortet HTTP {r.status_code} ({code}).", r.text[:600])


def rechte_belegen(angaben: dict, *, warten=time.sleep, frist: float = PROBE_FRIST_S) -> dict:
    """`Azure.rechte_pruefen`, bis das Anlegen gelingt oder die Frist um ist (Zuweisungen wirken verzögert)."""
    ziel = sicherung_ziele.Azure(angaben, "rechteprobe")
    ende = time.monotonic() + frist
    while True:
        try:
            erg = ziel.rechte_pruefen()
        except sicherung_ziele.Zielfehler as exc:
            erg = {"anlegen": False, "fehler": str(exc)}
        if erg.get("anlegen") or time.monotonic() + PROBE_ABSTAND_S > ende:
            return erg
        warten(PROBE_ABSTAND_S)


def rechte_text(erg: dict) -> tuple[bool, str]:
    """(alles wie erwartet, Satz für den Administrator)."""
    if not erg.get("anlegen"):
        return False, ("Die App darf in Azure noch keine Datei anlegen. Die Rolle wirkt manchmal erst nach einigen Minuten; prüfe "
                       "die Rechte später erneut. " + str(erg.get("fehler") or "")).strip()
    zu_viel = [w for k, w in (("ueberschreiben", "überschreiben"), ("lesen", "lesen"), ("auflisten", "auflisten"),
                              ("loeschen", "löschen")) if not erg.get(k)]
    if zu_viel:
        return False, (f"Die App darf mehr als nötig: {', '.join(zu_viel)}. Wer den Server übernimmt, könnte das auch. Entferne in "
                       "Azure weitere Rollen der App auf dem Speicherkonto, seiner Ressourcengruppe oder dem Abonnement.")
    return True, "Die App darf neue Sicherungen anlegen und sonst nichts: kein Lesen, Überschreiben oder Löschen."


# ── Einrichten im Hintergrund ────────────────────────────────────────────────

_laeufe: dict[str, dict] = {}
_sperre = threading.Lock()


def anlegen_starten(vorgang: str, angaben: dict, gespeichert: dict, fertig) -> dict:
    """`anlegen` in einem Faden; `fertig(angaben)` speichert das Ergebnis. Läuft schon einer, dessen Stand."""
    _vorgang(vorgang)
    with _sperre:
        st = _laeufe.get(vorgang)
        if st and st["zustand"] == "laeuft":
            return dict(st)
        st = _laeufe[vorgang] = {"zustand": "laeuft"}

    def arbeit():
        try:
            erg = anlegen(vorgang, angaben["abo"], angaben["gruppe"], angaben["region"], angaben["konto"], int(angaben["tage"]), gespeichert)
            fertig(erg)
            ok, text = rechte_text(erg["rechte"])
            st.update(zustand="fertig", passt=ok, text=text)
            azure_dns_app.vorgang_verwerfen(vorgang)
        except Fehler as exc:
            st.update(zustand="fehler", text=str(exc), details=exc.details)
        except Exception as exc:                                  # noqa: BLE001
            log.exception("Azure-Sicherung einrichten")
            st.update(zustand="fehler", text=f"Unerwarteter Fehler: {type(exc).__name__}", details=str(exc)[:600])
    threading.Thread(target=arbeit, name="azure-sicherung", daemon=True).start()
    return dict(st)


def anlegen_stand(vorgang: str) -> dict:
    return dict(_laeufe.get(vorgang) or {"zustand": "unbekannt"})


# ── Erneuerung im Tageslauf ──────────────────────────────────────────────────

def erneuern(angaben: dict, heute: _dt.date | None = None, *, client: httpx.Client | None = None) -> dict | None:
    """Neue Angaben, wenn sich etwas geändert hat, sonst None. Erst das alte entfernen (am Tag nach addKey), dann ggf. neu anhängen."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from dns_provider import azure_einrichtung as ae
    if not angaben or not angaben.get("zertifikat"):
        return None
    heute = heute or _dt.date.today()
    pem = angaben["zertifikat"].encode()
    cert = x509.load_pem_x509_certificate(pem)
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    neu = dict(angaben)
    alt = angaben.get("key_alt") or {}
    if alt and not alt.get("key_id"):                        # die Kennung des alten war unbekannt: nichts zu entfernen
        neu["key_alt"], alt = {}, {}
    if alt.get("key_id") and alt.get("seit") != heute.isoformat():
        ae.schluessel_entfernen(angaben["tenant"], angaben["app_id"], angaben["objekt_id"], pem, cert_der, alt["key_id"], client=client)
        neu["key_alt"] = {}
        log.info("Azure-Sicherung: altes Zertifikat der App entfernt")
        return neu
    if alt or (cert.not_valid_after_utc.date() - heute).days > ERNEUERN_AB_TAGEN:
        return None
    key_pem, cert_pem, neu_der = ae.zertifikat_erzeugen(anzeigename(), LAUFZEIT_TAGE)
    kc = ae.schluessel_erneuern(angaben["tenant"], angaben["app_id"], angaben["objekt_id"], pem, cert_der, neu_der, client=client)
    neu.update(zertifikat=key_pem + cert_pem, key_id=str(kc.get("keyId") or ""), key_alt={"key_id": angaben.get("key_id") or "",
               "seit": heute.isoformat()}, bis=x509.load_der_x509_certificate(neu_der).not_valid_after_utc.date().isoformat())
    log.info("Azure-Sicherung: neues Zertifikat der App bis %s", neu["bis"])
    return neu
