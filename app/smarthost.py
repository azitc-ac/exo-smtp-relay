"""Der Rückweg: die angenommene Nachricht an Exchange Online übergeben.

ZWEI WEGE
---------
`smarthost` (Vorgabe) — SMTP mit STARTTLS an `<tenant>.mail.protection.outlook.com`
    auf Port 25. Der Inbound-Connector auf EXO-Seite erkennt den Dienst am
    Zertifikatsnamen (`TlsSenderCertificateName`) und nimmt Post für beliebige
    Absender der eigenen Domänen an — genau das braucht ein Relay, dessen
    Drucker als `scanner@example.com` senden. Braucht ausgehenden Port 25.

`oauth` — SMTP AUTH auf Port 587 (`smtp.office365.com`) mit einem OAuth-Token (XOAUTH2), in drei
    Anmeldearten (siehe `oauth_rueckweg`). Für Standorte ohne ausgehenden Port 25. Ohne „Senden als“ bzw. Vollzugriff
    für die Absenderadresse lehnt Exchange die Mail ab (`oauth_absender` prüft das je Adresse).

Port 587 mit Basic Authentication (Konto und Kennwort) gibt es nicht mehr. Stand eines Rückwegs, der darauf stand:
`umstellung` — das Relay nimmt keine Post an (451 an die Geräte), bis der Rückweg umgestellt ist; Konto, Kennwort und
Client-Werte liegen gesichert in der Geheimablage (`altstand_sichern`), nicht mehr in den Einstellungen.

Beide Wege werfen bei einem Fehler. Der Handler übersetzt das in `451`, damit
das Gerät es erneut versucht — die Nachricht ist dann NICHT angenommen.
"""
from __future__ import annotations

import json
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


def verbinden(host: str, port: int, timeout: int, tls: ssl.SSLContext | None = None) -> smtplib.SMTP:
    """EINZIGER Weg zu einer SMTP-Verbindung (Exchange, Testmail an den eigenen Listener, Störungsmeldung):
    meldet sich immer mit `eigener_name()`. `tls`: Verschlüsselung ab dem ersten Byte (Port 465)."""
    name = eigener_name() or rechnername()
    if tls is not None:
        return smtplib.SMTP_SSL(host, port, timeout=timeout, local_hostname=name, context=tls)
    return smtplib.SMTP(host, port, timeout=timeout, local_hostname=name)


ALTWERTE_NAME = "BASIC_ALTWERTE"
# Einstellungen der entfallenen Wege (Port 587 mit Basic Authentication, frühere OAuth2-Anmeldung mit Client-Geheimnis).
_ALTE_SCHLUESSEL = ("SUBMIT_USER", "SUBMIT_PASSWORD", "SUBMIT_CLIENT_ID", "SUBMIT_CLIENT_" + "SECRET")

UMSTELLUNG_TEXT = ("Die Zustellung an Exchange ist noch nicht umgestellt: „Port 587 mit Basic Authentication“ gibt es nicht mehr, weil "
                   "Microsoft SMTP AUTH mit Basic Authentication abschaltet. Wähle unter Einstellungen → EXO-Anbindung → "
                   "Zustellung an Exchange „Smarthost, Port 25“ oder „Port 587 mit OAuth“. Bis dahin nimmt das Relay keine Post an "
                   "(die Geräte wiederholen sie).")


def modus() -> str:
    """„smarthost“, „oauth“ oder „umstellung“ (Rückweg stand auf Basic Authentication und ist noch nicht umgestellt)."""
    m = (settings_store.get("EXO_SUBMIT_MODE") or "smarthost").strip()
    return m if m in ("smarthost", "oauth") else "umstellung"


def altstand_sichern() -> str:
    """Einmal beim Start (und nach einer Wiederherstellung): Konto, Kennwort und Client-Werte der entfallenen Wege in
    die Geheimablage legen, zurücklesen, erst dann aus den Einstellungen leeren. Stand „Port 587 mit Basic Authentication“
    wird zu „umstellung“. Gelingt das Sichern nicht, bleibt alles unverändert.
    → "" (nichts zu tun), "gesichert" oder "fehler"."""
    import geheimspeicher
    alt = {k: str(settings_store.get(k) or "") for k in _ALTE_SCHLUESSEL if str(settings_store.get(k) or "").strip()}
    war_basic = (settings_store.get("EXO_SUBMIT_MODE") or "smarthost").strip() == "submit"
    if not alt and not war_basic:
        settings_store.sicherung_bereinigen()                      # eine ältere Sicherung kann noch Altwerte tragen
        return ""
    try:
        if alt:
            bestand = json.loads(geheimspeicher.lesen(ALTWERTE_NAME) or "{}")
            bestand.update(alt)
            geheimspeicher.schreiben(ALTWERTE_NAME, json.dumps(bestand))
            if json.loads(geheimspeicher.lesen(ALTWERTE_NAME) or "{}") != bestand:
                raise geheimspeicher.GeheimFehler("Zurücklesen ergab etwas anderes")
    except Exception as exc:                                       # noqa: BLE001 — nie leeren ohne sichere Kopie
        log.error("Altwerte des Rückwegs konnten nicht gesichert werden (%s); nichts wurde gelöscht", exc)
        return "fehler"
    patch = {k: "" for k in alt}
    if war_basic:
        patch["EXO_SUBMIT_MODE"] = "umstellung"
    settings_store.update(patch)
    settings_store.sicherung_bereinigen()
    log.warning("Rückweg: Port 587 mit Basic Authentication gibt es nicht mehr — Werte gesichert, Rückweg steht auf "
                "„umstellung“ (451 an die Geräte, bis unter Einstellungen → EXO-Anbindung → Zustellung an Exchange umgestellt ist)")
    return "gesichert"


