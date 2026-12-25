"""Einstieg: SMTP-Listener auf Port 25, Weboberfläche, Zeitplaner.

Läuft als Container-Prozess oder Windows-Dienst (siehe
`windows/service.py`) — überall derselbe Aufruf: `python main.py`.
"""
from __future__ import annotations

import asyncio
import logging
import signal
import ssl
import sys
import socket
import threading
import time
from pathlib import Path

import uvicorn
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import SMTP as _BaseSMTP, syntax, MISSING

import config
import settings_store

# Vor dem webui-Import: dort hängt sich ein Speicher-Handler an den Root-Logger,
# und basicConfig() ist danach wirkungslos.
logging.basicConfig(
    level=getattr(logging, config._ENV_SEEDS.get("LOG_LEVEL", "INFO"), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

import log_manager                                            # noqa: E402
import scheduler                                              # noqa: E402
import smtp_rauschen                                          # noqa: E402
from smtp_grenzen import SmtpGrenzen  # noqa: E402
from handler import RelayHandler                              # noqa: E402

log = logging.getLogger(__name__)


_ASCII_ERSATZ = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
                               "ß": "ss", "—": "-", "–": "-", "„": '"', "“": '"', "”": '"', "…": "...",
                               "→": "->"})


def smtp_ascii(text: str) -> str:
    """SMTP-Antworttext als ASCII: Umlaute umschreiben, Rest durch „?“."""
    return text.translate(_ASCII_ERSATZ).encode("ascii", "replace").decode("ascii")


