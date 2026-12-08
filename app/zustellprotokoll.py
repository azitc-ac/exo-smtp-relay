"""Zustellprotokoll des Direktversands: was der Postfix aus jeder Mail gemacht hat.

Der Postfix-Container legt alle 30 Sekunden das Ende seines Protokolls als `postfix.tail` in das
gemeinsame Verzeichnis (data/mta). Hier wird es gelesen: je Zustellversuch Zeit, Empfänger,
Zielserver, Ergebnis (zugestellt, zurückgestellt, abgewiesen) und die Antwort des fremden Servers im
Wortlaut — dazu eine Erklärung für die häufigsten Gründe. Die Oberfläche zeigt es in der Karte
Direktversand und unter dem Ergebnis der Testmail."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import config

DATEI = "postfix.tail"


def mta_verzeichnis() -> Path:
    """Gemeinsames Verzeichnis mit dem Postfix-Container (wie direktversand.mta_verzeichnis). Nur lesend;
    außerhalb von Docker gibt es die Datei nicht, die Liste bleibt leer."""
    return Path(config.DATA_DIR) / "mta"

_ZEILE = re.compile(r"^([A-Z][a-z]{2} [ \d]\d \d\d:\d\d:\d\d) \S+ postfix/(\w+)(?:/\w+)?\[\d+\]: ([0-9A-Za-z]+): (.*)$")
_MID = re.compile(r"\bmessage-id=<([^>]*)>")
_ZUSTELLUNG = re.compile(r"\bto=<([^>]*)>, (?:orig_to=<[^>]*>, )?relay=([^,]*), .*?\bdsn=([\d.]+), "
                         r"status=(sent|deferred|bounced) \((.*)\)\s*$")
_MONATE = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
ZUSTAND = {"sent": "zugestellt", "deferred": "zurueckgestellt", "bounced": "abgewiesen"}

# EINE Zuordnung: Muster in der Antwort des fremden Servers → was das heißt und was zu tun ist. Die
# erste Übereinstimmung zählt. Was hier nicht vorkommt, zeigt die Oberfläche wörtlich, ohne Erklärung.
DEUTUNG = [
    (r"\bspf\b|sender policy framework", "Der Zielserver lehnt den Absender wegen SPF ab. Steht die "
                                         "Ausgangsadresse im SPF-Eintrag der Absenderdomäne? „DNS prüfen“ zeigt es."),
    (r"\bptr\b|reverse dns|\brdns\b|5\.7\.25", "Der Zielserver verlangt einen passenden Rückwärtseintrag (PTR) zur "
                                               "Ausgangsadresse. Den setzt der Internetanbieter."),
    (r"spamhaus|\bdnsbl\b|\brbl\b|block ?list|blacklist|blocked using", "Die Ausgangsadresse steht auf einer "
                                                                          "Sperrliste. Beim Betreiber der Liste entsperren lassen."),
    (r"connection timed out|connect to .*: (?:connection refused|no route)|network is unreachable",
     "Der Zielserver ist nicht erreichbar. Ist Port 25 ausgehend freigegeben? „Port 25 prüfen“ zeigt es."),
    (r"greylist|try again later|rate limit|too many (?:connections|messages)", "Der Zielserver verlangt einen "
                                                                              "späteren Versuch oder begrenzt die Menge."),
    (r"user unknown|no such user|recipient address rejected: user|mailbox unavailable|5\.1\.1\b",
     "Die Empfängeradresse gibt es dort nicht. Tippfehler?"),
]


def deutung(antwort: str) -> str:
    text = (antwort or "").lower()
    for muster, erklaerung in DEUTUNG:
        if re.search(muster, text):
            return erklaerung
    return ""


def _zeit(text: str, jetzt: dt.datetime) -> str:
    """„Dec 01 12:00:01“ (UTC, ohne Jahr) → ISO. Liegt das Datum in der Zukunft, war es das Vorjahr."""
    monat, tag, uhr = text.split(None, 2)
    h, m, s = (int(x) for x in uhr.split(":"))
    t = dt.datetime(jetzt.year, _MONATE[monat], int(tag), h, m, s, tzinfo=dt.timezone.utc)
    if t > jetzt + dt.timedelta(days=1):
        t = t.replace(year=jetzt.year - 1)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def lesen(pfad: Path | None = None, jetzt: dt.datetime | None = None) -> list[dict]:
    """Alle Zustellversuche aus dem Protokollende, älteste zuerst. Leer, solange die Datei fehlt."""
    pfad = pfad or mta_verzeichnis() / DATEI
    jetzt = jetzt or dt.datetime.now(dt.timezone.utc)
    try:
        zeilen = pfad.read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    mid_von_id: dict[str, str] = {}
    versuche = []
    for z in zeilen:
        m = _ZEILE.match(z)
        if not m:
            continue
        zeit, prog, qid, rest = m.groups()
        if prog == "cleanup":
            mm = _MID.search(rest)
            if mm:
                mid_von_id[qid] = mm.group(1)
        elif prog == "smtp":
            zz = _ZUSTELLUNG.search(rest)
            if zz:
                an, relay, dsn, status, antwort = zz.groups()
                versuche.append({"zeit": _zeit(zeit, jetzt), "id": qid, "an": an, "relay": relay, "dsn": dsn,
                                 "status": ZUSTAND[status], "antwort": antwort})
    for v in versuche:
        v["message_id"] = mid_von_id.get(v["id"], "")
        v["deutung"] = deutung(v["antwort"]) if v["status"] != "zugestellt" else ""
    return versuche


def stand() -> str:
    """Zeitpunkt (ISO, UTC), zu dem der Container das Protokollende zuletzt schrieb; leer ohne Datei."""
    try:
        t = (mta_verzeichnis() / DATEI).stat().st_mtime
    except OSError:
        return ""
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def letzte(n: int = 20) -> list[dict]:
    """Die jüngsten Zustellversuche AUS DEM PROTOKOLLENDE, neueste zuerst — nicht alle: Ältere sind
    aus dem Ausschnitt herausgefallen."""
    return lesen()[::-1][:n]


def uebergabe_plus_taktung(uebergabe: str) -> str:
    """Zeitpunkt, ab dem eine Datei die Übergabe sicher enthalten müsste (Takt des Containers + Reserve)."""
    t = dt.datetime.fromisoformat(uebergabe.replace("Z", "+00:00")) + dt.timedelta(seconds=45)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def fuer_message_id(mid: str, uebergabe: str = "") -> dict:
    """Stand einer Mail: `zustand` ist wartet (noch nicht im Protokoll), zugestellt, zurueckgestellt
    oder abgewiesen, dazu der jüngste Versuch; nicht_im_ausschnitt: Datei neuer als die Übergabe, die Mail
    steht aber nicht mehr darin; kein_protokoll: keine Datei. Mehrere Empfänger: der schlechteste Stand zählt."""
    mid = (mid or "").strip().strip("<>")
    mine = [v for v in lesen() if mid and v["message_id"] == mid]
    if not mine:
        # Die Datei kommt alle 30 s neu. War sie schon NACH der Übergabe geschrieben und die Mail steht
        # trotzdem nicht darin, ist sie aus dem Ausschnitt gefallen — nicht „unbekannt“.
        if not stand():
            return {"zustand": "kein_protokoll", "versuche": []}
        if uebergabe and stand() > uebergabe_plus_taktung(uebergabe):
            return {"zustand": "nicht_im_ausschnitt", "versuche": []}
        return {"zustand": "wartet", "versuche": []}
    je_empfaenger: dict[str, dict] = {}
    for v in mine:
        je_empfaenger[v["an"]] = v                       # später überschreibt früher
    rang = {"zugestellt": 0, "zurueckgestellt": 1, "abgewiesen": 2}
    schlechtester = max(je_empfaenger.values(), key=lambda v: rang[v["status"]])
    return {"zustand": schlechtester["status"], "versuch": schlechtester, "versuche": mine}
