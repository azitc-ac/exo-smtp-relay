"""Gemeinsames Fundament der Weboberfläche — Anmeldung, Vorlagen, Protokoll.

Importrichtung:  app.py → routen/*.py → deps.py.
Diese Datei importiert kein Routenmodul und nicht `webui.app`.
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import logging
import queue as _queue_mod
import secrets
import threading
import time as _time
from pathlib import Path

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

import aenderungsprotokoll
import config
import kennwort_stand
import settings_store
import sitzung

log = logging.getLogger("webui")

security = HTTPBasic(auto_error=False)

_STATIC_DIR = Path(__file__).parent / "static"
_TEMPLATE_DIR = Path(__file__).parent / "templates"

templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))
templates.env.globals["version"] = config.VERSION
# Abzeichen „Preview“ — eine Quelle: preview_kennzeichen.py
import preview_kennzeichen as _preview  # noqa: E402
templates.env.globals["preview_marke"] = _preview.marke
templates.env.globals["preview_hinweis"] = _preview.hinweis


def ortszeit(wert) -> str:
    """ISO-Zeit (UTC) → „03.12.2026 00:53“ in der Zeitzone aus Einstellungen → Betrieb (LOG_TIMEZONE).
    In UTC wirkt eine Zeit kurz nach Mitternacht wie gestern. EIN Filter
    für jede Zeitangabe der Oberfläche."""
    import datetime as _dt
    import zoneinfo
    text = str(wert or "").strip()
    if not text:
        return ""
    try:
        t = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text                                           # kein Zeitpunkt: unverändert anzeigen
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    name = settings_store.get("LOG_TIMEZONE") or "UTC"
    try:
        zone = zoneinfo.ZoneInfo(name)
    except Exception:                                         # noqa: BLE001 — unbekannte Zone: UTC
        zone, name = _dt.timezone.utc, "UTC"
    aus = t.astimezone(zone).strftime("%d.%m.%Y %H:%M")
    return aus + " UTC" if name.upper() in ("UTC", "ETC/UTC", "GMT") else aus


templates.env.filters["ortszeit"] = ortszeit
# Datum ohne Uhrzeit (TT.MM.JJJJ), dieselbe Funktion wie im Statuskasten der Erneuerung.
templates.env.filters["datum"] = __import__("erneuerung").datum
templates.env.globals["zeitzone"] = lambda: settings_store.get("LOG_TIMEZONE") or "UTC"


def fusszeile() -> str:
    """Die „Über“-Fußzeile als HTML — für Seiten ohne base.html (Callback der
    Einrichtung). base.html bindet dieselbe Vorlage per include ein."""
    return templates.get_template("_fusszeile.html").render(version=config.VERSION)


def _lernmodus_rest_min() -> int:
    """Restminuten des Lernmodus — als Jinja-Global, damit das Banner auf JEDER
    Seite steht und keine Route es vergessen kann."""
    try:
        import smtp_relay
        from datetime import datetime, timezone
        bis = smtp_relay.lernmodus_bis()
        if not bis:
            return 0
        return max(1, round((bis - datetime.now(timezone.utc)).total_seconds() / 60))
    except Exception:                                         # noqa: BLE001
        return 0


templates.env.globals["lernmodus_rest_min"] = _lernmodus_rest_min


# ── Betriebszustände als Band auf JEDER Seite ───────────────────────────────
# Stünden „Relay abgeschaltet“ und „keine Postfachadressen“ nur in der Übersicht
# (dashboard.html, zeichneWarnungen) und Zustellfehler nur als Zahl in einer
# Kachel, sähe sie nicht, wer auf einer anderen Seite arbeitet — und
# ein vergessenes Abschalten weist stillschweigend jede Einlieferung ab.
# Jinja-Globals wie `lernmodus_rest_min`: keine Route kann sie vergessen.
# Erst nach abgeschlossener Einrichtung: Davor ist beides der Normalzustand,
# und der Assistent sagt selbst, was noch fehlt.

def _relay_aus_gemeldet() -> bool:
    """Relay abgeschaltet? Dann wird nichts zurückgehalten, sondern alles abgewiesen."""
    try:
        return bool(settings_store.get("SETUP_COMPLETE")) \
            and not settings_store.get("SMTP_RELAY_ENABLED")
    except Exception:                                         # noqa: BLE001
        return False


templates.env.globals["relay_aus_gemeldet"] = _relay_aus_gemeldet


def _adressen_gemeldet() -> bool:
    """Keine Postfachadresse bekannt → `smtp_relay.pruefe` weist jede
    Einlieferung mit 451 ab. `known_addresses()` fragt nie selbst ab."""
    try:
        if not settings_store.get("SETUP_COMPLETE"):
            return False
        import exo_mailboxes
        return not exo_mailboxes.known_addresses()
    except Exception:                                         # noqa: BLE001
        return False


templates.env.globals["adressen_gemeldet"] = _adressen_gemeldet


def _zustellfehler_anzahl() -> int:
    """Einlieferungen, die Exchange Online seit der letzten erfolgreichen
    Zustellung nicht annahm (`mail_audit.zustellfehler_offen`). Das Relay hat
    keine Warteschlange: Das Gerät bekam 451 und versucht es selbst erneut."""
    try:
        import mail_audit
        return mail_audit.zustellfehler_offen()
    except Exception:                                         # noqa: BLE001
        return 0


templates.env.globals["zustellfehler_anzahl"] = _zustellfehler_anzahl


def _tls_ablauf_tage() -> int | None:
    """Resttage des TLS-Zertifikats, wenn es binnen `LE_RENEW_DAYS` abläuft
    (sonst None). Die Erinnerung für alles, was niemand selbst erneuert —
    DNS-01 von Hand, PFX — und der sichtbare Hinweis, wenn die automatische
    Erneuerung (certbot oder DNS-API, scheduler._tls_pruefen) scheiterte.
    Anders als die Bänder oben auch vor abgeschlossener Einrichtung: Ein
    ablaufendes Zertifikat ist nie der Normalzustand."""
    try:
        import tls_cert
        st = tls_cert.info()
        if not st.get("vorhanden") or st.get("fehler"):
            return None
        tage = int(st["tage_rest"])
        return tage if tage <= int(settings_store.get("LE_RENEW_DAYS") or 14) else None
    except Exception:                                         # noqa: BLE001
        return None


templates.env.globals["tls_ablauf_tage"] = _tls_ablauf_tage


def _speicher_warnung() -> dict | None:
    """Wird der Platz im Datenverzeichnis knapp (speicher.py)? Dann das Band auf jeder Seite — auch vor
    abgeschlossener Einrichtung, denn eine volle Platte ist nie der Normalzustand."""
    try:
        import speicher
        s = speicher.stand()
        return s if s["zustand"] in ("warnung", "fehler") else None
    except Exception:                                         # noqa: BLE001
        return None


templates.env.globals["speicher_warnung"] = _speicher_warnung


def _update_verfuegbar() -> str | None:
    """Neuere Fassung im eingestellten Kanal (aus dem letzten Prüfergebnis,
    ohne Netz) — für das Band „Aktualisierung verfügbar“ auf jeder Seite."""
    try:
        import aktualisierung
        return aktualisierung.verfuegbare_version()
    except Exception:                                         # noqa: BLE001
        return None


templates.env.globals["update_verfuegbar"] = _update_verfuegbar


def _tls_neustart() -> dict | None:
    """Liegt ein anderes Zertifikat auf der Platte, als die Oberfläche ausliefert? Dann das Band
    „Neustart nötig“ — mit dem Ziel danach (startmenue.ziel_url) und, von Hand gestartet, ohne Knopf.
    Zustand aus tls_stand. Ohne Band bliebe das neue Zertifikat bis
    zum nächsten Update-Neustart liegen und wechselte dann unangekündigt."""
    try:
        import aktualisierung
        import startmenue
        import tls_stand
        st = tls_stand.stand()
        if not st.get("neustart_noetig"):
            return None
        import tls_umschalten
        art = aktualisierung.betriebsart()
        # auto: erstes Zertifikat — das Relay startet gerade von selbst neu (tls_umschalten); das
        # Band sagt das und wechselt mit, statt einen Knopf anzubieten.
        return {"namen": ", ".join((st.get("datei") or {}).get("namen") or []),
                "ziel": startmenue.ziel_url(), "knopf": art != "manuell",
                "auto": tls_umschalten.kommt() is not None}
    except Exception:                                         # noqa: BLE001
        return None


templates.env.globals["tls_neustart"] = _tls_neustart


def _gateway_name() -> str:
    return settings_store.get("GATEWAY_NAME") or "EXO SMTP Relay"


# Der Name im Kopf der Seite kommt für JEDE Vorlage von hier, nicht aus dem Kontext der einzelnen Route:
# Eine Route, die ihn vergisst, zeigte sonst den Standardnamen statt des eingestellten.
templates.context_processors.append(lambda request: {"gateway_name": _gateway_name()})


class _NotAuthenticated(Exception):
    def __init__(self, is_api: bool = False):
        self.is_api = is_api


class _KennwortZuerst(Exception):
    """Angemeldet mit dem Auslieferungs-Kennwort — erst ändern.

    Behandler in `app.py`: Seiten leiten zur Einrichtung (Schritt 1), API-
    Aufrufe bekommen 403 mit Hinweis."""

    def __init__(self, is_api: bool = False):
        self.is_api = is_api


# Was mit dem Auslieferungs-Kennwort erreichbar bleibt: die Einrichtungsseite
# (dort steht Schritt 1) und das Ändern selbst. Die
# Einrichtungsseite prüft ihre Anmeldung über `_check_auth`, deshalb steht sie hier.
NUR_MIT_VORGABE_KENNWORT = frozenset({"/einrichtung", "/api/password"})


def _vorgabe_kennwort_sperre(request: Request, user: str) -> None:
    """Angemeldet mit Vorgabe-Kennwort → nur Kennwort ändern.

    ⚠️ Ohne diese Sperre meldete das Auslieferungs-Kennwort (`admin`) voll an;
    ein Hinweis im Kopfbanner sperrt nichts. Wer ein frisch aufgesetztes Relay
    erreicht, bevor der Betreiber Schritt 1 abgeschlossen hat, hätte die
    Verwaltung — und damit die Geräteliste, also wer Post einliefern darf.

    Das Relay kennt nur die örtliche Anmeldung; es gibt keine Entra-Kennung,
    die ausgenommen werden müsste.
    """
    if request.url.path in NUR_MIT_VORGABE_KENNWORT:
        return
    if _password_change_required():
        raise _KennwortZuerst(is_api=ist_api_anfrage(request))


# ── Passwörter ────────────────────────────────────────────────────────────────

def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
    return f"pbkdf2:sha256:{salt}:{key.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        _, alg, salt, key_hex = stored.split(":", 3)
        assert alg == "sha256"
    except Exception:                                         # noqa: BLE001
        return False
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 260_000)
    return hmac.compare_digest(key.hex(), key_hex)


def _check_password(password: str) -> bool:
    stored_hash = settings_store.get("ADMIN_PASSWORD_HASH") or ""
    if stored_hash:
        return _verify_password(password, stored_hash)
    if not password or not config.WEBUI_PASSWORD:
        return False
    return secrets.compare_digest(password.encode(), config.WEBUI_PASSWORD.encode())


def _password_change_required() -> bool:
    """True, solange noch ein Vorgabe-/Platzhalterkennwort gilt.

    Ein eigenes Kennwort über `WEBUI_PASSWORD` in der Umgebung zählt als
    geändert — sonst bliebe ein so eingerichtetes Relay dauerhaft gesperrt.
    Die Regel steht in `kennwort_stand` — install.ps1 fragt dieselbe."""
    return kennwort_stand.aenderung_noetig(settings_store.get("ADMIN_PASSWORD_HASH") or "",
                                           config.WEBUI_PASSWORD)


templates.env.globals["password_change_required"] = _password_change_required


# ── Anmeldung ─────────────────────────────────────────────────────────────────

def _get_session_user(request: Request) -> str | None:
    cookie = request.cookies.get(sitzung.SESSION_COOKIE)
    if not cookie:
        return None
    payload = sitzung.verify_session_cookie(cookie)
    return payload.get("u") if payload else None


def ist_api_anfrage(request: Request) -> bool:
    """EINE Entscheidung: Antwort mit Statuscode (401/403) statt Weiterleitung zur Anmeldeseite?

    Ja bei /api/ und /log/, bei jeder schreibenden Methode (alles außer GET/HEAD/OPTIONS) und bei
    `Accept: application/json`. Die Weiterleitung bleibt für Seitenaufrufe per GET. ⚠️ Eine
    Weiterleitung bei einer schreibenden Anfrage endet bei einem Client, der ihr folgt, mit 200 und
    dem HTML der Anmeldeseite — ein Skript meldet dann einen Erfolg, der keiner war."""
    path = request.url.path
    if path.startswith("/api/") or path.startswith("/log/"):
        return True
    if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
        return True
    return "application/json" in request.headers.get("accept", "").lower()


def _check_auth(request: Request,
                credentials: HTTPBasicCredentials = Depends(security)) -> str:
    """Sitzungskeks → HTTP-Basic (Notzugang, gedrosselt) → 401 bzw. Weiterleitung."""
    user = _get_session_user(request)
    if user:
        _vorgabe_kennwort_sperre(request, user)
        aenderungsprotokoll.wer(user, "admin")
        return user
    if credentials and credentials.username and credentials.password:
        import login_drossel
        ip = request.client.host if request.client else "?"
        if login_drossel.gesperrt(ip):
            raise HTTPException(429, "Zu viele Fehlversuche — bitte kurz warten.")
        username = settings_store.get("WEBUI_USERNAME") or "admin"
        if (secrets.compare_digest(credentials.username.encode(), username.encode())
                and _check_password(credentials.password)):
            login_drossel.erfolg(ip)
            _vorgabe_kennwort_sperre(request, credentials.username)
            aenderungsprotokoll.wer(credentials.username, "admin")
            return credentials.username
        login_drossel.fehlversuch(ip)
        aenderungsprotokoll.buendeln("Zugang", "Anmeldung abgewiesen", ip)
        log.warning("Fehlgeschlagene Basic-Anmeldung von %s", ip)
    raise _NotAuthenticated(is_api=ist_api_anfrage(request))


# Es gibt nur eine Rolle; der Name sagt in den Routen, was verlangt wird.
_require_admin = _check_auth


# ── Protokollstrom im Arbeitsspeicher ────────────────────────────────────────
_LOG_BUFFER: collections.deque = collections.deque(maxlen=500)
_LOG_SUBSCRIBERS: list[_queue_mod.Queue] = []
_LOG_SUBSCRIBERS_LOCK = threading.Lock()


class _MemoryLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        line = self.format(record)
        _LOG_BUFFER.append(line)
        with _LOG_SUBSCRIBERS_LOCK:
            for q in _LOG_SUBSCRIBERS:
                try:
                    q.put_nowait(line)
                except _queue_mod.Full:
                    pass


_mem_handler = _MemoryLogHandler()
_mem_handler.setFormatter(logging.Formatter(
    "%(asctime)s %(levelname)-8s %(name)s: %(message)s", datefmt="%H:%M:%S"))
logging.getLogger().addHandler(_mem_handler)

_LOG_TOKENS: dict[str, float] = {}


def _make_log_token() -> str:
    token = secrets.token_urlsafe(32)
    _LOG_TOKENS[token] = _time.time() + 3600
    for k in [k for k, exp in _LOG_TOKENS.items() if _time.time() > exp]:
        _LOG_TOKENS.pop(k, None)
    return token


def _check_log_token(token: str) -> bool:
    exp = _LOG_TOKENS.get(token)
    return exp is not None and _time.time() < exp
