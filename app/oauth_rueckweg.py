"""OAuth2 für den Rückweg auf Port 587 („587 mit OAuth“): Token holen und die SMTP-Anmeldung XOAUTH2 bauen.

Drei Flows:

* **clientcredentials** — App-only mit Zertifikat ODER Secret der eigenen OAuth-App (`oauth_app`), Scope `…/.default`,
  `user=` ist der Absender (From).
* **authcode** — Anmeldung des Admins im Browser (PKCE), Rückleitung auf die Relay-Adresse; danach trägt das
  Refresh-Token den Betrieb. `user=` ist der Anmelde-Benutzer.
* **devicecode** — Code wird angezeigt, Anmeldung auf einem anderen Gerät; Betrieb wie authcode.

Das Refresh-Token liegt NUR in der Geheimablage (`geheimspeicher`), nie in `settings.json`, nie im Protokoll.
Alle HTTP-Aufrufe an Entra laufen über `_post` (eine Nahtstelle, in Tests ersetzbar).
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import threading
import time
import urllib.parse
from dataclasses import dataclass

import geheimspeicher

log = logging.getLogger("relay.oauth")

SCOPE_APP = "https://outlook.office365.com/.default"
SCOPE_DELEGIERT = "https://outlook.office365.com/SMTP.Send offline_access"
FLOWS = ("clientcredentials", "authcode", "devicecode")
REFRESH_NAME = "OAUTH_REFRESH_TOKEN"
_SITZUNG_TTL = 600
_sitzungen: dict[str, dict] = {}
_cache: dict[str, "Token"] = {}
_lock = threading.Lock()


class OAuthFehler(RuntimeError):
    """Fehler mit einem Text, den ein Admin ohne Vorwissen versteht (was ist passiert, was tun)."""


@dataclass
class Token:
    zugang: str
    ablauf: float                  # time.monotonic()
    benutzer: str = ""             # upn des Tokens (delegiert)

    def gueltig(self) -> bool:
        return time.monotonic() < self.ablauf - 120


# ── XOAUTH2 ──────────────────────────────────────────────────────────────────

def xoauth2(benutzer: str, zugang: str) -> str:
    """SASL XOAUTH2: `user=<benutzer>^Aauth=Bearer <token>^A^A` (^A = 0x01)."""
    return f"user={benutzer}\x01auth=Bearer {zugang}\x01\x01"


# ── Fehlertexte ──────────────────────────────────────────────────────────────

_AADSTS = {
    "7000218": "Die App ist nicht als öffentlicher Client freigegeben. Entra Admin Center → App-Registrierung → "
               "Authentifizierung → „Öffentliche Clientflows zulassen“ auf Ja stellen.",
    "50011": "Die Rückleitungsadresse ist in der App-Registrierung nicht eingetragen. Entra Admin Center → App → "
             "Authentifizierung → Umleitungs-URI genau so eintragen, wie sie das Relay anzeigt.",
    "65001": "Die Zustimmung fehlt. Ein Administrator muss in der App-Registrierung unter API-Berechtigungen die "
             "Zustimmung erteilen (delegiert SMTP.Send, App-only SMTP.SendAsApp).",
    "700016": "Die App-ID ist in diesem Mandanten unbekannt. App-ID und Mandant prüfen.",
    "7000215": "Das Geheimnis der App ist ungültig oder abgelaufen.",
    "700027": "Das Zertifikat passt nicht zur App-Registrierung. Zertifikat unter „Zertifikate & Geheimnisse“ der App "
              "hochladen.",
    "70000": "Die Anmeldung ist abgelaufen oder widerrufen. Bitte neu anmelden.",
    "70008": "Der Code ist abgelaufen. Bitte neu anmelden.",
    "50076": "Der Benutzer braucht eine mehrstufige Anmeldung (MFA). Bitte neu anmelden.",
    "53003": "Eine Richtlinie für bedingten Zugriff blockiert die Anmeldung.",
}


def aadsts_text(antwort: dict) -> str:
    """Verständlicher Text zu einer Fehlerantwort des Token-Endpunkts."""
    beschreibung = str(antwort.get("error_description") or "")
    code = antwort.get("error") or ""
    treffer = re.search(r"AADSTS(\d+)", beschreibung)
    if treffer and treffer.group(1) in _AADSTS:
        return _AADSTS[treffer.group(1)] + f" (AADSTS{treffer.group(1)})"
    if code == "invalid_grant":
        return _AADSTS["70000"]
    kurz = beschreibung.split("\r\n")[0][:200] or code or "unbekannter Fehler"
    return f"Microsoft hat die Anmeldung abgelehnt: {kurz}"


def smtp_text(code: int, antwort: str) -> str:
    """Verständlicher Text zu einer Ablehnung durch smtp.office365.com bei XOAUTH2."""
    a = antwort or ""
    if "5.7.139" in a or "SmtpClientAuthentication" in a and "disabled" in a:
        return ("SMTP AUTH ist für dieses Postfach oder den Mandanten abgeschaltet. In Exchange Online: "
                "Set-CASMailbox -Identity <Postfach> -SmtpClientAuthenticationDisabled $false (wirkt nach bis zu "
                "einer Stunde).")
    if "5.7.3" in a:
        return ("Das Token ist gültig, aber Exchange lehnt es ab. Entweder wirkt die Freigabe von SMTP AUTH noch "
                "nicht (bis zu einer Stunde), oder der Benutzer in der Anmeldung passt nicht zum Token "
                "(Anmelde-Benutzer prüfen).")
    if "SendAsDenied" in a or "5.7.60" in a:
        return "Dem Konto fehlt das Recht „Senden als“ für diese Absenderadresse."
    return f"Exchange Online hat die Anmeldung abgelehnt ({code}): {a.strip()[:200]}"


# ── HTTP-Nahtstelle ──────────────────────────────────────────────────────────

def _post(url: str, daten: dict) -> dict:
    import httpx
    import tls_vertrauen
    with httpx.Client(timeout=30, verify=tls_vertrauen.client_kontext()) as c:
        r = c.post(url, data=daten)
    try:
        return r.json()
    except ValueError:
        return {"error": "ungueltige_antwort", "error_description": f"HTTP {r.status_code}"}


def _endpunkt(tenant: str, was: str) -> str:
    return f"https://login.microsoftonline.com/{urllib.parse.quote(tenant or 'organizations')}/oauth2/v2.0/{was}"


def _jwt_felder(jwt: str) -> dict:
    try:
        teil = jwt.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4)))
    except Exception:                                         # noqa: BLE001
        return {}


def _token_aus(antwort: dict, tenant_hinweis: str = "") -> Token:
    if "access_token" not in antwort:
        raise OAuthFehler(aadsts_text(antwort))
    felder = _jwt_felder(antwort["access_token"])
    benutzer = str(felder.get("upn") or felder.get("preferred_username") or felder.get("unique_name") or "")
    if antwort.get("refresh_token"):
        geheimspeicher.schreiben(REFRESH_NAME, antwort["refresh_token"])    # rotiert bei jedem Tausch
    return Token(antwort["access_token"], time.monotonic() + int(antwort.get("expires_in") or 3600), benutzer)


# ── Flow clientcredentials (App-only, Zertifikat) ────────────────────────────

def token_app(client_id: str, tenant: str, credential) -> Token:
    """App-only über msal; Scope `…/.default`. `credential`: das Secret (Text) oder {"private_key", "thumbprint"}
    (Zertifikat). Zwischengespeichert bis kurz vor Ablauf."""
    import msal
    with _lock:
        t = _cache.get("app:" + client_id)
        if t and t.gueltig():
            return t
    app = msal.ConfidentialClientApplication(
        client_id, authority=f"https://login.microsoftonline.com/{tenant}",
        client_credential=credential)
    r = app.acquire_token_for_client(scopes=[SCOPE_APP])
    if "access_token" not in r:
        raise OAuthFehler(aadsts_text(r))
    t = Token(r["access_token"], time.monotonic() + int(r.get("expires_in") or 3600))
    with _lock:
        _cache["app:" + client_id] = t
    return t


# ── Flow authcode (PKCE) ─────────────────────────────────────────────────────

def _bereinigen() -> None:
    jetzt = time.monotonic()
    for s in [s for s, v in _sitzungen.items() if jetzt - v["t"] > _SITZUNG_TTL]:
        del _sitzungen[s]


def pkce_start(client_id: str, tenant: str, rueckleitung: str, benutzer_hinweis: str = "") -> tuple[str, str]:
    """→ (state, Anmeldeadresse). Die Sitzung bleibt auf dem Server; der Browser bringt nur `state` und `code`."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    with _lock:
        _bereinigen()
        _sitzungen[state] = {"verifier": verifier, "client_id": client_id, "tenant": tenant,
                             "rueckleitung": rueckleitung, "t": time.monotonic()}
    params = {"client_id": client_id, "response_type": "code", "redirect_uri": rueckleitung,
              "scope": SCOPE_DELEGIERT, "state": state, "code_challenge": challenge,
              "code_challenge_method": "S256", "prompt": "select_account"}
    if benutzer_hinweis:
        params["login_hint"] = benutzer_hinweis
    return state, _endpunkt(tenant, "authorize") + "?" + urllib.parse.urlencode(params)


