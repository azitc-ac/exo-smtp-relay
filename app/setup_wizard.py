"""Einrichtung über Microsoft Graph — nach der Anmeldung als Entra-Administrator.

Sieht nach einem Klick aus, tut im Hintergrund fünf Dinge (aus dem Gateway
übernommen, auf das Relay zugeschnitten):

  1. Tenant erkennen: Erstdomäne und daraus den Smarthost.
  2. App-Registrierung „<Name>" anlegen oder wiederverwenden — mit genau EINER
     Berechtigung: `Exchange.ManageAsApp`. Kein Graph, kein Geheimnis: Der
     Dienst spricht Exchange nur per PowerShell mit Zertifikat.
  3. Zustimmung erteilen und die Rolle Exchange-Administrator zuweisen —
     nur für die Einrichtung; nach dem Connector stuft `rechte.herabstufen()`
     die App auf Lesen zurück (seit 0.2.8).
  4. Auth-Zertifikat erzeugen (`auth_cert.py`) und den öffentlichen Teil an die
     App-Registrierung hängen.
  5. Die Login-App selbst anlegen (oder wiederverwenden), falls noch keine Client-ID
     gesetzt ist, und die Rückadresse dieses Dienstes dort nachtragen, damit der
     nächste Login ohne Copy-Paste läuft.

Alle Aufrufe sind idempotent: Ein zweiter Lauf (etwa nach einem Fehler) ändert
nichts, was schon stimmt, und erneuert nur das Zertifikat.
"""
from __future__ import annotations

import base64
import logging

import auth_cert
import config
import settings_store

log = logging.getLogger(__name__)

GRAPH = "https://graph.microsoft.com/v1.0"
_EXO_APP_ID = "00000002-0000-0ff1-ce00-000000000000"                  # Exchange Online
_EXO_MANAGE_AS_APP = "dc50a0fb-09a3-484d-be87-e023b12c6440"           # Exchange.ManageAsApp

# In Tests austauschbar (httpx.MockTransport).
_transport = None


async def _gh(method: str, url: str, token: str, **kwargs) -> dict:
    import httpx
    import tls_vertrauen
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=30, transport=_transport,
                                 verify=tls_vertrauen.client_kontext()) as client:
        resp = await getattr(client, method)(url, headers=headers, **kwargs)
    if not resp.is_success:
        raise RuntimeError(f"Graph {method.upper()} {url} → {resp.status_code}: {resp.text[:400]}")
    return resp.json() if resp.content else {}


def _odata(text: str) -> str:
    return text.replace("'", "''")


# ── 1. Tenant ────────────────────────────────────────────────────────────────

async def discover_tenant(token: str) -> dict:
    data = await _gh("get", f"{GRAPH}/organization?$select=id,verifiedDomains", token)
    orgs = data.get("value", [])
    if not orgs:
        raise RuntimeError("Keine Organisation im Token")
    org = orgs[0]
    domains = org.get("verifiedDomains", [])
    initial = next((d["name"] for d in domains if d.get("isInitial")), None)
    if not initial:
        raise RuntimeError("Erstdomäne (.onmicrosoft.com) nicht bestimmbar")
    smarthost = initial.replace(".onmicrosoft.com", ".mail.protection.outlook.com")
    return {"tenant_id": org["id"], "tenant_domain": initial, "smarthost": smarthost}


# ── 2./3. App-Registrierung, Zustimmung, Rolle ───────────────────────────────

async def _sp_id_for(token: str, app_id: str) -> str:
    data = await _gh("get", f"{GRAPH}/servicePrincipals?$filter=appId eq '{app_id}'&$select=id", token)
    items = data.get("value", [])
    if not items:
        raise RuntimeError(f"Service Principal für {app_id} nicht gefunden")
    return items[0]["id"]


def app_name() -> str:
    """Name der App-Registrierung — EINE App je Relay-Installation (Entscheidung Alex 02.12.2026).

    Bis 0.2.72 hieß sie für alle Relays gleich („EXO SMTP Relay“) und wurde über den Namen
    wiederverwendet; `_upload_key_credential` ersetzt die Schlüssel per PATCH komplett. Ein zweites
    Relay im selben Tenant nahm dem ersten so die Exchange-Anmeldung (HV1-Test 02.12.2026, DEV-Tenant,
    relay-win und relay-lnx-test). Der Hostname aus Schritt 2 unterscheidet die Installationen."""
    import socket
    basis = (settings_store.get("GATEWAY_NAME") or "EXO SMTP Relay").strip()
    host = (settings_store.get("PUBLIC_HOSTNAME") or "").strip() or socket.gethostname()
    return f"{basis} ({host})"