def altwerte_gesichert() -> bool:
    import geheimspeicher
    try:
        return bool(json.loads(geheimspeicher.lesen(ALTWERTE_NAME) or "{}"))
    except Exception:                                              # noqa: BLE001
        return False


def oauth_bereit() -> bool:
    """Ist „587 mit OAuth“ eingerichtet (ohne Netzaufruf)? App-ID, Mandant und Zertifikat bzw. Secret der eigenen App."""
    import geheimspeicher
    import oauth_app
    try:
        return oauth_app.app_bereit()
    except geheimspeicher.GeheimFehler:
        return False


def fehlt() -> bool:
    """Ist der Rückweg gar nicht eingerichtet (ohne Netzaufruf)? Dann scheitert jede Übergabe in `send`, und das Gerät
    bekommt 451: Umstellung offen, kein Smarthost eingetragen oder die App für „587 mit OAuth“ fehlt."""
    weg = modus()
    if weg == "oauth":
        return not oauth_bereit()
    return weg != "smarthost" or not (settings_store.get("EXO_SMARTHOST") or "").strip()


def _oauth_anmeldedaten(absender: str) -> tuple[str, str]:
    """→ (user für XOAUTH2, Access-Token). Wirft OAuthFehler mit verständlichem Text."""
    import geheimspeicher
    import oauth_app
    import oauth_rueckweg
    client_id = (settings_store.get("OAUTH_CLIENT_ID") or "").strip()
    tenant = (settings_store.get("OAUTH_TENANT") or "").strip()
    if not client_id or not tenant:
        raise oauth_rueckweg.OAuthFehler("Die App-Anmeldung braucht App-ID und Tenant. "
                                         "Einstellungen → EXO-Anbindung → Zustellung an Exchange.")
    if not absender:
        raise oauth_rueckweg.OAuthFehler("Für die App-Anmeldung braucht Exchange eine Absenderadresse "
                                         "(das Postfach, in dessen Namen gesendet wird).")
    try:
        credential = oauth_app.credential()
    except (ValueError, geheimspeicher.GeheimFehler) as exc:
        raise oauth_rueckweg.OAuthFehler(str(exc)) from exc
    t = oauth_rueckweg.token_app(client_id, tenant, credential)
    return absender, t.zugang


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
        raise RuntimeError("Es ist noch keine Smarthost-Adresse eingetragen. Das geht unter Einstellungen → EXO-Anbindung → Zustellung an Exchange")
    with verbinden(host, port, 30) as smtp:
        smtp.ehlo()
        smtp.starttls(context=_client_tls_context())
        smtp.ehlo()
        antwort, abgelehnt = _uebergeben(smtp, mail_from, rcpt_tos, content)
    return f"{host}:{port}", antwort, abgelehnt


def _send_submit(mail_from: str, rcpt_tos: list[str], content: bytes) -> tuple:
    host = (settings_store.get("SUBMIT_HOST") or "smtp.office365.com").strip()
    port = int(settings_store.get("SUBMIT_PORT") or 587)

    with verbinden(host, port, 30) as smtp:
        smtp.ehlo()
        smtp.starttls(context=tls_vertrauen.client_kontext())
        smtp.ehlo()
        try:
            user = _oauth_anmelden(smtp, mail_from)
        except Exception as exc:                                  # OAuthFehler: Text ist schon verständlich
            raise RuntimeError(str(exc)) from exc
        antwort, abgelehnt = _uebergeben(smtp, mail_from, rcpt_tos, content)
    return f"{host}:{port} als {user}", antwort, abgelehnt


def send(mail_from: str, rcpt_tos: list[str], content: bytes) -> dict:
    """Nachricht unverändert weiterreichen. Wirft bei jedem Fehler.
    → {"ziel": Host:Port, "antwort": Antwort von Exchange auf DATA,
       "abgelehnt": {adresse: (code, text)} der Empfänger, die Exchange nicht angenommen hat}."""
    weg = modus()
    try:
        if weg == "umstellung":
            raise RuntimeError(UMSTELLUNG_TEXT)
        if weg == "oauth":
            ziel, antwort, abgelehnt = _send_submit(mail_from, rcpt_tos, content)
        else:
            ziel, antwort, abgelehnt = _send_smarthost(mail_from, rcpt_tos, content)
        weg_ist = {a.lower() for a in abgelehnt or {}}
        an = [r for r in rcpt_tos if r.lower() not in weg_ist]
        if an:
            log.info("Zustellung OK: from=%s to=%s via %s — %s", mail_from, an, ziel, antwort)
        if weg_ist:
            log.warning("Nicht zugestellt: from=%s, %s hat abgelehnt: %s", mail_from, ziel,
                        "; ".join(f"{a} → {c} {t}" for a, (c, t) in abgelehnt.items())[:500])
        return {"ziel": ziel, "antwort": antwort, "abgelehnt": abgelehnt}
    except Exception as exc:
        log.error("Zustellung fehlgeschlagen: from=%s to=%s: %s", mail_from, rcpt_tos, exc)
        raise


def verbindungstest(absender: str = "") -> dict:
    """Nur EHLO + STARTTLS (+ Anmeldung auf Port 587), keine Nachricht. `absender`: bei „587 mit OAuth“ und App-Anmeldung
    das Postfach, für das die Anmeldung geprüft wird."""
    weg = modus()
    try:
        if weg == "umstellung":
            return {"ok": False, "text": UMSTELLUNG_TEXT}
        if weg == "oauth":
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
        import netzfehler
        return {"ok": False, "text": netzfehler.text(exc, f"Der Server {settings_store.get('EXO_SMARTHOST') or ''}".strip())}
