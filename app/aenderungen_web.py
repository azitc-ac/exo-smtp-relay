"""Änderungsprotokoll in der Weboberfläche: Zuordnung der Routen, Middleware, Abfrage und CSV.

Gemeinsam für mehrere Anwendungen; was sich unterscheidet, reichen sie herein: die Tabelle ihrer Routen
(`aenderungen_routen.ROUTEN`), das angemeldete Konto und die Zeitzone.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Callable, NamedTuple

import aenderungsprotokoll

RUMPF_MAX = 262_144                 # größere Anfragen (Uploads) werden für das Ziel nicht gelesen
CSV_MAX = 50_000


class R(NamedTuple):
    """Nach Erfolg schreibt die Middleware „Bereich: Satz“. `felder`: woraus das Ziel kommt, aus Teilen der Adresse
    oder dem JSON-Rumpf. Nie ein Feld, das ein Geheimnis oder einen Link-Schlüssel trägt."""
    bereich: str
    satz: str
    felder: tuple[str, ...] = ()


def _muster(pfad: str) -> re.Pattern:
    return re.compile("^" + re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(pfad)) + "$")


class Tabelle:
    """{"POST /pfad/{teil}": R(...) | Grund} zum Nachschlagen."""

    def __init__(self, routen: dict[str, R | str]):
        self._nach: dict[str, list[tuple[re.Pattern, R | str]]] = {}
        # Feste Adressen vor solchen mit Platzhaltern, sonst fängt der Platzhalter sie ab.
        for k, e in sorted(routen.items(), key=lambda t: t[0].count("{")):
            methode, pfad = k.split(" ", 1)
            self._nach.setdefault(methode, []).append((_muster(pfad), e))

    def eintrag(self, methode: str, pfad: str) -> tuple[R | str | None, dict[str, str]]:
        """(Eintrag, Teile der Adresse) zu einer Anfrage; (None, {}) ohne Eintrag."""
        for muster, e in self._nach.get(methode, ()):
            if m := muster.match(pfad):
                return e, m.groupdict()
        return None, {}


def ziel(e: R, teile: dict, rumpf: dict) -> str:
    """Worauf sich der Vorgang bezieht, aus Adresse und Rumpf."""
    aus = []
    for f in e.felder:
        wert = teile.get(f, rumpf.get(f))
        if isinstance(wert, list):
            wert = ", ".join(str(w) for w in wert[:5]) + (f" und {len(wert) - 5} weitere" if len(wert) > 5 else "")
        if isinstance(wert, bool):
            wert = "an" if wert else "aus"
        if isinstance(wert, (str, int, float)) and str(wert).strip():
            aus.append(str(wert).strip()[:200])
    return " · ".join(aus)


def _als_json(roh: bytes) -> dict:
    try:
        d = json.loads(roh)
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


async def protokollieren(request, call_next, tabelle: Tabelle, ip: str, konto: str = "", rolle: str = ""):
    """Rumpf der Middleware. Muss INNEN vor der Herkunftsprüfung stehen: Abgewiesene Anfragen haben nichts
    geändert. `konto`: aus dem Sitzungskeks, falls schon bekannt; sonst trägt es die Anmeldeprüfung nach."""
    v = aenderungsprotokoll.vorgang(ip=ip)
    v.wer, v.rolle = konto, rolle
    e, teile = tabelle.eintrag(request.method, request.url.path)
    if not isinstance(e, R):
        return await call_next(request)
    rumpf: dict = {}
    if e.felder and request.headers.get("content-type", "").startswith("application/json"):
        laenge = request.headers.get("content-length") or "0"
        if laenge.isdigit() and int(laenge) <= RUMPF_MAX:
            rumpf = _als_json(await request.body())
    antwort = await call_next(request)
    if 400 <= antwort.status_code < 500:
        return antwort                                        # abgewiesen, nichts geändert
    gescheitert = antwort.status_code >= 500
    if antwort.headers.get("content-type", "").startswith("application/json"):
        stuecke = [s async for s in antwort.body_iterator]

        async def _wieder():
            for s in stuecke:
                yield s
        antwort.body_iterator = _wieder()
        gescheitert = gescheitert or _als_json(b"".join(stuecke)).get("ok") is False
    await asyncio.to_thread(aenderungsprotokoll.merke, e.bereich, e.satz + (" – nicht gelungen" if gescheitert else ""),
                            ziel(e, teile, rumpf))
    return antwort


# ── Abfrage ──────────────────────────────────────────────────────────────────

def _tagesgrenze(tag: str, zone, plus: int = 0) -> str:
    if not tag:
        return ""
    t = datetime.strptime(tag, "%Y-%m-%d") + timedelta(days=plus)
    return t.replace(tzinfo=zone).astimezone(timezone.utc).isoformat(timespec="milliseconds")


def filter_aus(anfrage, zone) -> dict:
    """Filter aus den Parametern der Adresse; Tage gelten in der Anzeige-Zeitzone. ValueError bei falschem Datum."""
    p = anfrage.query_params
    try:
        return {"von": _tagesgrenze(p.get("von", ""), zone), "bis": _tagesgrenze(p.get("bis", ""), zone, 1),
                "bereich": p.get("bereich", ""), "wer": p.get("wer", ""), "text": p.get("q", "")[:200]}
    except OverflowError as exc:
        raise ValueError(str(exc)) from exc


def _zelle(wert) -> str:
    t = "" if wert is None else str(wert)
    return "'" + t if t[:1] in ("=", "+", "-", "@", "\t", "\r") else t          # Excel führt solche Zellen als Formel aus


def als_csv(auswahl: dict, zeit: Callable[[str], str]) -> str:
    """Dieselbe Auswahl für Excel: Semikolon, UTF-8 mit BOM, höchstens CSV_MAX Zeilen."""
    aus = io.StringIO()
    w = csv.writer(aus, delimiter=";")
    w.writerow(["Zeitpunkt", "Wer", "IP", "Bereich", "Was", "Ziel", "Feld", "Art", "Vorher", "Nachher", "Anzahl"])
    for z in aenderungsprotokoll.lesen(anzahl=CSV_MAX, **auswahl)["zeilen"]:
        alt, neu = ("(verdeckt)", "(verdeckt)") if z["geheim"] else (z["alt"], z["neu"])
        w.writerow([_zelle(x) for x in (zeit(z["ts"]), z["wer"], z["ip"], z["bereich"], z["was"], z["ziel"], z["feld"],
                                        z["art"], alt, neu, z["anzahl"])])
    return "﻿" + aus.getvalue()
