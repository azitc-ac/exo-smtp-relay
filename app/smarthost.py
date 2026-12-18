"""Der Rückweg: die angenommene Nachricht an Exchange Online übergeben.

ZWEI WEGE
---------
`smarthost` (Vorgabe) — SMTP mit STARTTLS an `<tenant>.mail.protection.outlook.com`
    auf Port 25. Der Inbound-Connector auf EXO-Seite erkennt den Dienst am
    Zertifikatsnamen (`TlsSenderCertificateName`) und nimmt Post für beliebige
    Absender der eigenen Domänen an — genau das braucht ein Relay, dessen
    Drucker als `scanner@example.com` senden. Braucht ausgehenden Port 25.

`submit` — SMTP AUTH auf Port 587 (`smtp.office365.com`) mit einem Dienstkonto.
    Für Standorte ohne ausgehenden Port 25. Anmeldung mit SUBMIT_USER + SUBMIT_PASSWORD:
    ohne „Senden als“ für die Absenderadresse lehnt Exchange die Mail ab (SendAsDenied, 5.2.252) —
    es schreibt NICHT um (Microsoft Q&A, geprüft 02.12.2026). SMTP AUTH muss am Konto aktiviert sein.

    Die frühere Anmeldung per OAuth2 mit einer App-Registrierung gibt es nicht mehr. Gespeicherte
    Werte bleiben unberührt in den Einstellungen (`oauth_altwerte`), werden aber nicht benutzt.

Beide Wege werfen bei einem Fehler. Der Handler übersetzt das in `451`, damit
das Gerät es erneut versucht — die Nachricht ist dann NICHT angenommen.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from datetime import datetime, timezone
from pathlib import Path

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


def oauth_altwerte() -> bool:
    """Steht von der früheren OAuth2-Anmeldung noch etwas in den Einstellungen? Jede gespeicherte
    Datei trägt beide Schlüssel, meist leer — „vorhanden“ heißt hier: nicht leer."""
    return any(str(settings_store.get(k) or "").strip()
               for k in ("SUBMIT_CLIENT_ID", "SUBMIT_CLIENT_" + "SECRET"))


def oauth_fall() -> str:
    """Welcher Hinweis zu den Altwerten passt zum Zustand: "" (keine Altwerte), "smarthost" (Rückweg über Port 25),
    "mit_konto" (Port 587, Konto und Kennwort eingetragen) oder "ohne_konto" (Port 587, keine Anmeldung)."""
    if not oauth_altwerte():
        return ""
    if (settings_store.get("EXO_SUBMIT_MODE") or "smarthost") != "submit":
        return "smarthost"
    return "mit_konto" if all(_konto()) else "ohne_konto"


def _konto() -> tuple[str, str]:
    return (settings_store.get("SUBMIT_USER") or "").strip(), settings_store.get("SUBMIT_PASSWORD") or ""


BASIC_ABSCHALTUNG = ("Microsoft schaltet SMTP AUTH mit Basic Authentication ab Ende Dezember 2026 in bestehenden "
                     "Tenants standardmäßig ab. Danach lehnt Exchange Online die Anmeldung auf Port 587 ab und das "
                     "Relay kann nicht mehr zustellen. Stelle den Rückweg rechtzeitig auf den Smarthost (Port 25) um.")


def basic_aktiv() -> bool:
    """Läuft der Rückweg heute auf Port 587 mit Basic Authentication (Konto und Kennwort eingetragen)?"""
    return (settings_store.get("EXO_SUBMIT_MODE") or "smarthost") == "submit" and all(_konto())


def anmeldung_abgelehnt_text(exc: smtplib.SMTPAuthenticationError) -> str:
    """Verständlicher Text zu einer abgelehnten Anmeldung (535) statt des Rohtexts von smtplib."""
    antwort = exc.smtp_error.decode(errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
    return ("Exchange Online hat die Anmeldung abgelehnt (%s). Mögliche Gründe: Microsoft hat SMTP AUTH mit Basic "
            "Authentication abgeschaltet, SMTP AUTH ist am Konto nicht freigeschaltet, oder Konto und Kennwort stimmen "
            "nicht. Lösung: Rückweg auf den Smarthost (Port 25) umstellen, Einstellungen → EXO-Anbindung → Rückweg. "
            "Antwort des Servers: %s" % (exc.smtp_code, antwort.strip()[:200]))


def oauth_flow() -> str:
    return (settings_store.get("OAUTH_FLOW") or "clientcredentials").strip()


def oauth_bereit(flow: str = "") -> bool:
    """Ist „587 mit OAuth“ eingerichtet (ohne Netzaufruf)? clientcredentials: Zertifikat und App-ID da;
    sonst: gespeicherte Anmeldung (Refresh-Token) und App-ID da."""
    import geheimspeicher
    import oauth_rueckweg
    try:
        if (flow or oauth_flow()) == "clientcredentials":
            import auth_cert
            return bool((settings_store.get("CLIENT_ID") or "").strip() and auth_cert.PFX_PATH.exists())
        return bool((settings_store.get("OAUTH_CLIENT_ID") or "").strip()
                    and geheimspeicher.lesen(oauth_rueckweg.REFRESH_NAME))
    except geheimspeicher.GeheimFehler:
        return False


def _oauth_anmeldedaten(absender: str) -> tuple[str, str]:
    """→ (user für XOAUTH2, Access-Token). Wirft OAuthFehler mit verständlichem Text."""
    import oauth_rueckweg
    flow = oauth_flow()
    tenant = (settings_store.get("TENANT_ID") or settings_store.get("OAUTH_TENANT") or "organizations").strip()
    if flow == "clientcredentials":
        import auth_cert
        from cryptography.hazmat.primitives import hashes, serialization
        client_id = (settings_store.get("CLIENT_ID") or "").strip()
        if not client_id or not auth_cert.PFX_PATH.exists():
            raise oauth_rueckweg.OAuthFehler("Die App-Anmeldung ist nicht eingerichtet (App-ID oder Zertifikat fehlt). "
                                             "Einstellungen → EXO-Anbindung → App-Anmeldung.")
        if not absender:
            raise oauth_rueckweg.OAuthFehler("Für die App-Anmeldung braucht Exchange eine Absenderadresse "
                                             "(das Postfach, in dessen Namen gesendet wird).")
        key, cert = auth_cert._laden()
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        t = oauth_rueckweg.token_app(client_id, tenant, pem, cert.fingerprint(hashes.SHA1()).hex())
        return absender, t.zugang
    client_id = (settings_store.get("OAUTH_CLIENT_ID") or "").strip()
    if not client_id:
        raise oauth_rueckweg.OAuthFehler("Die App-ID der Anmeldung ist nicht eingetragen.")
    t = oauth_rueckweg.token_delegiert(client_id, (settings_store.get("OAUTH_TENANT") or "organizations").strip())
    return ((settings_store.get("OAUTH_USER") or "").strip() or t.benutzer or absender), t.zugang


def _oauth_anmelden(smtp, absender: str) -> str:
    """XOAUTH2 am geöffneten SMTP-Kanal. → der Benutzer der Anmeldung. Wirft RuntimeError mit Klartext."""
    import oauth_rueckweg
    user, zugang = _oauth_anmeldedaten(absender)
    zeichenfolge = oauth_rueckweg.xoauth2(user, zugang)
    try:
        # Antwortet der Server mit einer Fehler-Aufforderung (334), quittiert smtplib mit einer leeren Zeile;
        # dann kommt die eigentliche Ablehnung (535).
        smtp.auth("XOAUTH2", lambda challenge=None: zeichenfolge if challenge is None else "")
    except smtplib.SMTPAuthenticationError as exc:
        antwort = exc.smtp_error.decode(errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        raise RuntimeError(oauth_rueckweg.smtp_text(exc.smtp_code, antwort)) from exc
    return user


def konto_fehlt_text() -> str:
    """Warum Port 587 ohne Konto nicht geht — mit Umstiegshinweis, wenn Altwerte der OAuth2-Anmeldung
    da sind."""
    if oauth_altwerte():
        return ("SUBMIT_USER/SUBMIT_PASSWORD sind nicht konfiguriert; die Anmeldung über eine "
                "App-Registrierung (OAuth2) wird nicht mehr unterstützt")
    return "SUBMIT_USER/SUBMIT_PASSWORD sind nicht konfiguriert"


def warnung_beim_start() -> None:
    """Einmal beim Start: Der Rückweg steht auf Port 587, hat aber nur Altwerte der OAuth2-Anmeldung."""
    if (settings_store.get("EXO_SUBMIT_MODE") or "smarthost") == "submit" and oauth_altwerte():
        user, pw = _konto()
        if not (user and pw):
            log.warning("Rückweg: Die Anmeldung per OAuth2 (App-Registrierung) wird nicht mehr unterstützt — "
                        "SMTP-Konto mit Kennwort eintragen oder auf den Smarthost (Port 25) umstellen")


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


# Wartezeiten nach RFC 5321 Abschnitt 4.5.3.2: Befehle (MAIL, RCPT) je 5 Minuten, DATA-Block 3 Minuten, die
# Antwort auf das Ende der Daten („.“) 10 Minuten. Die Verbindung selbst baut `verbinden` mit 30 Sekunden auf.
# Warum so lang: Hat Exchange die Nachricht schon angenommen und die Antwort kommt nur spät, ist ein Abbruch nach
# 30 Sekunden eine 4xx an das Gerät, das dann wiederholt, und die Post käme doppelt an.
BEFEHL_WARTE_S = 300
DATA_ENDE_WARTE_S = 600


class ZeitueberschreitungNachDaten(Exception):
    """Exchange antwortete nicht auf das Ende der Daten. Die Nachricht kann angenommen sein."""
    def __init__(self, text: str):
        super().__init__(text)
        self.zeit = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _warte(smtp: smtplib.SMTP, sekunden: int) -> None:
    sock = getattr(smtp, "sock", None)
    if sock is not None:
        sock.settimeout(sekunden)


def _uebergeben(smtp: smtplib.SMTP, mail_from: str, rcpt_tos: list[str], content: bytes) -> tuple[str, dict]:
    """`sendmail`, aber mit der Antwort auf DATA und den abgelehnten Empfängern (smtp_senden). Exchange nennt darin die interne
    Kennung („250 2.6.0 <…> [InternalId=…] Queued mail for delivery“) — damit
    findet man die Nachricht im Message Trace. smtplib verwirft sie sonst."""
    antwort: dict = {}
    data = smtp.data

    def _data_merkend(msg):
        _warte(smtp, DATA_ENDE_WARTE_S)
        antworten = []
        getreply = getattr(smtp, "getreply", None)
        if getreply is not None:
            def _zaehlend():
                antworten.append(1)
                return getreply()
            smtp.getreply = _zaehlend
        try:
            code, text = data(msg)
        except Exception as exc:                          # noqa: BLE001
            # Zweite Antwort in DATA = die auf das Datenende: Die Nachricht ist ganz gesendet, ob Exchange sie
            # angenommen hat, weiß das Relay nicht.
            ursache = exc.__context__ if isinstance(exc, smtplib.SMTPServerDisconnected) else exc
            if len(antworten) >= 2 and isinstance(ursache, TimeoutError):
                raise ZeitueberschreitungNachDaten(
                    f"Zeitüberschreitung nach dem Ende der Daten: {exc}") from exc
            raise
        finally:
            if getreply is not None:
                smtp.getreply = getreply
        antwort["text"] = f"{code} {text.decode(errors='replace') if isinstance(text, bytes) else text}"
        return code, text
    smtp.data = _data_merkend
    _warte(smtp, BEFEHL_WARTE_S)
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

    oauth = (settings_store.get("EXO_SUBMIT_MODE") or "") == "oauth"
    user, pw = _konto()
    if not oauth and not (user and pw):
        raise RuntimeError(konto_fehlt_text())

    with verbinden(host, port, 30) as smtp:
        smtp.ehlo()
        smtp.starttls(context=tls_vertrauen.client_kontext())
        smtp.ehlo()
        if oauth:
            try:
                user = _oauth_anmelden(smtp, mail_from)
            except Exception as exc:                              # OAuthFehler: Text ist schon verständlich
                raise RuntimeError(str(exc)) from exc
        else:
            try:
                smtp.login(user, pw)
            except smtplib.SMTPAuthenticationError as exc:
                raise RuntimeError(anmeldung_abgelehnt_text(exc)) from exc
        antwort, abgelehnt = _uebergeben(smtp, mail_from, rcpt_tos, content)
    return f"{host}:{port} als {user}", antwort, abgelehnt


def send(mail_from: str, rcpt_tos: list[str], content: bytes) -> dict:
    """Nachricht unverändert weiterreichen. Wirft bei jedem Fehler.
    → {"ziel": Host:Port, "antwort": Antwort von Exchange auf DATA,
       "abgelehnt": {adresse: (code, text)} der Empfänger, die Exchange nicht angenommen hat}."""
    modus = (settings_store.get("EXO_SUBMIT_MODE") or "smarthost").strip()
    try:
        if modus in ("submit", "oauth"):
            ziel, antwort, abgelehnt = _send_submit(mail_from, rcpt_tos, content)
        else:
            ziel, antwort, abgelehnt = _send_smarthost(mail_from, rcpt_tos, content)
        log.info("Zustellung OK: from=%s to=%s via %s — %s", mail_from, rcpt_tos, ziel, antwort)
        return {"ziel": ziel, "antwort": antwort, "abgelehnt": abgelehnt}
    except Exception as exc:
        log.error("Zustellung fehlgeschlagen: from=%s to=%s: %s", mail_from, rcpt_tos, exc)
        raise


def verbindungstest(absender: str = "") -> dict:
    """Nur EHLO + STARTTLS (+ Anmeldung auf Port 587), keine Nachricht. `absender`: bei „587 mit OAuth“ und App-Anmeldung
    das Postfach, für das die Anmeldung geprüft wird."""
    modus = (settings_store.get("EXO_SUBMIT_MODE") or "smarthost").strip()
    try:
        if modus == "oauth":
            host = (settings_store.get("SUBMIT_HOST") or "smtp.office365.com").strip()
            port = int(settings_store.get("SUBMIT_PORT") or 587)
            with verbinden(host, port, 20) as smtp:
                smtp.ehlo()
                smtp.starttls(context=tls_vertrauen.client_kontext())
                smtp.ehlo()
                try:
                    user = _oauth_anmelden(smtp, absender or (settings_store.get("OAUTH_USER") or "").strip())
                except RuntimeError as exc:
                    return {"ok": False, "text": str(exc)}
            return {"ok": True, "text": f"{host}:{port} — STARTTLS und OAuth erfolgreich (als {user})"}
        if modus == "submit":
            host = (settings_store.get("SUBMIT_HOST") or "smtp.office365.com").strip()
            port = int(settings_store.get("SUBMIT_PORT") or 587)

            user, pw = _konto()
            if not (user and pw) and oauth_altwerte():
                return {"ok": False, "text": konto_fehlt_text()}
            with verbinden(host, port, 20) as smtp:
                smtp.ehlo()
                smtp.starttls(context=tls_vertrauen.client_kontext())
                smtp.ehlo()
                if user and pw:
                    try:
                        smtp.login(user, pw)
                    except smtplib.SMTPAuthenticationError as exc:
                        return {"ok": False, "text": anmeldung_abgelehnt_text(exc)}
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