class _LenientSMTP(SmtpGrenzen, _BaseSMTP):
    """aiosmtpd.SMTP mit vier Anpassungen.

    1. `connection_made`: STARTTLS bleibt angeboten, wird aber für ein
       freigegebenes Relay-Gerät nicht VERLANGT — ein Etikettendrucker von 2011
       kann es nicht, und genau für solche Geräte gibt es diesen Dienst. Auch
       nicht für fremde Adressen (sie scheitern bei RCPT mit klarem
       Grund); Pflicht bleibt es nur für die eigenen Adressen des Servers
       (Testmail). Die Entscheidung fällt bei jeder Verbindung neu.
    2. `smtp_MAIL`: unbekannte MAIL-FROM-Parameter werden übergangen statt mit
       555 abgewiesen. Manche Geräte senden `AUTH=<>` oder Ähnliches mit.
    3. `push`: Antwortzeilen nur in ASCII.
    4. PROXY-Protokoll: Hinter einer Weiche zählt die echte Absenderadresse
       aus dem PROXY-Kopf, nicht die der Weiche (siehe connection_made).
    """

    _exo_tls_context = None              # zweiter Kontext mit Client-Zertifikat-Anforderung (Controller setzt ihn)

    def _tls_kontext_waehlen(self) -> None:
        """Verbindungen, die keine Geräte der Geräteliste sind, bekommen — nur bei eingeschalteter Annahme von
        Exchange Online — den Kontext, der beim STARTTLS ein Client-Zertifikat ANFORDERT (exo_quelle). Geräte
        behalten den Kontext ohne Anforderung: ein Gerät mit eigenem Zertifikat soll nie am Handshake scheitern.
        Fällt die Prüfung aus, bleibt es beim Kontext für Geräte."""
        if self._exo_tls_context is None:
            return
        try:
            import exo_quelle
            ip = (self.session.peer or ("",))[0]
            if exo_quelle.annahme_aktiv() and exo_quelle.zertifikat_anfordern(ip):
                self.tls_context = self._exo_tls_context
        except Exception as exc:         # noqa: BLE001
            log.warning("SMTP: Wahl des TLS-Kontexts für Exchange Online fehlgeschlagen: %s", exc)

    async def push(self, status):
        """Antwortzeilen nur in ASCII (RFC 5321 §4.2) — Texte im Code dürfen
        Umlaute tragen. aiosmtpd schickt sonst UTF-8 (Outlook zeigt dann
        „Kein Senderecht fÃ¼r …“) oder wirft bei abgeschaltetem SMTPUTF8; dann
        kommt statt der Ablehnung ein generisches „500 Error: (UnicodeEncodeError)“.
        Bytes (mehrzeilige Antworten als Einzelzeilen) laufen unverändert durch."""
        if isinstance(status, str):
            if status.startswith("250-AUTH ") and not self._auth_required:
                return                                        # Port 25 kennt keine Anmeldung: nicht anbieten, was immer scheitert
            self._abbruch_merken(status)
            status = smtp_ascii(status)
        await super().push(status)

    async def smtp_AUTH(self, arg) -> None:
        """Port 25 lässt Geräte an ihrer Adresse zu, nicht mit Kennwort. aiosmtpd antwortete dort jedem Gerät mit gespeicherten
        Zugangsdaten „535“, als wäre das Kennwort falsch, und nirgends stand etwas."""
        if self._auth_required:
            await super().smtp_AUTH(arg)
            return
        self._ablehnung_merken("", [], 0, "Das Gerät will sich mit Benutzer und Kennwort anmelden. An diesem Port gibt es keine "
                                          "Anmeldung: Schalte sie am Gerät aus")
        await self.push("503 5.5.1 Hier gibt es keine Anmeldung, bitte am Gerät ausschalten")

    def _abbruch_merken(self, status: str) -> None:
        """aiosmtpd lehnt nach DATA selbst ab, der Handler erfährt davon nichts: zu viele Daten ohne vorher angekündigte
        Größe, überlange Zeile."""
        if status.startswith("552 Error: Too much mail data"):
            grund = f"Mail zu groß: über {self.data_size_limit / (1024 * 1024):.0f} MB"
        elif status.startswith("500 Line too long"):
            grund = f"Eine Zeile der Mail ist länger als {self.line_length_limit} Zeichen. Das Gerät oder Programm muss sie umbrechen"
        else:
            return
        u = self.envelope
        self._ablehnung_merken(getattr(u, "mail_from", None) or "", list(getattr(u, "rcpt_tos", None) or []), 0, grund)

    def connection_made(self, transport) -> None:
        """PROXY-Protokoll (smtp_proxy.py): Kommt die Verbindung
        von einer eingetragenen Weiche/Firewall, verlangt aiosmtpd vor dem Gruß den Vorspann mit
        der Ursprungsadresse (`_proxy_timeout` je Verbindung, nicht für den ganzen Listener —
        sonst scheiterte jedes Gerät, das direkt einliefert). `handler.handle_PROXY` setzt
        `session.peer` auf die Ursprungsadresse; die Geräteliste sieht so das Gerät, nicht die
        Weiche (z. B. ein SNI-Switch vor mehreren Mailservern an einer öffentlichen Adresse).

        ⚠️ Nach STARTTLS ruft aiosmtpd diese Methode ERNEUT auf und legt eine NEUE Sitzung an —
        mit der Adresse des Proxys. Die Ursprungsadresse hängt deshalb an der Verbindung
        (`_echte_quelle`), nicht an der Sitzung."""
        starttls_wechsel = getattr(self, "_original_transport", None) is not None
        if not starttls_wechsel and self.verbindung_abgelehnt(transport):
            return
        if not starttls_wechsel:
            self._echte_quelle = None
            try:
                ip_roh = (transport.get_extra_info("peername") or ("",))[0]
                import smtp_proxy
                self._proxy_timeout = (smtp_proxy.WARTEZEIT_S
                                       if smtp_proxy.ist_proxy(ip_roh) else None)
            except Exception as exc:     # noqa: BLE001
                log.warning("SMTP: PROXY-Prüfung fehlgeschlagen: %s", exc)
                self._proxy_timeout = None
        super().connection_made(transport)
        if starttls_wechsel and getattr(self, "_echte_quelle", None):
            self.session.peer = self._echte_quelle
        self._tls_kontext_waehlen()
        if not self.require_starttls:
            return                       # ohne Zertifikat gibt es keine Pflicht
        if getattr(self, "_auth_required", False):
            return                       # Einlieferung mit Login (587): TLS entscheidet der Authenticator je Identität
        try:
            ip = (self.session.peer or ("",))[0]
        except Exception:                # noqa: BLE001
            return                       # im Zweifel bei der Pflicht bleiben
        try:
            import smtp_relay
            import testmail
            if smtp_relay.ist_relay_quelle(ip):
                self.require_starttls = False
                log.info("SMTP: %s ist ein freigegebenes Relay-Gerät — "
                         "STARTTLS wird angeboten, aber nicht verlangt", ip)
            elif ip not in testmail.eigene_quellen():
                # Auch ein NICHT freigegebenes Gerät muss kein STARTTLS — es wird bei RCPT mit
                # klarem Grund abgewiesen (handler.handle_RCPT). Sonst bekäme es zuerst „Must
                # issue a STARTTLS command first“, und der Betreiber suchte den Fehler am
                # Zertifikat. Vor DATA wird nichts angenommen; Anmeldedaten gibt es keine.
                self.require_starttls = False
        except Exception as exc:         # noqa: BLE001
            log.warning("SMTP: Relay-Prüfung für %s fehlgeschlagen: %s", ip, exc)

    def connection_lost(self, error):
        """Endet eine Verbindung einer eingetragenen Weiche ohne gültigen PROXY-Vorspann, steht
        das mit Abhilfe im Protokoll — der Absender sieht sonst nur
        „Connection closed by remote host“."""
        if self.verbindung_beendet():
            return
        try:
            if (getattr(self, "_proxy_timeout", None) is not None
                    and getattr(self, "_original_transport", None) is None
                    and not getattr(self, "_echte_quelle", None)):
                import smtp_proxy
                ip = ((self.session.peer if self.session else None) or ("?",))[0]
                log.warning("SMTP: Verbindung von %s ohne gültigen PROXY-Vorspann beendet — die "
                            "Adresse ist als vorgeschaltete Firewall eingetragen (%s), sendet aber "
                            "kein PROXY-Protokoll. Abhilfe: Eintrag leeren oder PROXY an der "
                            "Firewall einschalten.", ip, smtp_proxy.SCHLUESSEL)
        except Exception as exc:         # noqa: BLE001
            log.warning("SMTP: PROXY-Auswertung beim Verbindungsende fehlgeschlagen: %s", exc)
        super().connection_lost(error)

    async def smtp_PROXY(self, arg):
        """Ein PROXY-Vorspann kommt hier nur an, wenn die Adresse NICHT als Weiche eingetragen ist (von einer
        eingetragenen liest aiosmtpd ihn vor dem Gruß). Er wird nicht geglaubt; Zähler und Protokollzeile mit
        Abhilfe machen sichtbar, dass eine Weiche nicht mehr erkannt wird (proxy_meldung.unbekannte_quelle)."""
        try:
            import proxy_meldung
            proxy_meldung.unbekannte_quelle((self.session.peer or ("",))[0])
        except Exception as exc:         # noqa: BLE001
            log.warning("SMTP: Meldung zum PROXY-Vorspann fehlgeschlagen: %s", exc)
        await self.push("500 5.5.2 PROXY-Vorspann von dieser Adresse nicht erlaubt")

    @syntax('MAIL FROM: <address>', extended=' [SP <mail-parameters>]')
    async def smtp_MAIL(self, arg):
        if await self.steuerzeichen_abgewiesen(arg):
            return
        if await self.check_helo_needed():
            return
        if await self.check_auth_needed("MAIL"):
            return
        syntaxerr = '501 Syntax: MAIL FROM: <address>'
        if self.session.extended_smtp:
            syntaxerr += ' [SP <mail-parameters>]'
        if arg is None:
            await self.push(syntaxerr)
            return
        arg = self._strip_command_keyword('FROM:', arg)
        if arg is None:
            await self.push(syntaxerr)
            return
        address, addrparams = self._getaddr(arg)
        if address is None:
            await self.push("553 5.1.3 Error: malformed address")
            return
        if not address:
            await self.push(syntaxerr)
            return
        if not self.session.extended_smtp and addrparams:
            await self.push(syntaxerr)
            return
        if self.envelope.mail_from:
            await self.push('503 Error: nested MAIL command')
            return
        mail_options = addrparams.upper().split()
        params = self._getparams(mail_options)
        if params is None:
            await self.push(syntaxerr)
            return
        if not self._decode_data:
            body = params.pop('BODY', '7BIT')
            if body not in ['7BIT', '8BITMIME']:
                await self.push('501 Error: BODY can only be one of 7BIT, 8BITMIME')
                return
        smtputf8 = params.pop('SMTPUTF8', False)
        if not isinstance(smtputf8, bool):
            await self.push('501 Error: SMTPUTF8 takes no arguments')
            return
        if smtputf8 and not self.enable_SMTPUTF8:
            await self.push('501 Error: SMTPUTF8 disabled')
            return
        self.envelope.smtp_utf8 = smtputf8
        size = params.pop('SIZE', None)
        if size:
            if isinstance(size, bool) or not size.isdigit():
                await self.push(syntaxerr)
                return
            elif self.data_size_limit and int(size) > self.data_size_limit:
                self._zu_gross_merken(address, int(size))
                await self.push('552 Error: message size exceeds fixed maximum message size')
                return
        if params:
            log.debug("Unbekannte MAIL-FROM-Parameter von %s übergangen: %s",
                      self.session.peer, list(params.keys()))
        status = await self._call_handler_hook('MAIL', address, mail_options)
        if status is MISSING:
            self.envelope.mail_from = address
            self.envelope.mail_options.extend(mail_options)
            status = '250 OK'
        log.info('%r sender: %s', self.session.peer, address)
        await self.push(status)

    def _zu_gross_merken(self, absender: str, groesse: int) -> None:
        mb = 1024 * 1024
        self._ablehnung_merken(absender, [], groesse, f"Mail zu groß: {groesse / mb:.0f} MB, höchstens {self.data_size_limit / mb:.0f} MB")

    def _ablehnung_merken(self, absender: str, empfaenger: list[str], groesse: int, grund: str) -> None:
        """Eine Ablehnung ohne Handler ins Mail-Protokoll: Sonst fehlt der Scan, und nichts sagt warum. Nur für
        eingetragene Geräte, sonst füllten Fremde das Protokoll."""
        ip = (self.session.peer or ("",))[0]
        try:
            import mail_audit
            import smtp_relay
            if not smtp_relay.ist_relay_quelle(ip):
                return
            log.warning("SMTP-Relay: Mail von %s abgelehnt: %s", ip, grund)
            mail_audit.log_event(sender=absender or "", recipients=empfaenger, subject="", message_id="", action="relay_abgelehnt",
                                 size_bytes=groesse, processing_ms=0, quelle=ip,
                                 error=grund, tls=bool(getattr(self.session, "ssl", None)))
        except Exception as exc:                              # noqa: BLE001
            log.warning("Ablehnung für %s nicht protokolliert: %s", ip, exc)


