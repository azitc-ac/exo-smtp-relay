"""OAuth2 für den Rückweg auf Port 587 („587 mit OAuth“): Token holen und die SMTP-Anmeldung XOAUTH2 bauen.

Einzige Anmeldeart: **App-Anmeldung** (clientcredentials) — App-only mit Zertifikat ODER Secret der eigenen OAuth-App
(`oauth_app`), Scope `…/.default`, `user=` ist der Absender (From). Eine Anmeldung als Benutzer (Browser, Gerätecode)
gibt es nicht mehr; ein früher gespeichertes Token entfernt `benutzeranmeldung_aufgeben`.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass

import geheimspeicher

log = logging.getLogger("relay.oauth")

SCOPE_APP = "https://outlook.office365.com/.default"
REFRESH_NAME = "OAUTH_REFRESH_TOKEN"        # nur noch zum Aufräumen (siehe benutzeranmeldung_aufgeben)
_cache: dict[str, "Token"] = {}
_lock = threading.Lock()


class OAuthFehler(RuntimeError):
    """Fehler mit einem Text, den ein Admin ohne Vorwissen versteht (was ist passiert, was tun)."""


@dataclass
class Token:
    zugang: str
    ablauf: float                  # time.monotonic()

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
    "700016": "Die App-ID ist in diesem Tenant unbekannt. App-ID und Tenant prüfen.",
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
        return ("SMTP AUTH ist für dieses Postfach oder den Tenant abgeschaltet. In Exchange Online: "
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


# ── App-Anmeldung (clientcredentials) ────────────────────────────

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


# ── Sicherheitsnetz: Anmeldung als Benutzer gibt es nicht mehr ───────────────

def benutzeranmeldung_aufgeben() -> bool:
    """Ein früher gespeichertes Refresh-Token (Anmeldung als Benutzer) wird nicht mehr gebraucht und gehört nicht
    in die Geheimablage. → True, wenn eines entfernt wurde. Beim Start aufgerufen; ein Fehler stoppt nichts."""
    try:
        if not geheimspeicher.lesen(REFRESH_NAME):
            return False
        geheimspeicher.loeschen(REFRESH_NAME)
    except geheimspeicher.GeheimFehler:
        return False
    log.warning("Die Anmeldung als Benutzer (Browser/Gerätecode) gibt es nicht mehr; das gespeicherte Token wurde entfernt. "
                "Richte unter Einstellungen → EXO-Anbindung → Zustellung an Exchange die App-Anmeldung ein.")
    return True