async def create_app_registration(token: str) -> dict:
    name = app_name()
    # Wiederverwenden NUR eine App, die zu DIESER Installation gehört: die gespeicherte eigene, wenn sie
    # noch existiert und diesen Namen trägt — sonst eine gleichnamige (z. B. nach Neuinstallation).
    # Eine gespeicherte App mit dem alten, gemeinsamen Namen wird NICHT weiterbenutzt: Andere Relays
    # im Tenant hängen an ihr, ihre Schlüssel zu ersetzen sperrte sie aus.
    apps = []
    gespeichert = (settings_store.get("APP_OBJECT_ID") or "").strip()
    if gespeichert and settings_store.get("APP_EIGEN"):
        try:
            eigene = await _gh("get", f"{GRAPH}/applications/{gespeichert}?$select=id,appId,displayName", token)
            if eigene.get("displayName") == name:
                apps = [eigene]
            else:
                log.warning("Gespeicherte App %s heißt „%s“, nicht „%s“ — evtl. von mehreren Relays geteilt; "
                            "lege eine eigene an", eigene.get("appId"), eigene.get("displayName"), name)
        except Exception as exc:                              # noqa: BLE001
            log.warning("Gespeicherte App %s nicht abrufbar (%s) — suche/lege neu an", gespeichert, exc)
    if not apps:
        existing = await _gh("get", f"{GRAPH}/applications?$filter=displayName eq '{_odata(name)}'"
                                    "&$select=id,appId", token)
        apps = existing.get("value", [])
    if apps:
        obj_id, app_id = apps[0]["id"], apps[0]["appId"]
        log.info("App-Registrierung wiederverwendet: appId=%s (%s)", app_id, name)
    else:
        app = await _gh("post", f"{GRAPH}/applications", token, json={
            "displayName": name,
            "signInAudience": "AzureADMyOrg",
            "requiredResourceAccess": [{
                "resourceAppId": _EXO_APP_ID,
                "resourceAccess": [{"id": _EXO_MANAGE_AS_APP, "type": "Role"}],
            }],
        })
        obj_id, app_id = app["id"], app["appId"]
        log.info("App-Registrierung angelegt: appId=%s", app_id)

    sp = await _gh("get", f"{GRAPH}/servicePrincipals?$filter=appId eq '{app_id}'&$select=id", token)
    items = sp.get("value", [])
    if items:
        sp_id = items[0]["id"]
    else:
        sp_id = (await _gh("post", f"{GRAPH}/servicePrincipals", token, json={"appId": app_id}))["id"]
        log.info("Service Principal angelegt: %s", sp_id)

    # Zustimmung: Exchange.ManageAsApp. Ein zweiter Lauf meldet „already exists" — Warnung, kein Abbruch.
    try:
        exo_sp = await _sp_id_for(token, _EXO_APP_ID)
        await _gh("post", f"{GRAPH}/servicePrincipals/{sp_id}/appRoleAssignments", token,
                  json={"principalId": sp_id, "resourceId": exo_sp, "appRoleId": _EXO_MANAGE_AS_APP})
        log.info("Zustimmung für Exchange.ManageAsApp erteilt")
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Zustimmung nicht erteilt (bereits vorhanden?): %s", exc)
    # Ab hier ist es die eigene App des Relays — erst damit darf `rechte` sie
    # herabstufen (siehe dort: die mitbenutzte App des Gateways nie).
    settings_store.update({"CLIENT_ID": app_id, "APP_OBJECT_ID": obj_id,
                           "APP_SP_ID": sp_id, "APP_EIGEN": True, "APP_NAME": name})
    import rechte
    try:
        await rechte.adminrolle_zuweisen(token)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Rolle nicht zugewiesen: %s", exc)
    return {"app_id": app_id, "app_object_id": obj_id, "sp_id": sp_id}


# ── 4. Zertifikat ────────────────────────────────────────────────────────────