class _OhneAuthTlsHinweis(logging.Filter):
    """aiosmtpd meldet bei jeder Verbindung „auth_required == True but auth_require_tls == False“. Das ist hier gewollt:
    ob TLS nötig ist, entscheidet die Sende-Identität. Nur diese eine Meldung wird verworfen, alles andere bleibt."""
    TEXT = "auth_required == True but auth_require_tls == False"

    def filter(self, record: logging.LogRecord) -> bool:
        return record.getMessage() != self.TEXT


def _auth_tls_hinweis_unterdruecken() -> None:
    import warnings
    logger = logging.getLogger("mail.log")
    if not any(isinstance(f, _OhneAuthTlsHinweis) for f in logger.filters):
        logger.addFilter(_OhneAuthTlsHinweis())
    warnings.filterwarnings("ignore", message="Requiring AUTH while not requiring TLS", category=UserWarning)


def neuer_submission_controller(handler, tls_ctx, hostname: str, port: int, **zusatz):
    """Listener für Einlieferung mit Login (587). Anmeldung ist Pflicht; STARTTLS wird angeboten, aber vom Listener nicht
    verlangt: ob TLS nötig ist, entscheidet `_submission_authenticator` je Identität (`tls_erforderlich`). Einziger Ort
    dieser Einstellungen — auch die Tests bauen den Listener hier."""
    _auth_tls_hinweis_unterdruecken()
    return _LenientController(handler, hostname=hostname, port=port, tls_context=tls_ctx, require_starttls=False,
                              auth_required=True, auth_require_tls=False, authenticator=_submission_authenticator,
                              **zusatz)


