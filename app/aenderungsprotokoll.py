"""Änderungsprotokoll: wer hat wann was geändert, mit altem und neuem Wert.

EIN Weg für alles: Die Oberfläche (Middleware, `aenderungen_routen.py`), der Einstellungsspeicher
(`settings_store._save`) und Hintergrundläufe rufen `merke()` oder `werte()`. Dieses Modul kennt weder
Einstellungen noch Anmeldung; beides reicht die Anwendung herein (`einrichten`, `vorgang`, `wer`).

* **Wer:** Je Anfrage legt die Middleware einen `Vorgang` an (`vorgang()`), die Anmeldeprüfung trägt das Konto
  ein (`wer()`). Es ist EIN veränderliches Objekt im Kontext: Prüfungen laufen in einem eigenen Faden mit
  kopiertem Kontext, ein dort neu gesetzter Wert käme in der Route nicht an. Ohne Vorgang ist es „System“.
* **Geheimes** steht nie im Protokoll, nur dass es gesetzt, geändert oder entfernt wurde.
* **Nie im Weg:** Lässt sich nicht schreiben, geht die Änderung trotzdem durch. Die Lücke wird gezählt
  (`luecke()`), und der nächste gelungene Eintrag hält sie fest.
* **Backup:** Ein eingespieltes Backup dreht das Protokoll nicht zurück, seine Einträge kommen dazu (`einspielen`).
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

GESETZT, GEAENDERT, ENTFERNT = "gesetzt", "geändert", "entfernt"
SYSTEM = "System"
MAX_TEXT = 500
MAX_ZEILEN = 20_000                 # je Vorgang; eine Sammelaktion über alle Postfächer bleibt darunter
BUENDEL_S = 600                     # gleiche abgewiesene Anmeldungen zählen so lange in einer Zeile hoch
_SCHREIB_S = 30                     # ... und stehen höchstens so oft auf der Platte

_SCHEMA = """
CREATE TABLE IF NOT EXISTS aenderung (
  id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, ts TEXT NOT NULL, vorgang TEXT NOT NULL,
  wer TEXT NOT NULL, rolle TEXT NOT NULL, ip TEXT NOT NULL, bereich TEXT NOT NULL, was TEXT NOT NULL,
  ziel TEXT NOT NULL, feld TEXT NOT NULL, art TEXT NOT NULL, alt TEXT, neu TEXT, geheim INTEGER NOT NULL,
  anzahl INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS aenderung_ts ON aenderung(ts);
"""
_SPALTEN = "uid, ts, vorgang, wer, rolle, ip, bereich, was, ziel, feld, art, alt, neu, geheim, anzahl"

_datei: Path | None = None
_lock = threading.RLock()
_offen_fuer: str = ""               # Datei, deren Schema in diesem Prozess geprüft ist
_luecke: dict = {"anzahl": 0, "seit": ""}
_buendel: dict[tuple, dict] = {}


class Vorgang:
    """Eine Anfrage oder ein Hintergrundlauf. `zeilen` zählt, was dazu schon im Protokoll steht."""
    __slots__ = ("kennung", "wer", "rolle", "ip", "zeilen")

    def __init__(self, wer: str = "", rolle: str = "", ip: str = ""):
        self.kennung, self.wer, self.rolle, self.ip, self.zeilen = uuid.uuid4().hex[:12], wer, rolle, ip, 0


_jetzt: contextvars.ContextVar[Vorgang | None] = contextvars.ContextVar("aenderung_vorgang", default=None)


def einrichten(datei: Path | str) -> None:
    global _datei
    _datei = Path(datei)


def vorgang(wer_: str = "", rolle: str = "", ip: str = "") -> Vorgang:
    """Ab hier gehört alles im laufenden Kontext zu diesem Vorgang."""
    v = Vorgang(wer_, rolle, ip)
    _jetzt.set(v)
    return v


def wer(konto: str, rolle: str = "") -> None:
    """Angemeldetes Konto in den laufenden Vorgang eintragen (aus der Anmeldeprüfung)."""
    v = _jetzt.get()
    if v is not None and konto:
        v.wer, v.rolle = str(konto), rolle or v.rolle


# ── Geheimes ─────────────────────────────────────────────────────────────────

_GEHEIM = re.compile(r"passw|kennwort|passphras|secret|geheim|token|api[_-]?key|private|schluessel|credential|(?:^|_)(?:pw|pin|hash|pfx)(?:$|_)", re.I)
_ZUGANG_IN_ADRESSE = re.compile(r"(://)[^/@\s]+@")


def _text(wert) -> str:
    if wert is None:
        return ""
    if isinstance(wert, bool):
        return "an" if wert else "aus"
    if isinstance(wert, dict):
        t = ", ".join(f"{k}: {_text(v) or 'leer'}" for k, v in list(wert.items())[:60])
    elif isinstance(wert, (list, tuple, set)):
        t = "; ".join(_text(v) for v in list(wert)[:60])
    else:
        t = str(wert)
    t = _ZUGANG_IN_ADRESSE.sub(r"\1***@", t)
    return t if len(t) <= MAX_TEXT else t[:MAX_TEXT - 1] + "…"


def _art(alt, neu) -> str:
    leer_alt, leer_neu = alt in (None, "", [], {}), neu in (None, "", [], {})
    return GESETZT if leer_alt and not leer_neu else ENTFERNT if leer_neu and not leer_alt else GEAENDERT


def _enthaelt_geheimes(wert) -> bool:
    if isinstance(wert, dict):
        return any(_GEHEIM.search(str(k)) or _enthaelt_geheimes(v) for k, v in wert.items())
    return isinstance(wert, list) and any(_enthaelt_geheimes(v) for v in wert)


def _nach_kennung(liste) -> dict | None:
    """Liste von Einträgen als Wörterbuch nach ihrer Kennung; None, wenn sie keine eindeutige haben."""
    for k in ("id", "upn", "email", "name", "domain"):
        if liste and all(isinstance(e, dict) and isinstance(e.get(k), (str, int)) and e[k] != "" for e in liste):
            aus = {str(e.get("name") or e[k]) if k == "id" else str(e[k]): e for e in liste}
            if len(aus) == len(liste):
                return aus
    return None


def unterschiede(alt, neu, geheim: bool = False, _pfad: tuple = ()) -> list[tuple[str, str, object, object, bool]]:
    """[(Ziel, Feld, alt, neu, geheim)] — je geändertem Einzelwert eine Zeile. Wörterbücher und Listen mit Kennung
    werden aufgelöst: Ein geändertes Postfach ist eine Zeile, nicht die ganze Postfachliste."""
    if alt == neu:
        return []
    geheim = geheim or bool(_pfad and _GEHEIM.search(_pfad[-1]))
    if len(_pfad) < 4:
        a, n = alt, neu
        if isinstance(a, list) or isinstance(n, list):
            ka, kn = _nach_kennung(a or []), _nach_kennung(n or [])
            if (ka is not None or not a) and (kn is not None or not n) and (ka or kn):
                a, n = ka or {}, kn or {}
        if (isinstance(a, dict) or a is None) and (isinstance(n, dict) or n is None) and (a or n):
            # Ein neuer oder entfernter Eintrag ohne Geheimes ist EINE Zeile, nicht eine je Feld.
            ganz = _pfad and not geheim and not (a and n) and not _enthaelt_geheimes(a or n)
            if not ganz:
                aus = []
                for k in sorted(set(a or {}) | set(n or {}), key=str):
                    aus += unterschiede((a or {}).get(k), (n or {}).get(k), geheim, (*_pfad, str(k)))
                return aus
    if not geheim and (_enthaelt_geheimes(alt) or _enthaelt_geheimes(neu)):
        geheim = True                                         # zu tief zum Auflösen: lieber ganz verdecken
    return [(_pfad[0] if _pfad else "", " › ".join(_pfad[1:]), alt, neu, geheim)]


# ── Schreiben ────────────────────────────────────────────────────────────────

def _verbinden() -> sqlite3.Connection:
    global _offen_fuer
    if _datei is None:
        raise RuntimeError("Änderungsprotokoll nicht eingerichtet")
    con = sqlite3.connect(_datei, timeout=2.0)
    con.row_factory = sqlite3.Row
    if _offen_fuer != str(_datei) or not _datei.stat().st_size:
        con.executescript(_SCHEMA)
        _datei.chmod(0o600)
        _offen_fuer = str(_datei)
    return con


def _zeit() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _schreiben(zeilen: list[tuple]) -> bool:
    """Zeilen anhängen. Ein Fehler wird gezählt, nie weitergereicht."""
    with _lock:
        if _datei is None:
            return False                                      # Werkzeug oder Test ohne Protokoll
        try:
            con = _verbinden()
            try:
                with con:
                    if _luecke["anzahl"]:
                        con.execute(f"INSERT INTO aenderung ({_SPALTEN}) VALUES ({','.join('?' * 15)})",
                                    _zeile(Vorgang(SYSTEM), "Protokoll", f"Einträge fehlen: {_luecke['anzahl']}, "
                                           "das Protokoll ließ sich zuvor nicht schreiben"))
                    con.executemany(f"INSERT INTO aenderung ({_SPALTEN}) VALUES ({','.join('?' * 15)})", zeilen)
            finally:
                con.close()
            _luecke.update(anzahl=0, seit="")
            return True
        except Exception as exc:                              # noqa: BLE001 — eine Änderung scheitert nie am Protokoll
            if not _luecke["anzahl"]:
                _luecke["seit"] = _zeit()
            _luecke["anzahl"] += len(zeilen)
            log.error("Änderungsprotokoll: %d Eintrag/Einträge nicht geschrieben: %s", len(zeilen), exc)
            return False


def _zeile(v: Vorgang, bereich: str, was: str, ziel: str = "", feld: str = "", art: str = "", alt=None, neu=None,
           geheim: bool = False, uid: str = "", anzahl: int = 1) -> tuple:
    return (uid or uuid.uuid4().hex, _zeit(), v.kennung, v.wer, v.rolle, v.ip, bereich, _text(was), _text(ziel), _text(feld),
            art, None if geheim or alt is None else _text(alt), None if geheim or neu is None else _text(neu), int(geheim), anzahl)


def _wer_jetzt(system: str) -> Vorgang:
    v = _jetzt.get()
    if v is not None:
        return v
    return Vorgang(SYSTEM + (f": {system}" if system else ""))


def merke(bereich: str, was: str, ziel: str = "", *, alt=None, neu=None, geheim: bool = False, system: str = "") -> None:
    """Ein Ereignis festhalten. `system` nennt den Lauf, wenn keine Anfrage dahintersteht."""
    v = _wer_jetzt(system)
    art = _art(alt, neu) if geheim or alt is not None or neu is not None else ""
    if _schreiben([_zeile(v, bereich, was, ziel, art=art, alt=alt, neu=neu, geheim=geheim)]):
        v.zeilen += 1


def werte(bereich: str, name: str, alt, neu, *, geheim: bool = False, system: str = "") -> None:
    """Alten und neuen Stand eines Werts vergleichen und je Unterschied eine Zeile schreiben."""
    v = _wer_jetzt(system)
    zeilen = [_zeile(v, bereich, name, ziel, feld, _art(a, n), a, n, g)
              for ziel, feld, a, n, g in unterschiede(alt, neu, geheim)]
    rest = len(zeilen) - MAX_ZEILEN
    if rest > 0:
        zeilen = zeilen[:MAX_ZEILEN] + [_zeile(v, bereich, f"{name}: {rest} weitere Änderungen", "")]
    if zeilen and _schreiben(zeilen):
        v.zeilen += len(zeilen)


def buendeln(bereich: str, was: str, ip: str, ziel: str = "") -> None:
    """Gleiche Ereignisse (abgewiesene Anmeldungen) in EINER Zeile zählen: Wer Kennwörter durchprobiert, soll
    weder das Protokoll füllen noch je Versuch auf die Platte schreiben."""
    schluessel, jetzt = (bereich, was, ip, ziel), time.time()
    with _lock:
        for k in [k for k, b in _buendel.items() if jetzt - b["beginn"] > BUENDEL_S]:
            _buendel_sichern(_buendel.pop(k))
        b = _buendel.get(schluessel)
        if b is None:
            if len(_buendel) >= 500:                          # viele Adressen zugleich: ältestes Bündel abschließen
                _buendel_sichern(_buendel.pop(min(_buendel, key=lambda k: _buendel[k]["beginn"])))
            uid = uuid.uuid4().hex
            if _schreiben([_zeile(Vorgang("", "", ip), bereich, was, ziel, uid=uid)]):
                _buendel[schluessel] = {"uid": uid, "anzahl": 1, "gesichert": 1, "beginn": jetzt, "zuletzt": jetzt}
            return
        b["anzahl"] += 1
        if jetzt - b["zuletzt"] >= _SCHREIB_S:
            b["zuletzt"] = jetzt
            _buendel_sichern(b)


def _buendel_sichern(b: dict) -> None:
    if b["anzahl"] == b["gesichert"] or _datei is None:
        return
    try:
        con = _verbinden()
        try:
            with con:
                con.execute("UPDATE aenderung SET anzahl=? WHERE uid=?", (b["anzahl"], b["uid"]))
        finally:
            con.close()
        b["gesichert"] = b["anzahl"]
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Änderungsprotokoll: Zähler nicht gesichert: %s", exc)


def luecke() -> dict:
    """{"anzahl", "seit" (UTC, ISO)} der Einträge, die sich gerade nicht schreiben lassen."""
    with _lock:
        return dict(_luecke)


# ── Lesen ────────────────────────────────────────────────────────────────────

def _wo(von: str, bis: str, bereich: str, wer_: str, text: str) -> tuple[str, list]:
    teile, arg = ["1=1"], []
    for bed, wert in (("ts >= ?", von), ("ts < ?", bis), ("bereich = ?", bereich)):
        if wert:
            teile.append(bed)
            arg.append(wert)
    if wer_:
        teile.append("wer LIKE ? ESCAPE '\\'" if wer_ == SYSTEM else "wer = ?")
        arg.append(SYSTEM + "%" if wer_ == SYSTEM else ("" if wer_ == "-" else wer_))
    for wort in text.split()[:6]:
        muster = "%" + wort.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        spalten = ("wer", "ip", "was", "ziel", "feld", "alt", "neu")
        teile.append("(" + " OR ".join(f"{s} LIKE ? ESCAPE '\\'" for s in spalten) + ")")
        arg += [muster] * len(spalten)
    return " AND ".join(teile), arg


def lesen(*, von: str = "", bis: str = "", bereich: str = "", wer: str = "", text: str = "", vor: int = 0,
          anzahl: int = 100) -> dict:
    """Eine Seite, neueste zuerst: {"zeilen": [...], "vor": Marke der nächsten Seite oder 0}. `von`/`bis` als
    UTC-Zeitpunkte (ISO), `bis` ausschließlich."""
    with _lock:
        for b in _buendel.values():
            _buendel_sichern(b)
    if _datei is None or not _datei.exists():
        return {"zeilen": [], "vor": 0}
    wo, arg = _wo(von, bis, bereich, wer, text)
    if vor:
        wo, arg = wo + " AND id < ?", [*arg, vor]
    con = _verbinden()
    try:
        z = [dict(r) for r in con.execute(
            f"SELECT id, {_SPALTEN} FROM aenderung WHERE {wo} ORDER BY id DESC LIMIT ?", (*arg, anzahl + 1))]
    finally:
        con.close()
    return {"zeilen": z[:anzahl], "vor": z[anzahl - 1]["id"] if len(z) > anzahl else 0}


def auswahl() -> dict:
    """Bereiche und Konten, die im Protokoll vorkommen, für die Filter."""
    if _datei is None or not _datei.exists():
        return {"bereiche": [], "konten": []}
    con = _verbinden()
    try:
        bereiche = [r[0] for r in con.execute("SELECT DISTINCT bereich FROM aenderung ORDER BY bereich")]
        konten = [r[0] for r in con.execute("SELECT DISTINCT wer FROM aenderung WHERE wer NOT LIKE ? ORDER BY wer LIMIT 500",
                                            (SYSTEM + "%",))]
    finally:
        con.close()
    return {"bereiche": bereiche, "konten": konten}


def aufraeumen(tage: int) -> int:
    """Einträge löschen, die älter sind als `tage`. 0 oder weniger: nichts löschen."""
    if tage <= 0 or _datei is None or not _datei.exists():
        return 0
    grenze = (datetime.now(timezone.utc) - timedelta(days=tage)).isoformat(timespec="milliseconds")
    with _lock:
        con = _verbinden()
        try:
            with con:
                return con.execute("DELETE FROM aenderung WHERE ts < ?", (grenze,)).rowcount
        finally:
            con.close()


def einspielen(quelle: Path | str) -> int:
    """Einträge aus der Datei eines Backups übernehmen, die hier fehlen. Vorhandene bleiben unverändert."""
    fremd = sqlite3.connect(Path(quelle).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        zeilen = fremd.execute(f"SELECT {_SPALTEN} FROM aenderung ORDER BY id").fetchall()
    finally:
        fremd.close()
    if not zeilen:
        return 0
    with _lock:
        con = _verbinden()
        try:
            with con:
                vorher = con.execute("SELECT count(*) FROM aenderung").fetchone()[0]
                eigene = con.execute(f"SELECT {_SPALTEN} FROM aenderung ORDER BY id").fetchall()
                bekannt = {r["uid"] for r in eigene}
                neu = [tuple(z) for z in zeilen if z[0] not in bekannt]
                if not neu:
                    return 0
                # Die Seite blättert nach `id`: nach Zeit neu ordnen, sonst stünde Altes ganz oben.
                alle = sorted([tuple(r) for r in eigene] + neu, key=lambda z: z[1])
                con.execute("DELETE FROM aenderung")
                con.executemany(f"INSERT INTO aenderung ({_SPALTEN}) VALUES ({','.join('?' * 15)})", alle)
                return con.execute("SELECT count(*) FROM aenderung").fetchone()[0] - vorher
        finally:
            con.close()


# ── Einstellungsspeicher ─────────────────────────────────────────────────────

class Speicherstand:
    """Zuletzt gespeicherter Stand als eigene Kopie. Der Einstellungsspeicher gibt lebende Werte heraus, die Aufrufer
    an Ort und Stelle ändern: Ein Vergleich mit dem laufenden Stand sähe diese Änderungen nicht."""

    def __init__(self, ausgenommen: Callable[[str], bool], geheim: Callable[[str], bool]):
        self._ausgenommen, self._geheim, self._stand = ausgenommen, geheim, None

    def _abbild(self, daten: dict) -> dict[str, str]:
        return {k: json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)
                for k, v in daten.items() if not self._ausgenommen(k)}

    def merken(self, daten: dict) -> None:
        self._stand = self._abbild(daten)

    def gespeichert(self, daten: dict) -> None:
        """Nach jedem Schreiben: Unterschiede zum letzten Stand ins Protokoll."""
        neu, alt = self._abbild(daten), self._stand
        self._stand = neu
        if alt is None:
            return
        for k in sorted(set(alt) | set(neu)):
            if alt.get(k) != neu.get(k):
                werte("Einstellungen", k, json.loads(alt.get(k) or "null"), json.loads(neu.get(k) or "null"),
                      geheim=self._geheim(k))
