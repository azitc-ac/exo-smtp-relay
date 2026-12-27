"""Mail-Protokoll je Einlieferung — SQLite im Datenverzeichnis.

Eine Zeile je SMTP-Transaktion: angenommen, abgelehnt, Zustellfehler. Das ist
die Stelle, an der ein Betreiber nachschlägt, warum ein Drucker seit Tagen
nichts mehr zustellt — das Logbuch rotiert, diese Tabelle bleibt.

Eintrag über `log_event()`.
"""
from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
import secure_io

log = logging.getLogger(__name__)

DB_PATH = Path(config.DATA_DIR) / "mail_audit.db"
_lock = threading.Lock()
_initialised = False


def _oeffnen() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    secure_io.harden_file(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@contextlib.contextmanager
def _conn():
    """Verbindung für EINEN Block: commit bzw. rollback wie bisher, danach GESCHLOSSEN.

    ⚠️ `with sqlite3.connect(...) as c:` schließt die Verbindung NICHT — der
    Kontextmanager von sqlite3 macht nur commit/rollback. Jede Abfrage ließ so
    eine offene Datei zurück, bis die Speicherbereinigung sie fand; die
    Dienst scheitert bei `ulimit -n 1024` (Debian-Vorgabe) sonst mit
    „Too many open files“."""
    c = _oeffnen()
    try:
        with c:
            yield c
    finally:
        c.close()


def init_db() -> None:
    global _initialised
    secure_io.ensure_dir(DB_PATH.parent)
    with _lock, _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS mail_log (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                ts            TEXT    NOT NULL,
                sender        TEXT,
                recipients    TEXT,
                subject       TEXT,
                message_id    TEXT,
                action        TEXT,
                size_bytes    INTEGER,
                processing_ms INTEGER,
                error         TEXT,
                quelle        TEXT,
                -- 1 = mit STARTTLS, 0 = Klartext; 1 = mindestens ein Ziel ausserhalb
                tls           INTEGER NOT NULL DEFAULT 0,
                extern        INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ts     ON mail_log(ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_action ON mail_log(action)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_quelle ON mail_log(quelle)")
        vorhanden = {z["name"] for z in conn.execute("PRAGMA table_info(mail_log)")}
        for spalte in ("tls", "extern"):
            if spalte not in vorhanden:
                conn.execute(f"ALTER TABLE mail_log ADD COLUMN {spalte} INTEGER NOT NULL DEFAULT 0")
    _initialised = True
    log.info("mail_audit: Datenbank bereit unter %s", DB_PATH)


def log_event(*, sender: str, recipients: list[str], subject: str, message_id: str,
              action: str, size_bytes: int = 0, processing_ms: int = 0,
              error: str | None = None, quelle: str = "", tls: bool = False,
              extern: bool = False) -> None:
    if not _initialised:
        log.warning("mail_audit: log_event(%s) verworfen — Datenbank nicht bereit", action)
        return
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with _lock, _conn() as conn:
            conn.execute(
                "INSERT INTO mail_log (ts, sender, recipients, subject, message_id, action, "
                "size_bytes, processing_ms, error, quelle, tls, extern) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (ts, sender, json.dumps(recipients, ensure_ascii=False), subject, message_id,
                 action, size_bytes, processing_ms, error, quelle, int(bool(tls)), int(bool(extern))))
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Schreiben fehlgeschlagen: %s", exc)


SUCHWOERTER_MAX = 8


def suchen(text: str = "", *, nur_fehler: bool = False, tage: int = 30, vor: int = 0, limit: int = 25,
           geraete: dict[str, str] | None = None) -> dict:
    """Letzte Einlieferungen, durchsuchbar → {"zeilen": [...], "weitere": bool}, neueste zuerst.

    Jedes Wort muss vorkommen: in Absender, Empfänger, Betreff, Adresse des Geräts, Fehlertext oder im Namen des Geräts
    (`geraete`: {ip: name}, der Name steht nicht im Mail-Protokoll). Groß und klein zählen nicht, auch bei Umlauten; `LIKE` kann
    das nur für A bis Z. `vor`: laufende Nummer, ab der weitergeblättert wird."""
    if not _initialised:
        return {"zeilen": [], "weitere": False}
    geraete = geraete or {}
    grenze = (datetime.now(timezone.utc) - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M:%SZ")
    bedingungen, params = ["ts >= ?"], [grenze]
    if vor:
        bedingungen.append("id < ?")
        params.append(vor)
    if nur_fehler:
        bedingungen.append("action <> 'relay'")
    woerter = str(text or "").casefold().split()[:SUCHWOERTER_MAX]
    if woerter:
        bedingungen.append("passt(sender, recipients, subject, quelle, error)")

    def passt(*felder) -> bool:
        alles = " ".join([*(str(f) for f in felder if f), geraete.get(felder[3] or "", "")]).casefold()
        return all(w in alles for w in woerter)
    try:
        with _conn() as conn:
            conn.create_function("passt", 5, passt)
            zeilen = [dict(z) for z in conn.execute(
                f"SELECT * FROM mail_log WHERE {' AND '.join(bedingungen)} ORDER BY id DESC LIMIT ?", (*params, limit + 1))]
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Suche fehlgeschlagen: %s", exc)
        return {"zeilen": [], "weitere": False, "fehler": True}
    for d in zeilen:
        try:
            d["recipients"] = json.loads(d.get("recipients") or "[]")
        except ValueError:
            d["recipients"] = []
        d["geraet"] = geraete.get(d.get("quelle") or "", "")
    return {"zeilen": zeilen[:limit], "weitere": len(zeilen) > limit}


def query_events(*, action: str | None = None, quelle: str | None = None,
                 limit: int = 200, offset: int = 0) -> list[dict]:
    if not _initialised:
        return []
    bedingungen, params = [], []
    if action:
        bedingungen.append("action = ?")
        params.append(action)
    if quelle:
        bedingungen.append("quelle = ?")
        params.append(quelle)
    where = ("WHERE " + " AND ".join(bedingungen)) if bedingungen else ""
    try:
        with _conn() as conn:
            zeilen = conn.execute(
                f"SELECT * FROM mail_log {where} ORDER BY ts DESC LIMIT ? OFFSET ?",
                (*params, limit, offset)).fetchall()
        aus = []
        for z in zeilen:
            d = dict(z)
            try:
                d["recipients"] = json.loads(d.get("recipients") or "[]")
            except Exception:                                 # noqa: BLE001
                d["recipients"] = []
            aus.append(d)
        return aus
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Abfrage fehlgeschlagen: %s", exc)
        return []


# Testmails aus der Oberfläche (testmail.py) laufen durch den echten Listener und stehen im
# Protokoll — aber unter dieser Quelle, nicht unter der IP des Geräts. In Zählungen über Geräte
# (Band „Zustellfehler“, Tageszähler, Auswertung) zählen sie nicht: Kein Gerät hat eingeliefert,
# keines bekam 451. Ein ERFOLG der Testmail räumt das Band
# dennoch ab: Er beweist, dass der Rückweg wieder offen ist.
TESTMAIL_PRAEFIX = "Testmail ("
_OHNE_TESTMAIL = "COALESCE(quelle, '') NOT LIKE 'Testmail (%'"   # NULL-Quelle zählt weiter
# Post, die Exchange Online einliefert (exo_quelle): kein Gerät und kein Login. Die Übersicht zählt sie im Hinweis „Sonderbetrieb“.
_OHNE_EXO = "COALESCE(quelle, '') <> 'exo'"


def testmail_quelle(geraet: str) -> str:
    """Die Quelle, unter der eine Testmail im Namen von `geraet` protokolliert wird."""
    return f"{TESTMAIL_PRAEFIX}{geraet})"


def anzahl_heute(quelle: str) -> int:
    """Wie viele Nachrichten von dieser Quelle (UTC-Tag) zugestellt wurden, z. B. `587:drucker.eg` für eine Sende-Identität."""
    if not _initialised:
        return 0
    heute = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        with _conn() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM mail_log WHERE ts >= ? AND quelle = ? AND action = 'relay'",
                                    (f"{heute}T00:00:00Z", quelle)).fetchone()[0])
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Tageszähler je Quelle fehlgeschlagen: %s", exc)
        return 0


def zuletzt_je_quelle(praefix: str = "587:") -> dict[str, str]:
    """Der Zeitpunkt (UTC, ISO) der letzten Zustellung je Quelle mit diesem Präfix → {quelle: ts}."""
    if not _initialised:
        return {}
    try:
        with _conn() as conn:
            return {r[0]: r[1] for r in conn.execute(
                "SELECT quelle, MAX(ts) FROM mail_log WHERE quelle LIKE ? AND action = 'relay' GROUP BY quelle",
                (praefix + "%",))}
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: letzte Zustellung je Quelle fehlgeschlagen: %s", exc)
        return {}


def zaehler_heute() -> dict[str, int]:
    """Je Aktion die Zahl der Ereignisse des laufenden Tages (UTC)."""
    if not _initialised:
        return {}
    heute = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        with _conn() as conn:
            zeilen = conn.execute(
                f"SELECT action, COUNT(*) AS n FROM mail_log WHERE ts >= ? AND {_OHNE_TESTMAIL} GROUP BY action",
                (f"{heute}T00:00:00Z",)).fetchall()
        return {z["action"]: z["n"] for z in zeilen}
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Tageszähler fehlgeschlagen: %s", exc)
        return {}


# Wie weit das Band „Zustellfehler“ zurückblickt. Ein Gerät, das nach einem
# Tag noch immer 451 bekommt, hat längst aufgegeben; ein älterer Fehler sagt
# über den jetzigen Rückweg nichts mehr.
ZUSTELLFEHLER_STUNDEN = 24


def zustellfehler_offen(stunden: int = ZUSTELLFEHLER_STUNDEN) -> int:
    """Zustellfehler (`relay_fehler`) seit der letzten erfolgreichen Zustellung,
    höchstens `stunden` zurück. Klappt die nächste Zustellung, ist der Rückweg wieder offen, und das Band
    verschwindet — ohne dass jemand etwas quittieren muss.

    Verglichen wird über die laufende Nummer, nicht die Zeit: Fehler und
    Erfolg in derselben Sekunde stünden sonst gleichauf."""
    if not _initialised:
        return 0
    grenze = (datetime.now(timezone.utc) - timedelta(hours=stunden)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with _conn() as conn:
            z = conn.execute(
                f"SELECT COUNT(*) AS n FROM mail_log WHERE action='relay_fehler' AND ts >= ? AND {_OHNE_TESTMAIL} "
                "AND id > COALESCE((SELECT MAX(id) FROM mail_log WHERE action='relay'), 0)",
                (grenze,)).fetchone()
        return int(z["n"] or 0)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Zustellfehler nicht zählbar: %s", exc)
        return 0


def letzte_uebergabe() -> dict | None:
    """Der jüngste Versuch, Post weiterzugeben: {ts, action} mit `relay` (gelungen), `relay_fehler` oder
    `relay_zurueckgehalten` (ein Teil der Empfänger vorläufig abgelehnt); None ohne Verkehr.
    Testmails zählen hier mit: Sie gehen denselben Weg, ihr Ausgang ist ein Beleg."""
    if not _initialised:
        return None
    try:
        with _conn() as conn:
            z = conn.execute("SELECT ts, action FROM mail_log WHERE action IN ('relay', 'relay_fehler', 'relay_zurueckgehalten') "
                             "ORDER BY id DESC LIMIT 1").fetchone()
        return dict(z) if z else None
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: letzte Übergabe nicht lesbar: %s", exc)
        return None


def auswertung(tage: int = 30) -> dict:
    """Für Übersicht und Geräteliste: was Geräte und Logins in den letzten `tage` × 24 Stunden einlieferten.

    Liefert {"quellen": {ip: {...}}, "gesamt": {...}} mit je: zugestellt, tls,
    klartext, intern, extern, abgelehnt, fehler. Die Zahlen kommen aus dem
    Mail-Protokoll, nicht aus den Tageszählern der Geräteliste: Nur hier steht,
    OB eine Einlieferung verschlüsselt war und WOHIN sie ging.
    """
    leer = lambda: {"zugestellt": 0, "tls": 0, "klartext": 0, "intern": 0, "extern": 0,  # noqa: E731
                    "abgelehnt": 0, "fehler": 0}
    if not _initialised:
        return {"quellen": {}, "gesamt": leer()}
    grenze = (datetime.now(timezone.utc) - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with _conn() as conn:
            zeilen = conn.execute(
                "SELECT quelle, "
                "SUM(CASE WHEN action='relay' THEN 1 ELSE 0 END) AS zugestellt, "
                "SUM(CASE WHEN action='relay' AND tls=1 THEN 1 ELSE 0 END) AS tls, "
                "SUM(CASE WHEN action='relay' AND tls=0 THEN 1 ELSE 0 END) AS klartext, "
                "SUM(CASE WHEN action='relay' AND extern=0 THEN 1 ELSE 0 END) AS intern, "
                "SUM(CASE WHEN action='relay' AND extern=1 THEN 1 ELSE 0 END) AS extern, "
                "SUM(CASE WHEN action='relay_abgelehnt' THEN 1 ELSE 0 END) AS abgelehnt, "
                "SUM(CASE WHEN action='relay_fehler' THEN 1 ELSE 0 END) AS fehler "
                f"FROM mail_log WHERE ts >= ? AND {_OHNE_TESTMAIL} AND {_OHNE_EXO} GROUP BY quelle", (grenze,)).fetchall()
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Auswertung fehlgeschlagen: %s", exc)
        return {"quellen": {}, "gesamt": leer()}
    quellen: dict[str, dict] = {}
    gesamt = leer()
    for z in zeilen:
        d = {k: int(z[k] or 0) for k in gesamt}
        quellen[z["quelle"] or "?"] = d
        for k in gesamt:
            gesamt[k] += d[k]
    return {"quellen": quellen, "gesamt": gesamt, "tage": tage}


def zurueckgehalten(tage: int = 30) -> int:
    """Einlieferungen der letzten `tage` × 24 Stunden, bei denen ein Ziel Empfänger vorläufig ablehnte (451 an den Absender,
    der wiederholt) — je Versuch, von Geräten und Logins."""
    if not _initialised:
        return 0
    grenze = (datetime.now(timezone.utc) - timedelta(days=tage)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with _conn() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM mail_log WHERE ts >= ? AND action = 'relay_zurueckgehalten' "
                                    f"AND {_OHNE_TESTMAIL} AND {_OHNE_EXO}", (grenze,)).fetchone()[0])
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: zurückgehaltene Mails nicht zählbar: %s", exc)
        return 0


def mit_statistik(geraete: list[dict], ausgewertet: dict) -> list[dict]:
    """Die Geräteliste, je Gerät ergänzt um seine Zahlen aus `auswertung()` (ohne Post: lauter Nullen)."""
    leer = {"zugestellt": 0, "tls": 0, "klartext": 0, "intern": 0, "extern": 0, "abgelehnt": 0, "fehler": 0}
    for g in geraete:
        g["statistik"] = ausgewertet["quellen"].get(g["ip"]) or dict(leer)
    return geraete


def aufbewahrung_tage() -> int:
    """So viele Tage bleibt das Mail-Protokoll („Aufbewahrung (Tage)“) — weiter zurück reicht auch keine Auswertung."""
    import settings_store
    return settings_store.frist_tage("LOG_RETENTION_DAYS")


def prune_old_events(retention_days: int = 90) -> int:
    if not _initialised:
        return 0
    grenze = (datetime.now(timezone.utc) - timedelta(days=retention_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with _lock, _conn() as conn:
            weg = conn.execute("DELETE FROM mail_log WHERE ts < ?", (grenze,)).rowcount
        if weg:
            log.info("mail_audit: %d Einträge älter als %d Tage entfernt", weg, retention_days)
        return weg
    except Exception as exc:                                  # noqa: BLE001
        log.warning("mail_audit: Aufräumen fehlgeschlagen: %s", exc)
        return 0
