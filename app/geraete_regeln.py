"""Zusätzliche Grenzen für Geräte: das sichtbare „Von“ und Listen je Gerät.

`smtp_relay.pruefe()` prüft den Umschlag (MAIL FROM, RCPT TO). Ein Gerät kann im sichtbaren „Von“ (Kopfzeile From)
trotzdem etwas anderes zeigen: eine fremde Domäne oder, bei eigener Domäne, eine andere Person. Dieses Modul prüft
danach, nur für Geräte (nicht für Logins über Port 587, nicht für die Exchange-Annahme):

1. **Von-Prüfung:** Jede Adresse im „Von“ muss eine eigene Domäne tragen, genau wie der Umschlag-Absender
   (`smtp_relay._eigene_domaenen`, keine Subdomänen). Fremd oder nicht lesbar wird gezählt (`bilanz`: `von_fremd`,
   `von_unlesbar`) und gemeldet; abgelehnt nur, wenn der Schalter SMTP_RELAY_VON_ABLEHNEN an ist (ab Werk aus).
2. **Listen je Gerät** (optional, leer = keine Grenze): „Nur diese Absender“ gilt für den Umschlag UND für jede
   Adresse im „Von“ — sonst schriebe ein Scanner mit `scan@example.com` im Umschlag `chef@example.com` ins Von. „Nur an diese
   Empfänger“ gilt für jeden Empfänger; passt einer nicht, wird die ganze Mail abgelehnt (wie gemischte Empfänger).

Abgelehnt wird immer mit einer SMTP-Antwort an das Gerät (der Handler gibt sie zurück); nichts wird angenommen und
dann verworfen. Die Listen liegen in einer eigenen Tabelle in `relay_hosts.db` (damit in der Sicherung), damit die
gespiegelte Geräteliste unverändert bleibt; `entfernen()` gehört zum Löschen eines Geräts.
"""
from __future__ import annotations

import logging
import re
import time
from email.parser import BytesHeaderParser
from email.utils import getaddresses

log = logging.getLogger(__name__)

SCHALTER = "SMTP_RELAY_VON_ABLEHNEN"
ERLAUBT = (True, "", "")
FELD_ABSENDER = "Nur diese Absender"
FELD_EMPFAENGER = "Nur an diese Empfänger"
MELDE_ABSTAND_S = 300.0

_letzte: dict[str, str] = {}             # zuletzt gemeldeter Fall (nur Anzeige, geht beim Neustart verloren)
_gemeldet: dict[tuple, float] = {}       # (Gerät, Art) → Zeitpunkt der letzten Protokollzeile
_EINTRAG = re.compile(r"^(?:[^@\s,;<>]+)?@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}$")


# ── Tabelle ──────────────────────────────────────────────────────────────────
def _conn():
    import relay_hosts
    return relay_hosts._conn()


def _tabelle(c) -> None:
    c.execute("""CREATE TABLE IF NOT EXISTS geraete_regeln (
        ip         TEXT PRIMARY KEY,
        absender   TEXT NOT NULL DEFAULT '',
        empfaenger TEXT NOT NULL DEFAULT ''
    )""")


def liste_lesen(text: str) -> list[str]:
    """„a@example.com, @example.com“ → ['a@example.com', '@example.com']. ValueError mit Text bei einem ungültigen Eintrag."""
    aus = []
    for teil in re.split(r"[,;\s]+", (text or "").strip().lower()):
        if not teil:
            continue
        if not _EINTRAG.match(teil):
            raise ValueError(f"„{teil}“ ist weder eine Adresse noch @domäne")
        if teil not in aus:
            aus.append(teil)
    return aus


def lesen(ip: str) -> dict[str, list[str]]:
    with _conn() as c:
        _tabelle(c)
        z = c.execute("SELECT absender, empfaenger FROM geraete_regeln WHERE ip = ?", (ip,)).fetchone()
    if not z:
        return {"absender": [], "empfaenger": []}
    return {"absender": [a for a in z["absender"].split(",") if a], "empfaenger": [e for e in z["empfaenger"].split(",") if e]}


def alle() -> dict[str, dict[str, list[str]]]:
    with _conn() as c:
        _tabelle(c)
        zeilen = c.execute("SELECT ip, absender, empfaenger FROM geraete_regeln").fetchall()
    return {z["ip"]: {"absender": [a for a in z["absender"].split(",") if a],
                      "empfaenger": [e for e in z["empfaenger"].split(",") if e]} for z in zeilen}