def pkce_abschliessen(state: str, code: str) -> Token:
    with _lock:
        _bereinigen()
        s = _sitzungen.pop(state, None)
    if s is None:
        raise OAuthFehler("Die Anmeldung ist abgelaufen oder gehört nicht zu dieser Sitzung. Bitte neu anmelden.")
    antwort = _post(_endpunkt(s["tenant"], "token"), {
        "client_id": s["client_id"], "grant_type": "authorization_code", "code": code,
        "redirect_uri": s["rueckleitung"], "code_verifier": s["verifier"], "scope": SCOPE_DELEGIERT})
    return _token_aus(antwort)


# ── Flow devicecode ──────────────────────────────────────────────────────────

def device_start(client_id: str, tenant: str) -> dict:
    """→ {user_code, verification_uri, device_code, interval, expires_in}."""
    antwort = _post(_endpunkt(tenant, "devicecode"), {"client_id": client_id, "scope": SCOPE_DELEGIERT})
    if "device_code" not in antwort:
        raise OAuthFehler(aadsts_text(antwort))
    return {k: antwort.get(k) for k in ("user_code", "verification_uri", "device_code", "interval", "expires_in")}


def device_abfragen(client_id: str, tenant: str, device_code: str) -> tuple[str, str]:
    """→ ("wartet" | "ok" | "fehler", Text). Bei „ok“ ist das Refresh-Token gespeichert."""
    antwort = _post(_endpunkt(tenant, "token"), {
        "client_id": client_id, "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        "device_code": device_code})
    fehler = antwort.get("error")
    if fehler == "authorization_pending":
        return "wartet", "Warte auf die Anmeldung am anderen Gerät."
    if fehler == "slow_down":
        return "wartet", "Warte auf die Anmeldung am anderen Gerät."
    if fehler in ("expired_token", "authorization_declined", "bad_verification_code"):
        return "fehler", ("Der Code ist abgelaufen. Bitte neu anmelden." if fehler == "expired_token"
                          else "Die Anmeldung wurde abgebrochen oder abgelehnt.")
    try:
        _token_aus(antwort)
    except OAuthFehler as exc:
        return "fehler", str(exc)
    return "ok", "Angemeldet."


# ── Betrieb: Token aus dem Refresh-Token ─────────────────────────────────────



def token_delegiert(client_id: str, tenant: str) -> Token:
    """Access-Token aus dem gespeicherten Refresh-Token (rotiert es dabei). Zwischengespeichert bis kurz vor Ablauf."""
    with _lock:
        t = _cache.get(client_id)
        if t and t.gueltig():
            return t
    refresh = geheimspeicher.lesen(REFRESH_NAME)
    if not refresh:
        raise OAuthFehler("Es ist noch keine Anmeldung gespeichert. Bitte unter Einstellungen → Rückweg anmelden.")
    antwort = _post(_endpunkt(tenant, "token"), {
        "client_id": client_id, "grant_type": "refresh_token", "refresh_token": refresh, "scope": SCOPE_DELEGIERT})
    t = _token_aus(antwort)
    with _lock:
        _cache[client_id] = t
    return t


def vergessen() -> None:
    """Gespeicherte Anmeldung entfernen (Abmelden, Wechsel des Weges)."""
    geheimspeicher.loeschen(REFRESH_NAME)
    with _lock:
        _cache.clear()