async def _upload_key_credential(token: str, app_object_id: str, cert_der: bytes) -> str:
    """Den Schlüssel der App auf GENAU dieses Zertifikat setzen (PATCH ersetzt alle).

    Die `keyId` vergeben wir selbst und merken sie: Die App kann ihre eigenen
    Schlüssel ohne Graph-Recht nicht auflisten, braucht die Kennung aber, um
    beim Erneuern den alten per `removeKey` zu entfernen (`auth_cert.erneuern`).
    Ablauf = Ablauf des Zertifikats, nicht pauschal zehn Jahre."""
    import uuid
    from cryptography import x509
    cert = x509.load_der_x509_certificate(cert_der)
    key_id = str(uuid.uuid4())
    await _gh("patch", f"{GRAPH}/applications/{app_object_id}", token, json={
        "keyCredentials": [{"type": "AsymmetricX509Cert", "usage": "Verify", "keyId": key_id,
                            "key": base64.b64encode(cert_der).decode(),
                            "endDateTime": cert.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ")}]})
    # PATCH hat alle anderen Schlüssel entfernt — ein noch auszutragender ist damit weg.
    settings_store.update({"AUTH_KEY_ID": key_id, "AUTH_KEY_ALT": {}})
    return key_id


# ── 5. Rückadresse an der Login-App ──────────────────────────────────────────

def sso_redirect_uri() -> str:
    """Die öffentliche Rückadresse dieses Dienstes."""
    host = (settings_store.get("PUBLIC_HOSTNAME") or "").strip()
    if not host:
        return ""
    port = config.WEBUI_PORT
    return f"https://{host}{'' if port == 443 else f':{port}'}/auth/callback"


def localhost_redirect_uri() -> str:
    return f"http://localhost:{config.WEBUI_PORT}/auth/callback"


def fallback_redirect_uri() -> str:
    """Rückadresse für den allerersten Login über Microsofts Graph-CLI-App (noch keine
    eigene Login-App). Deren Registrierung kennt nur `http://localhost` ohne Pfad — Port
    wird bei Loopback ignoriert, ein Pfad wie /auth/callback führt zu AADSTS50011."""
    return "http://localhost"


def aktuelle_localhost_uri() -> str:
    """Die Localhost-Rückadresse, die der Copy-Paste-Weg gerade benutzt."""
    if (settings_store.get("BOOTSTRAP_CLIENT_ID") or "").strip():
        return localhost_redirect_uri()
    return fallback_redirect_uri()


async def ensure_login_app(token: str) -> str:
    """Login-App (Public Client) anlegen oder wiederverwenden und ihre Client-ID merken.

    Reihenfolge: gesetzte Client-ID, wenn es die App im Tenant noch gibt — sonst die App
    namens „<GATEWAY_NAME> Login“ — sonst neu anlegen. Eine gesetzte, aber gelöschte ID
    (oder eine aus einem anderen Tenant, z. B. nach Wiederherstellung) wird ersetzt: Ein Feld
    zum Ändern gibt es seit 0.3.1-beta nicht mehr. Grenze: Wurde GATEWAY_NAME geändert UND
    ist die ID weg, findet die Namenssuche die alte App nicht, es entsteht eine zweite.
    Henne-Ei: Das Token für diesen Aufruf stammt aus dem Login über die Graph-CLI-App
    (pkce.client_fuer); die Rechte-Logins laufen danach über die eigene App."""
    gesetzt = (settings_store.get("BOOTSTRAP_CLIENT_ID") or "").strip()
    if gesetzt:
        da = await _gh("get", f"{GRAPH}/applications?$filter=appId eq '{_odata(gesetzt)}'&$select=id", token)
        if da.get("value"):
            return gesetzt
        log.warning("Login-App %s gibt es im Tenant nicht (mehr) — wird erkannt oder neu angelegt", gesetzt)
    name = f"{settings_store.get('GATEWAY_NAME') or 'EXO SMTP Relay'} Login"
    uris = [localhost_redirect_uri()]
    if sso_redirect_uri():
        uris.append(sso_redirect_uri())
    vorhanden = await _gh("get", f"{GRAPH}/applications?$filter=displayName eq '{_odata(name)}'"
                                 "&$select=id,appId", token)
    apps = vorhanden.get("value", [])
    if apps:
        app_id = apps[0]["appId"]
        log.info("Login-App wiederverwendet: appId=%s", app_id)
    else:
        app = await _gh("post", f"{GRAPH}/applications", token, json={
            "displayName": name, "signInAudience": "AzureADMyOrg",
            "isFallbackPublicClient": True, "publicClient": {"redirectUris": uris}})
        app_id = app["appId"]
        log.info("Login-App angelegt: appId=%s", app_id)
    sp = await _gh("get", f"{GRAPH}/servicePrincipals?$filter=appId eq '{app_id}'&$select=id", token)
    if not sp.get("value"):
        await _gh("post", f"{GRAPH}/servicePrincipals", token, json={"appId": app_id})
    settings_store.update({"BOOTSTRAP_CLIENT_ID": app_id})
    return app_id


async def patch_bootstrap_redirect_uri(token: str, herkunft: str = "") -> None:
    """Rückadressen an der Login-App nachtragen: localhost, der öffentliche Name und — seit
    0.2.61 — die Adresse, über die der Admin die Oberfläche aufrief (`herkunft`). Nur die
    letzte erreicht sein Browser sicher; der öffentliche Name löst oft nur von aussen auf.
    `herkunft` geht in einem EIGENEN Schritt: Lehnt Entra sie ab (z. B. eine IP-Adresse —
    Annahme, nicht gemessen), bleiben die anderen eingetragen."""
    bootstrap = (settings_store.get("BOOTSTRAP_CLIENT_ID") or "").strip()
    uri = sso_redirect_uri()
    if not bootstrap:
        return
    try:
        resp = await _gh("get", f"{GRAPH}/applications?$filter=appId eq '{bootstrap}'"
                                "&$select=id,publicClient", token)
        apps = resp.get("value", [])
        if not apps:
            log.warning("Login-App %s nicht im Verzeichnis gefunden", bootstrap)
            return
        uris = list(apps[0].get("publicClient", {}).get("redirectUris", []))
        fehlend = [u for u in (localhost_redirect_uri(), uri) if u and u not in uris]
        if fehlend:
            uris.extend(fehlend)
            await _gh("patch", f"{GRAPH}/applications/{apps[0]['id']}", token,
                      json={"publicClient": {"redirectUris": uris}})
            log.info("Rückadresse(n) %s an der Login-App nachgetragen", ", ".join(fehlend))
        settings_store.update({"BOOTSTRAP_REDIRECT_URIS": uris})
        if herkunft.startswith("https://") and herkunft not in uris:
            try:
                await _gh("patch", f"{GRAPH}/applications/{apps[0]['id']}", token,
                          json={"publicClient": {"redirectUris": uris + [herkunft]}})
                settings_store.update({"BOOTSTRAP_REDIRECT_URIS": uris + [herkunft]})
                log.info("Rückadresse %s (Aufruf-Adresse) an der Login-App nachgetragen", herkunft)
            except Exception as exc:                          # noqa: BLE001
                log.warning("Aufruf-Adresse %s nicht nachgetragen — Login bleibt beim "
                            "Copy-Paste-Weg: %s", herkunft, exc)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Login-App nicht nachgetragen: %s", exc)


# ── Alles zusammen ───────────────────────────────────────────────────────────

async def run_post_auth_setup(token: str, gueltig_s: int | None = None, herkunft: str = "") -> dict:
    tenant = await discover_tenant(token)
    patch = {"TENANT_ID": tenant["tenant_id"], "TENANT_DOMAIN": tenant["tenant_domain"]}
    if not (settings_store.get("EXO_SMARTHOST") or "").strip():
        patch["EXO_SMARTHOST"] = tenant["smarthost"]
    settings_store.update(patch)

    # Das Admin-Token nur im Speicher und nur bis zu seinem Ablauf: Damit stuft
    # der Connector-Schritt die App danach auf Lesen herab (`rechte`).
    import rechte
    rechte.merke_admin_token(token, gueltig_s)

    app = await create_app_registration(token)

    ergebnis = {"tenant": tenant, "app_id": app["app_id"]}
    try:
        auth_cert.erzeugen()
        await _upload_key_credential(token, app["app_object_id"], auth_cert.public_cer())
        settings_store.update({"AZURE_APP_CREATED": True})
        ergebnis["auth_cert"] = auth_cert.info()
        log.info("Auth-Zertifikat erzeugt und hochgeladen")
    except Exception as exc:                                  # noqa: BLE001
        log.error("Auth-Zertifikat: %s", exc)
        ergebnis["auth_cert_error"] = str(exc)

    try:
        ergebnis["login_app_id"] = await ensure_login_app(token)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Login-App nicht angelegt (nächster Login versucht es erneut): %s", exc)
        ergebnis["login_app_error"] = str(exc)
    await patch_bootstrap_redirect_uri(token, herkunft)
    return ergebnis
