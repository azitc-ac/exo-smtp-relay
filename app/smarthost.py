"""Der Rückweg: die angenommene Nachricht an Exchange Online übergeben.

ZWEI WEGE
---------
`smarthost` (Vorgabe) — SMTP mit STARTTLS an `<tenant>.mail.protection.outlook.com`
    auf Port 25. Der Inbound-Connector auf EXO-Seite erkennt den Dienst am
    Zertifikatsnamen (`TlsSenderCertificateName`) und nimmt Post für beliebige
    Absender der eigenen Domänen an — genau das braucht ein Relay, dessen
    Drucker als `scanner@example.com` senden. Braucht ausgehenden Port 25.

`submit` — SMTP AUTH auf Port 587 (`smtp.office365.com`) mit einem Dienstkonto.
    Für Standorte ohne ausgehenden Port 25. Zwei Authentifizierungswege:

    1. OAuth2 mit SMTP.SendAsApp (empfohlen) — erfordert:
       - SUBMIT_CLIENT_ID + SUBMIT_CLIENT_SECRET (dedizierte App-Registrierung)
       - Ermöglicht "Send As" für mehrere Absenderadressen

    2. Basic Auth (Fallback) — SUBMIT_USER + SUBMIT_PASSWORD:
       - Einfach einzurichten; ohne „Senden als“ für die Absenderadresse lehnt Exchange
         die Mail ab (SendAsDenied, 5.2.252) — es schreibt NICHT um (Microsoft Q&A, geprüft 02.12.2026)
       - SMTP AUTH muss am Konto aktiviert sein

Beide Wege werfen bei einem Fehler. Der Handler übersetzt das in `451`, damit
das Gerät es erneut versucht — die Nachricht ist dann NICHT angenommen.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from pathlib import Path

import msal

import config
import settings_store
import smtp_senden
import tls_vertrauen

log = logging.getLogger(__name__)


def eigener_name() -> str | None:
    """Name, mit dem sich das Relay bei Exchange meldet (EHLO): der Hostname aus Schritt 2,
    derselbe wie im Zertifikat und in der eigenen Received-Zeile (handler.py). Leer → None,
    dann nimmt smtplib den Rechnernamen (ohne diese Vorgabe stünde der interne Windows-Name,
    z. B. „server.firma.local“, in jedem Mailkopf)."""
    return (settings_store.get("PUBLIC_HOSTNAME") or "").strip() or None


def rechnername() -> str:
    """Rückfall ohne Hostnamen aus Schritt 2: der Rechnername, wenn er einen Punkt trägt, sonst
    „[127.0.0.1]“ (smtplibs Form). Fragt nie das DNS: smtplib ruft sonst socket.getfqdn(), und das
    wartet bei langsamer Namensauflösung bis zu einer halben Minute."""
    import socket
    name = socket.gethostname()
    return name if "." in name else "[127.0.0.1]"


def verbinden(host: str, port: int, timeout: int) -> smtplib.SMTP:
    """EINZIGER Weg zu einer SMTP-Verbindung (Exchange und Testmail an den eigenen Listener):
    meldet sich immer mit `eigener_name()`."""
    return smtplib.SMTP(host, port, timeout=timeout, local_hostname=eigener_name() or rechnername())

_SMTP_SCOPE = ["https://outlook.office365.com/.default"]


def _acquire_oauth_token() -> str | None:
    """OAuth2 Token für SMTP XOAUTH2 mit SMTP.SendAsApp.

    Nutzt dedizierte Credentials (SUBMIT_CLIENT_ID/SECRET).
    Beide sind erforderlich — das Relay hat keine weitere App, auf die es zurückfallen könnte.
    """
    client_id = (settings_store.get("SUBMIT_CLIENT_ID") or "").strip()
    client_secret = (settings_store.get("SUBMIT_CLIENT_SECRET") or "").strip()
    tenant = settings_store.get("TENANT_ID") or ""

    if not (client_id and client_secret and tenant):
        return None

    try:
        authority = f"https://login.microsoftonline.com/{tenant}"
        app = msal.ConfidentialClientApplication(
            client_id, authority=authority, client_credential=client_secret)
        result = app.acquire_token_for_client(scopes=_SMTP_SCOPE)
        if result and "access_token" in result:
            log.debug("OAuth2 Token erfolgreich erworben")
            return result["access_token"]
        log.debug("OAuth2 Token-Erwerb fehlgeschlagen: %s",
                  result.get("error_description") if result else "no result")
    except Exception as exc:  # noqa: BLE001
        log.debug("OAuth2 Token-Erwerb Exception: %s", exc)

    return None


def _client_tls_context() -> ssl.SSLContext:
    """STARTTLS-Kontext mit dem eigenen Zertifikat als Client-Zertifikat —
    darüber erkennt der Inbound-Connector den Dienst."""
    ctx = tls_vertrauen.client_kontext()
    cert, key = Path(config.SMTP_TLS_CERT), Path(config.SMTP_TLS_KEY)
    if cert.exists() and key.exists():
        try:
            ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
        except Exception as exc:                              # noqa: BLE001
            log.debug("Client-Zertifikat für STARTTLS nicht ladbar: %s", exc)
    return ctx


def _uebergeben(smtp: smtplib.SMTP, mail_from: str, rcpt_tos: list[str], content: bytes) -> tuple[str, dict]:
    """`sendmail`, aber mit der Antwort auf DATA und den abgelehnten Empfängern (smtp_senden). Exchange nennt darin die interne
    Kennung („250 2.6.0 <…> [InternalId=…] Queued mail for delivery“) — damit
    findet man die Nachricht im Message Trace. smtplib verwirft sie sonst."""
    antwort: dict = {}
    data = smtp.data

    def _data_merkend(msg):
        code, text = data(msg)
        antwort["text"] = f"{code} {text.decode(errors='replace') if isinstance(text, bytes) else text}"
        return code, text
    smtp.data = _data_merkend
    try:
        abgelehnt = smtp_senden.senden(smtp, mail_from, rcpt_tos, content)
    finally:
        smtp.data = data
    return antwort.get("text", ""), abgelehnt


def _send_smarthost(mail_from: str, rcpt_tos: list[str], content: bytes) -> tuple:
    host = (settings_store.get("EXO_SMARTHOST") or "").strip()
    port = int(settings_store.get("EXO_PORT") or 25)
    if not host:
        raise RuntimeError("EXO_SMARTHOST ist nicht konfiguriert")
    with verbinden(host, port, 30) as smtp:
        smtp.ehlo()
        smtp.starttls(context=_client_tls_context())
        smtp.ehlo()
        antwort, abgelehnt = _uebergeben(smtp, mail_from, rcpt_tos, content)
    return f"{host}:{port}", antwort, abgelehnt


def _send_submit(mail_from: str, rcpt_tos: list[str], content: bytes) -> tuple:
    host = (settings_store.get("SUBMIT_HOST") or "smtp.office365.com").strip()
    port = int(settings_store.get("SUBMIT_PORT") or 587)

    # Versuche zuerst OAuth2 (SMTP.SendAsApp)
    token = _acquire_oauth_token()
    if token:
        try:
            with verbinden(host, port, 30) as smtp:
                smtp.ehlo()
                smtp.starttls(context=tls_vertrauen.client_kontext())
                smtp.ehlo()
                auth_string = f"user=\r\nauth=Bearer {token}\r\n\r\n"
                smtp.auth("XOAUTH2", lambda _: auth_string.encode("utf-8"))
                antwort, abgelehnt = _uebergeben(smtp, mail_from, rcpt_tos, content)
            return f"{host}:{port} via XOAUTH2", antwort, abgelehnt
        except smtplib.SMTPAuthenticationError:
            log.warning("SMTP XOAUTH2 auth fehlgeschlagen, versuche Basic Auth")
        except Exception as exc:  # noqa: BLE001
            log.warning("SMTP XOAUTH2 fehlgeschlagen: %s, versuche Basic Auth", exc)

    # Fallback auf Basic Auth
    user = (settings_store.get("SUBMIT_USER") or "").strip()
    pw = settings_store.get("SUBMIT_PASSWORD") or ""
    if not (user and pw):
        raise RuntimeError("SUBMIT_USER/SUBMIT_PASSWORD sind nicht konfiguriert und OAuth2 nicht verfügbar")

    with verbinden(host, port, 30) as smtp:
        smtp.ehlo()
        smtp.starttls(context=tls_vertrauen.client_kontext())
        smtp.ehlo()
        smtp.login(user, pw)
        antwort, abgelehnt = _uebergeben(smtp, mail_from, rcpt_tos, content)
    return f"{host}:{port} als {user}", antwort, abgelehnt


def send(mail_from: str, rcpt_tos: list[str], content: bytes) -> dict:
    """Nachricht unverändert weiterreichen. Wirft bei jedem Fehler.
    → {"ziel": Host:Port, "antwort": Antwort von Exchange auf DATA,
       "abgelehnt": {adresse: (code, text)} der Empfänger, die Exchange nicht angenommen hat}."""
    modus = (settings_store.get("EXO_SUBMIT_MODE") or "smarthost").strip()
    try:
        if modus == "submit":
            ziel, antwort, abgelehnt = _send_submit(mail_from, rcpt_tos, content)
        else:
            ziel, antwort, abgelehnt = _send_smarthost(mail_from, rcpt_tos, content)
        log.info("Zustellung OK: from=%s to=%s via %s — %s", mail_from, rcpt_tos, ziel, antwort)
        return {"ziel": ziel, "antwort": antwort, "abgelehnt": abgelehnt}
    except Exception as exc:
        log.error("Zustellung fehlgeschlagen: from=%s to=%s: %s", mail_from, rcpt_tos, exc)
        raise


def verbindungstest() -> dict:
    """Nur EHLO + STARTTLS (+ Anmeldung im Modus submit), keine Nachricht."""
    modus = (settings_store.get("EXO_SUBMIT_MODE") or "smarthost").strip()
    try:
        if modus == "submit":
            host = (settings_store.get("SUBMIT_HOST") or "smtp.office365.com").strip()
            port = int(settings_store.get("SUBMIT_PORT") or 587)

            # Versuche OAuth2
            token = _acquire_oauth_token()
            if token:
                try:
                    with verbinden(host, port, 20) as smtp:
                        smtp.ehlo()
                        smtp.starttls(context=tls_vertrauen.client_kontext())
                        smtp.ehlo()
                        auth_string = f"user=\r\nauth=Bearer {token}\r\n\r\n"
                        smtp.auth("XOAUTH2", lambda _: auth_string.encode("utf-8"))
                    return {"ok": True, "text": f"{host}:{port} — STARTTLS und XOAUTH2 erfolgreich"}
                except smtplib.SMTPAuthenticationError:
                    log.debug("XOAUTH2 auth fehlgeschlagen, versuche Basic Auth")
                except Exception as exc:  # noqa: BLE001
                    log.debug("XOAUTH2 fehlgeschlagen: %s", exc)

            # Fallback Basic Auth
            user = (settings_store.get("SUBMIT_USER") or "").strip()
            pw = settings_store.get("SUBMIT_PASSWORD") or ""
            with verbinden(host, port, 20) as smtp:
                smtp.ehlo()
                smtp.starttls(context=tls_vertrauen.client_kontext())
                smtp.ehlo()
                if user and pw:
                    smtp.login(user, pw)
                    return {"ok": True, "text": f"{host}:{port} — STARTTLS und Basic Auth erfolgreich"}
            return {"ok": True, "text": f"{host}:{port} — STARTTLS erfolgreich (kein Konto hinterlegt)"}

        host = (settings_store.get("EXO_SMARTHOST") or "").strip()
        port = int(settings_store.get("EXO_PORT") or 25)
        if not host:
            return {"ok": False, "text": "Smarthost ist nicht eingetragen"}
        with verbinden(host, port, 20) as smtp:
            smtp.ehlo()
            smtp.starttls(context=_client_tls_context())
            code, antwort = smtp.ehlo()
        return {"ok": True, "text": f"{host}:{port} — STARTTLS erfolgreich ({code} {antwort.decode(errors='replace').splitlines()[0] if antwort else ''})"}
    except Exception as exc:                                  # noqa: BLE001
        return {"ok": False, "text": f"{type(exc).__name__}: {exc}"}