def _submission_authenticator(server, session, envelope, mechanism, auth_data):
    """Prüft die Anmeldung am Listener für Einlieferung mit Login (587) gegen die Sende-Identitäten. Bei Erfolg wird die
    Identität als `auth_data` an die Sitzung gehängt — der Handler liest sie später aus `session.auth_data`.

    Solange `SUBMISSION_ENABLED` aus ist, wird jede Anmeldung abgewiesen; der Port ist dann zwar offen, nimmt aber
    niemanden an (live umschaltbar, ohne Neustart)."""
    from aiosmtpd.smtp import AuthResult, LoginPassword
    if not settings_store.get("SUBMISSION_ENABLED"):
        return AuthResult(success=False, handled=False)
    if not isinstance(auth_data, LoginPassword):
        return AuthResult(success=False, handled=False)
    quelle = ""
    try:
        peer = getattr(session, "peer", None)
        if peer:
            quelle = peer[0]
    except Exception:                                         # noqa: BLE001
        pass
    try:
        import sende_identitaeten
        ident = sende_identitaeten.pruefe_login(auth_data.login, auth_data.password, quelle)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Einlieferung mit Login: Prüfung fehlgeschlagen: %s", exc)
        return AuthResult(success=False, handled=False)
    if ident:
        # TLS je Identität: Vorgabe „erforderlich“. Der Listener verlangt selbst kein TLS (sonst käme ein Gerät ohne TLS nie
        # bis hierher); die Entscheidung fällt erst, wenn die Identität bekannt ist. Das Kennwort ist dann schon im
        # Klartext übertragen — abgewiesen wird die Anmeldung, nicht die Übertragung.
        if ident.get("tls_erforderlich", True) is not False and getattr(session, "ssl", None) is None:
            log.warning("Einlieferung mit Login: Anmeldung von %s ohne TLS abgewiesen — Identität %s verlangt TLS",
                        quelle or "?", ident.get("login", "?"))
            return AuthResult(success=False, handled=False)
        return AuthResult(success=True, auth_data=ident)
    log.warning("Einlieferung mit Login: Anmeldung von %s abgewiesen", quelle or "?")
    return AuthResult(success=False, handled=False)


def _tls_stempel() -> tuple | None:
    """Kennung des Zertifikatspaares auf der Platte (Änderungszeit, Größe) —
    None, solange eines der beiden fehlt."""
    try:
        return tuple((s.st_mtime_ns, s.st_size) for s in
                     (Path(config.SMTP_TLS_CERT).stat(), Path(config.SMTP_TLS_KEY).stat()))
    except OSError:
        return None


def _smtp_servername() -> str:
    """Name in der Begrüßung „220 <name> ESMTP“: der eingestellte Hostname, sonst der Rechnername.
    Fragt nie das DNS (socket.getfqdn kann dort Sekunden warten)."""
    import smarthost
    return smarthost.eigener_name() or socket.gethostname() or "localhost"