def speichern(ip: str, *, absender: str | None = None, empfaenger: str | None = None,
              extern: bool = False) -> str:
    """Listen eines Geräts setzen (None = unverändert). → Fehlertext oder "" bei Erfolg.

    Absender nur aus eigenen Domänen; Empfänger fremder Domänen nur, wenn das Gerät extern senden darf."""
    import smtp_relay
    eigene = smtp_relay._eigene_domaenen()
    neu = lesen(ip)
    if absender is not None:
        try:
            a = liste_lesen(absender)
        except ValueError as exc:
            return f"{FELD_ABSENDER}: {exc}"
        fremd = [x for x in a if x.rsplit("@", 1)[-1] not in eigene]
        if fremd:
            return f"{FELD_ABSENDER}: {', '.join(fremd[:3])} gehört nicht zu diesem Tenant"
        neu["absender"] = a
    if empfaenger is not None:
        try:
            e = liste_lesen(empfaenger)
        except ValueError as exc:
            return f"{FELD_EMPFAENGER}: {exc}"
        fremd = [x for x in e if x.rsplit("@", 1)[-1] not in eigene]
        if fremd and not extern:
            return (f"{FELD_EMPFAENGER}: {', '.join(fremd[:3])} liegt außerhalb des Tenants, "
                    "das Gerät darf aber nicht extern senden")
        neu["empfaenger"] = e
    with _conn() as c:
        _tabelle(c)
        if not neu["absender"] and not neu["empfaenger"]:
            c.execute("DELETE FROM geraete_regeln WHERE ip = ?", (ip,))
        else:
            c.execute("INSERT INTO geraete_regeln (ip, absender, empfaenger) VALUES (?, ?, ?) "
                      "ON CONFLICT(ip) DO UPDATE SET absender = excluded.absender, empfaenger = excluded.empfaenger",
                      (ip, ",".join(neu["absender"]), ",".join(neu["empfaenger"])))
    return ""


def entfernen(ip: str) -> None:
    with _conn() as c:
        _tabelle(c)
        c.execute("DELETE FROM geraete_regeln WHERE ip = ?", (ip,))


# ── Prüfung ──────────────────────────────────────────────────────────────────
def von_adressen(raw: bytes) -> list[str] | None:
    """Adressen der Kopfzeile From, klein geschrieben. None, wenn sie fehlt, mehrfach vorkommt oder eine Adresse
    darin keine vollständige Form hat."""
    try:
        kopf = BytesHeaderParser().parsebytes(raw or b"")
        werte = kopf.get_all("From") or []
    except Exception:                                   # noqa: BLE001
        return None
    if len(werte) != 1:
        return None
    adressen = [a.strip().lower() for _n, a in getaddresses([str(werte[0])])]
    if not adressen or any(not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", a) for a in adressen):
        return None
    return adressen


def _passt(adresse: str, liste: list[str]) -> bool:
    adresse = (adresse or "").strip().lower()
    return adresse in liste or ("@" + adresse.rsplit("@", 1)[-1]) in liste


def _melden(ip: str, art: str, text: str) -> None:
    import bilanz
    bilanz.zaehlen(art)
    _letzte.update({"ip": ip or "", "art": art, "text": text})
    jetzt = time.monotonic()
    if jetzt - _gemeldet.get((ip, art), -MELDE_ABSTAND_S) >= MELDE_ABSTAND_S:
        _gemeldet[(ip, art)] = jetzt
        log.warning("Relay: Gerät %s — %s", ip or "?", text)


def zuletzt() -> dict[str, str]:
    """Zuletzt gemeldeter Fall ({ip, art, text}; leer, wenn seit dem Start keiner kam)."""
    return dict(_letzte)


def pruefen(raw: bytes, absender: str, empfaenger: list[str], ip: str) -> tuple[bool, str, str]:
    """Nach `smtp_relay.pruefe()` für Geräte: → (erlaubt, Protokollgrund, SMTP-Antwort)."""
    import settings_store
    import smtp_relay
    von = von_adressen(raw)
    ablehnen = bool(settings_store.get(SCHALTER))
    if von is None:
        _melden(ip, "von_unlesbar", f"ohne lesbares Von (Umschlag {absender or '<>'})")
        if ablehnen:
            return (False, f"Relay von {ip} abgelehnt — ohne lesbares Von (Schalter „Fremde Absenderdomäne im Von "
                           "ablehnen“)", "550 5.7.1 Kopfzeile From fehlt oder ist nicht lesbar")
    else:
        eigene = smtp_relay._eigene_domaenen()
        fremd = sorted({a.rsplit("@", 1)[-1] for a in von} - eigene)
        if fremd:
            _melden(ip, "von_fremd", f"fremde Domäne im Von: {', '.join(fremd[:3])} (Umschlag {absender or '<>'})")
            if ablehnen:
                return (False, f"Relay von {ip} abgelehnt — fremde Domäne im Von: {', '.join(fremd[:3])} (Schalter "
                               "„Fremde Absenderdomäne im Von ablehnen“)",
                        "550 5.7.1 Absender im Von gehört nicht zu diesem Tenant")

    regeln = lesen(ip)
    if regeln["absender"]:
        nicht = [a for a in [absender, *(von or [])] if not _passt(a, regeln["absender"])]
        if von is None:
            nicht.append("ohne lesbares Von")
        if nicht:
            return (False, f"Relay von {ip} abgelehnt — {', '.join(dict.fromkeys(nicht))} nicht freigegeben "
                           f"(Feld „{FELD_ABSENDER}“)",
                    "550 5.7.1 Absender für dieses Gerät nicht freigegeben")
    if regeln["empfaenger"]:
        nicht = [e for e in empfaenger if not _passt(e, regeln["empfaenger"])]
        if nicht:
            return (False, f"Relay von {ip} abgelehnt — Empfänger {', '.join(nicht[:3])} nicht freigegeben "
                           f"(Feld „{FELD_EMPFAENGER}“)",
                    "550 5.7.1 Empfänger für dieses Gerät nicht freigegeben")
    return ERLAUBT