class _LenientController(Controller):
    """Controller, der ein geändertes TLS-Zertifikat ohne Neustart übernimmt.

    ⚠️ Würde der TLS-Kontext nur EINMAL beim Start gebaut, läge ein neues
    Zertifikat (PFX-Import, Let's Encrypt samt automatischer
    Erneuerung, Wiederherstellung aus dem Backup) zwar auf der Platte, der
    Listener böte aber bis zum nächsten Neustart das alte an — bei einer
    Erneuerung nachts im Zeitplaner also das ablaufende.

    Deshalb vergleicht `factory()` vor jeder neuen Verbindung die Kennung der
    beiden Dateien (`_tls_stempel`) und baut bei einer Änderung den Kontext neu.
    Das deckt JEDEN Schreibweg ab, auch künftige, ohne dass einer daran denken
    muss. Passen Zertifikat und Schlüssel (noch) nicht zusammen — zwischen den
    beiden atomaren Schreibvorgängen —, bleibt der alte Kontext und die nächste
    Verbindung versucht es erneut. Bestehende Verbindungen behalten ihren.
    Der Rückweg zu Exchange (`smarthost._client_tls_context`) liest das
    Zertifikat ohnehin bei jedem Versand."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Aufrufer übergeben den Kontext aus den aktuellen Dateien.
        self._tls_stempel = _tls_stempel()
        self._exo_ctx = self._exo_kontext_bauen()

    @staticmethod
    def _exo_kontext_bauen():
        try:
            return _build_tls_context(exo=True)
        except Exception as exc:                              # noqa: BLE001
            log.warning("TLS-Kontext für Exchange Online nicht baubar (%s) — Annahme von Exchange Online nicht möglich", exc)
            return None

    def tls_auffrischen(self) -> bool:
        """Kontext neu bauen, falls sich das Zertifikat geändert hat. True = neu."""
        stempel = _tls_stempel()
        if stempel == self._tls_stempel:
            return False
        try:
            ctx = _build_tls_context()
        except Exception as exc:                              # noqa: BLE001
            log.warning("TLS-Zertifikat geändert, aber nicht ladbar (%s) — "
                        "bisheriges bleibt", exc)
            return False
        self.SMTP_kwargs["tls_context"] = ctx
        self.SMTP_kwargs["require_starttls"] = ctx is not None
        self._exo_ctx = self._exo_kontext_bauen()
        self._tls_stempel = stempel
        log.info("TLS-Zertifikat neu geladen — neue Verbindungen nutzen es (STARTTLS: %s)",
                 "ja" if ctx else "nein")
        return True

    def factory(self):
        self.tls_auffrischen()
        # Neutrale Begrüßung „220 <name> ESMTP“ — aiosmtpd nennt sonst „Python SMTP 1.4.6“ und verrät so
        # Software und Fassung.
        # ⚠️ `hostname` ausdrücklich setzen: ohne ihn fragt aiosmtpd bei JEDER neuen Verbindung
        # socket.getfqdn() — auf einem Rechner mit langsamer Namensauflösung wartet der erste Client
        # bis zu einer halben Minute auf die Begrüßung. Der Name kommt aus den Einstellungen (derselbe
        # wie beim Rückweg), sonst der Rechnername — nie getfqdn(). tests/test_smtp_servername.py
        smtp = _LenientSMTP(self.handler, **{"ident": "ESMTP", "hostname": _smtp_servername(), **self.SMTP_kwargs})
        smtp._exo_tls_context = self._exo_ctx
        return smtp

    def _trigger_server(self):
        # aiosmtpd verbindet sich zur Bereitschaftspruefung mit dem Bind-Namen. Unter
        # Windows ist 0.0.0.0 als Verbindungsziel ungueltig (WinError 10049) -
        # dann stuerzt der Start ab. Fuer die Pruefung genuegt Loopback.
        gebunden = self.hostname
        if gebunden in ("0.0.0.0", "::"):
            self.hostname = "127.0.0.1" if gebunden == "0.0.0.0" else "::1"
        try:
            super()._trigger_server()
        finally:
            self.hostname = gebunden


# Cipherliste der Geräteseite — Begründung in _build_tls_context().
GERAETE_CIPHERS = "DEFAULT:@SECLEVEL=0"


_tls_fehlt_gemeldet = False


def _build_tls_context(exo: bool = False) -> ssl.SSLContext | None:
    global _tls_fehlt_gemeldet
    cert, key = Path(config.SMTP_TLS_CERT), Path(config.SMTP_TLS_KEY)
    if cert.exists() and key.exists():
        _tls_fehlt_gemeldet = False        # ist es später wieder weg, soll es wieder gemeldet werden
    if not cert.exists() or not key.exists():
        if not _tls_fehlt_gemeldet:       # der Aufruf kommt je Listener (Geräte, Exchange): eine Zeile genügt
            log.warning("TLS-Zertifikat fehlt (%s / %s) — SMTP läuft OHNE STARTTLS", cert, key)
            _tls_fehlt_gemeldet = True
        return None
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    # Alte Geräte: TLS 1.0/1.1 und statischen RSA-Schlüsseltausch zulassen. Ein
    # Scanner von 2012 kann nichts Besseres, und Klartext wäre die Alternative —
    # nicht ein neueres TLS.
    #
    # Die Mindestversion allein genügt unter OpenSSL 3 NICHT: Sicherheitsstufe 2 verbietet TLS 1.0/1.1 und deren
    # SHA-1-Signaturen, und mit Pythons eigener Cipherliste blieb unter
    # OpenSSL 3.5 (im Abbild) keine kRSA-Suite übrig, unter 3.0 noch sechs — ein
    # HP-Gerät, das nur TLS_RSA_WITH_AES_128_CBC_SHA256 kann, scheiterte im
    # Abbild am Handshake. Deshalb
    # OpenSSLs DEFAULT-Liste auf Stufe 0. Sie ordnet ECDHE/AES-GCM vorn ein, und
    # create_default_context setzt OP_CIPHER_SERVER_PREFERENCE: Moderne Clients
    # bekommen weiter TLS 1.3 bzw. Forward Secrecy, die alten Suites sind nur
    # Rückfallebene. NULL-/anonyme Suites enthält DEFAULT nicht.
    #
    # Nur HIER, auf der Geräteseite. Der Weg zu Exchange (smarthost.py) und die
    # Weboberfläche bleiben bei den strengen Vorgaben.
    # kRSA setzt ein RSA-Zertifikat voraus (bei einem EC-Zertifikat gehen nur die
    # ECDHE-Suites).
    ctx.set_ciphers(GERAETE_CIPHERS)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)   # TLSv1 ist absichtlich
        try:
            ctx.minimum_version = ssl.TLSVersion.TLSv1
        except (ValueError, AttributeError):
            pass
    ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
    if exo:
        import exo_quelle
        exo_quelle.clientzert_anfordern(ctx)      # Client-Zertifikat anfordern (nicht verlangen) und prüfen
    return ctx


def _run_webui() -> None:
    from webui.app import app as fastapi_app
    cert, key = Path(config.SMTP_TLS_CERT), Path(config.SMTP_TLS_KEY)
    ssl_kwargs: dict = {}
    if cert.exists() and key.exists():
        ssl_kwargs = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
        log.info("Web-UI mit TLS (https://%s:%d)", config.WEBUI_BIND, config.WEBUI_PORT)
    else:
        log.info("Web-UI ohne TLS (http://%s:%d) — noch kein Zertifikat", config.WEBUI_BIND, config.WEBUI_PORT)
    # Welches Zertifikat diese Laufzeit bedient — Grundlage für „Neustart nötig“ nach jeder
    # Ausstellung (tls_stand).
    import tls_stand
    tls_stand.merken_beim_start(bool(ssl_kwargs))

    import smarthost
    smarthost.altstand_sichern()
    import oauth_rueckweg
    oauth_rueckweg.benutzeranmeldung_aufgeben()

    import zugriffslog
    zugriffslog.anschliessen()
    if ssl_kwargs:
        # Den TLS-Kontext festhalten, um ein ERNEUERTES Zertifikat ohne Neustart nachzuladen
        # (_webui_tls_nachladen). Gilt nur, solange die Oberfläche schon über HTTPS läuft; der
        # Wechsel HTTP → HTTPS braucht den Neustart (tls_umschalten, von selbst).
        def _fabrik(_cfg, standard):
            global _webui_ssl, _webui_namen
            import tls_cert
            _webui_ssl = standard()
            _webui_namen = set(tls_cert.info().get("hostnames") or [])
            return _webui_ssl
        ssl_kwargs["ssl_context_factory"] = _fabrik
    threading.Thread(target=_webui_tls_wache, args=(bool(ssl_kwargs),), name="webui-tls",
                     daemon=True).start()
    # Mit Zertifikat nimmt derselbe Port auch http:// an und leitet auf https:// weiter
    # (https_weiche) — sonst sähe ein altes Lesezeichen eine leere Antwort.
    import https_weiche
    uv_config = uvicorn.Config(fastapi_app, host=config.WEBUI_BIND, port=config.WEBUI_PORT,
                               log_level=(settings_store.get("LOG_LEVEL") or "info").lower(),
                               access_log=True,
                               log_config=None,   # sonst erreichen Zugriffszeilen das Protokoll nie (zugriffslog)
                               **ssl_kwargs)
    rueckfall = f"{settings_store.get('PUBLIC_HOSTNAME') or socket.gethostname()}:{config.WEBUI_PORT}"
    https_weiche.server_klasse(rueckfall)(uv_config).run()


_webui_ssl: ssl.SSLContext | None = None
_webui_namen: set[str] = set()


def _webui_tls_nachladen() -> bool:
    """Liegt ein anderes Zertifikat auf der Platte, als die Oberfläche bedient, wird es in den
    laufenden TLS-Kontext geladen — neue Verbindungen bekommen es, bestehende behalten ihres.

    Ohne Nachladen lieferte die Oberfläche nach einer automatischen Erneuerung (Zeitplaner) das ALTE
    Zertifikat weiter aus, bis zum nächsten Neustart — schlimmstenfalls bis über dessen Ablauf.
    Passen Zertifikat und Schlüssel gerade nicht zusammen (zwischen den beiden Schreibvorgängen),
    bleibt das bisherige, und der nächste Durchlauf versucht es erneut. True = nachgeladen.

    NUR bei denselben Namen (Erneuerung). Fehlt im neuen Zertifikat ein Name des bisherigen, würde
    der Browser unter dieser Adresse ohne Vorwarnung abgewiesen, auch auf einer gerade offenen
    Seite. Dann bleibt es beim angekündigten Neustart (Band)."""
    global _webui_namen
    import tls_stand
    if _webui_ssl is None or not tls_stand.stand().get("neustart_noetig"):
        return False
    import tls_cert
    neu = set(tls_cert.info().get("hostnames") or [])
    if not _webui_namen <= neu:
        return False
    try:
        _webui_ssl.load_cert_chain(certfile=config.SMTP_TLS_CERT, keyfile=config.SMTP_TLS_KEY)
    except (OSError, ssl.SSLError) as exc:
        log.warning("Weboberfläche: neues TLS-Zertifikat noch nicht ladbar (%s) — bisheriges bleibt", exc)
        return False
    tls_stand.merken_beim_start(True)
    _webui_namen = neu
    log.info("Weboberfläche: erneuertes TLS-Zertifikat ohne Neustart übernommen")
    return True


def _webui_tls_wache(mit_tls: bool) -> None:
    """Ohne TLS gestartet: alle 3 s, ob das erste Zertifikat da ist → Neustart auf HTTPS
    (tls_umschalten, ein Weg für Let's Encrypt, DNS-01 und PFX). Mit TLS: alle 30 s, ob ein
    erneuertes Zertifikat nachzuladen ist."""
    import tls_umschalten
    while True:
        time.sleep(30 if mit_tls else 3)
        try:
            if mit_tls:
                _webui_tls_nachladen()
            else:
                tls_umschalten.pruefen()
        except Exception as exc:                              # noqa: BLE001
            log.warning("Weboberfläche: TLS-Wache: %s", exc)


_beenden: asyncio.Event | None = None


async def _run_smtp() -> None:
    global _beenden
    _beenden = asyncio.Event()
    tls_ctx = _build_tls_context()
    handler = RelayHandler()
    controller = _LenientController(
        handler, hostname=config.SMTP_BIND, port=config.SMTP_PORT,
        tls_context=tls_ctx, require_starttls=tls_ctx is not None,
    )
    controller.start()
    import runtime_state
    runtime_state.smtp_controller = controller
    log.info("SMTP-Listener auf %s:%d gestartet (STARTTLS: %s)",
             config.SMTP_BIND, config.SMTP_PORT, "ja" if tls_ctx else "nein")
    # Einlieferung mit Login (587): nur mit TLS-Zertifikat — ohne wäre die Anmeldung ein Klartext-Login. Die Freischaltung
    # steuert SUBMISSION_ENABLED (im Authenticator geprüft, live umschaltbar).
    sub_controller = None
    if tls_ctx is not None:
        sub_controller = neuer_submission_controller(handler, tls_ctx, config.SMTP_BIND, config.SUBMISSION_PORT)
        sub_controller.start()
        log.info("Listener für Einlieferung mit Login auf %s:%d gestartet (Anmeldung Pflicht, TLS je Identität)",
                 config.SMTP_BIND, config.SUBMISSION_PORT)
    else:
        log.info("Listener für Einlieferung mit Login nicht gestartet — kein TLS-Zertifikat (Port %d bleibt zu)",
                 config.SUBMISSION_PORT)
    # Lebenszeichen für den Tauscher (update_tausch.gesund_abwarten): Erst
    # jetzt bedient der Listener — eine Fassung, die vorher abstürzt, wird
    # zurückgerollt.
    import update_tausch
    update_tausch.lebenszeichen_schreiben(Path(config.DATA_DIR), config.VERSION)
    # Nachbereitung anfordern, falls ein älterer Updater diese Fassung eingespielt hat (Units,
    # data\\-Rechte, Dienst-Wrapper) — verzögert, nie den Start blockierend.
    def _nachbereitung():
        try:
            import aktualisierung
            aktualisierung.nachbereitung_anfordern()
        except Exception as exc:                              # noqa: BLE001
            log.warning("Nachbereitung nicht angefordert: %s", exc)
    import aktualisierung as _akt
    _t = threading.Timer(_akt.NACHBEREITUNG_VERZOEGERUNG_S, _nachbereitung)
    _t.daemon = True
    _t.start()

    loop = asyncio.get_running_loop()
    # SIGTERM/SIGINT sauber beenden — add_signal_handler gibt es unter Windows
    # nicht, dort beendet der Dienstwrapper den Prozess.
    for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None)):
        if sig is None:
            continue
        try:
            loop.add_signal_handler(sig, _beenden.set)
        except (NotImplementedError, RuntimeError):
            pass
    try:
        await _beenden.wait()
    finally:
        log.info("SMTP-Listener wird beendet")
        # Keine neuen Verbindungen mehr; laufende Übergaben bis zur Antwort ans Gerät zu Ende führen.
        try:
            controller.loop.call_soon_threadsafe(controller.server.close)
        except Exception as exc:                              # noqa: BLE001
            log.warning("SMTP-Listener schließt nicht sauber: %s", exc)
        import arbeiter_pool
        offen = await asyncio.to_thread(arbeiter_pool.auf_laufende_warten)
        if offen:
            log.warning("Beenden nach %.0f Sekunden: %d Übergabe(n) noch nicht fertig", arbeiter_pool.ABSCHALT_FRIST_S, offen)
        if sub_controller is not None:
            try:
                sub_controller.loop.call_soon_threadsafe(sub_controller.server.close)
            except Exception as exc:                          # noqa: BLE001
                log.warning("Listener für Einlieferung mit Login schließt nicht sauber: %s", exc)
        controller.stop()
        if sub_controller is not None:
            sub_controller.stop()
        scheduler.stop()


class _ProactorRauschen(logging.Filter):
    """Windows (Proactor): ein Client, der die Verbindung hart schliesst (Browser, Scanner,
    Portscan), erzeugt beim Aufraeumen einen ERROR mit Traceback - ohne Folgen fuer den Dienst."""

    def filter(self, satz: logging.LogRecord) -> bool:
        ausnahme = satz.exc_info[1] if satz.exc_info else None
        return not (isinstance(ausnahme, ConnectionResetError)
                    and "_call_connection_lost" in satz.getMessage())


def main() -> None:
    logging.getLogger("asyncio").addFilter(_ProactorRauschen())
    settings_store.init(config._ENV_SEEDS)
    log_manager.setup(retention_days=settings_store.frist_tage("LOG_RETENTION_DAYS"),
                      tz_name=settings_store.get("LOG_TIMEZONE") or "UTC")
    log_manager.stufe_anwenden()
    import mail_trace
    mail_trace.install()
    logging.getLogger("mail.log").setLevel(logging.WARNING)
    logging.getLogger("mail.log").addFilter(smtp_rauschen.AbbruchLeiser())

    log.info("EXO SMTP Relay v%s startet (Python %s, %s)", config.VERSION,
             sys.version.split()[0], sys.platform)
    log.info("Datenverzeichnis: %s — PowerShell: %s", config.DATA_DIR, config.PWSH)

    import secure_io
    secure_io.ensure_dir(config.DATA_DIR)
    try:
        secure_io.harden_tree(config.DATA_DIR)
    except Exception as exc:                                  # noqa: BLE001
        log.error("Dateirechte-Härtung fehlgeschlagen: %s", exc)

    import aenderungsprotokoll
    aenderungsprotokoll.einrichten(Path(config.DATA_DIR) / "aenderungen.db")
    aenderungsprotokoll.aufraeumen(settings_store.frist_tage("AENDERUNGEN_RETENTION_DAYS"))

    import mail_audit
    mail_audit.init_db()
    mail_audit.prune_old_events(mail_audit.aufbewahrung_tage())

    import tls_cert
    try:
        tls_cert.altlast_entfernen()
        st = tls_cert.info()
        if st.get("vorhanden"):
            log.info("TLS-Zertifikat: %s (gültig bis %s)", ", ".join(st.get("hostnames") or []),
                     st.get("not_after", "?"))
        else:
            log.info("Kein TLS-Zertifikat — Oberfläche über HTTP, SMTP ohne STARTTLS "
                     "(Let's Encrypt oder PFX-Import unter Einstellungen → Allgemein → TLS-Zertifikat)")
    except Exception as exc:                                  # noqa: BLE001
        log.error("TLS-Zertifikat nicht lesbar: %s", exc)

    import startmenue                                          # nur Windows; NACH dem Zertifikat: der Link folgt ihm
    startmenue.aktualisieren()
    import apps_eintrag                                        # nur Windows; Version nach einem Update
    apps_eintrag.version_nachfuehren()

    import relay_hosts
    relay_hosts.aufraeumen()
    import smtp_acl                                            # einmalig: Bestand → erlaubte Netze,
    smtp_acl.vorbelegen()                                      # damit ein Update niemanden aussperrt
    import nur_docker
    if nur_docker.aktiv():                                     # Postfix-Container: Konfiguration ablegen,
        try:                                                   # auch ausgeschaltet („nichts hinauslassen“)
            import direktweg
            direktweg.schreiben()
        except Exception as exc:                               # noqa: BLE001
            log.error("Direktversand: Konfiguration für Postfix nicht geschrieben: %s", exc)

    threading.Thread(target=_run_webui, name="webui", daemon=True).start()
    log.info("Web-UI auf Port %d gestartet", config.WEBUI_PORT)
    scheduler.start()
    asyncio.run(_run_smtp())


if __name__ == "__main__":
    main()
