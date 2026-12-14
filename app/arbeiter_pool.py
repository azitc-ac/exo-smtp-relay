"""Arbeiter für die Übergabe eingelieferter Nachrichten.

Die Übergabe an Exchange Online oder den Postfix-Container blockiert (bis zu 10 Minuten Wartezeit auf die Antwort
nach dem Ende der Daten). Ohne eigene Grenze liefen diese Aufrufe im Standard-Executor des Listeners: bei wenigen
Kernen nur 8 bis 12 Fäden, und jede weitere Nachricht wartete ohne Antwort, bis das Gerät in seine eigene
Zeitüberschreitung lief und wiederholte.

Hier gilt eine feste Höchstzahl gleichzeitig bearbeiteter Nachrichten (Einstellung `SMTP_ARBEITER`). Jede zugelassene
Nachricht hat immer einen Faden; ist die Höchstzahl erreicht, lehnt `zulassen()` die nächste sofort ab (der
Aufrufer antwortet 451 4.3.2) — es gibt keine Warteschlange. Dieselbe Nachricht (gleicher Schlüssel) wird nie
zweimal gleichzeitig bearbeitet: Wiederholt das Gerät, während die erste Übergabe noch läuft, würde sie sonst
doppelt zugestellt.
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("arbeiter_pool")

STANDARD = 32
GRENZE = (1, 256)
ABSCHALT_FRIST_S = 25.0

VOLL = "voll"
IN_ARBEIT = "in_arbeit"

_sperre = threading.Lock()
_executor: ThreadPoolExecutor | None = None
_groesse = STANDARD
_belegt = 0
_hoechst = 0
_abgelehnt = 0
_schluessel: set[str] = set()


def groesse_aus_einstellung() -> int:
    import settings_store
    try:
        n = int(settings_store.get("SMTP_ARBEITER") or STANDARD)
    except (TypeError, ValueError):
        n = STANDARD
    return max(GRENZE[0], min(GRENZE[1], n))


def _pool() -> tuple[ThreadPoolExecutor, int]:
    """Der Pool entsteht beim ersten Gebrauch mit der eingestellten Größe (eine Änderung wirkt nach dem Neustart)."""
    global _executor, _groesse
    with _sperre:
        if _executor is None:
            _groesse = groesse_aus_einstellung()
            _executor = ThreadPoolExecutor(max_workers=_groesse, thread_name_prefix="smtp-arbeiter")
        return _executor, _groesse


def zulassen(schluessel: str) -> str | None:
    """None: zugelassen (danach genau einmal `freigeben`). Sonst der Grund der Ablehnung: VOLL oder IN_ARBEIT."""
    global _belegt, _hoechst, _abgelehnt
    _, groesse = _pool()
    with _sperre:
        if _belegt >= groesse:
            _abgelehnt += 1
            return VOLL
        if schluessel in _schluessel:
            return IN_ARBEIT
        _schluessel.add(schluessel)
        _belegt += 1
        _hoechst = max(_hoechst, _belegt)
        return None


def freigeben(schluessel: str) -> None:
    global _belegt
    with _sperre:
        if schluessel in _schluessel:
            _schluessel.discard(schluessel)
            _belegt -= 1


async def ausfuehren(funktion, *args, **kwargs):
    """Führt den blockierenden Aufruf im Pool aus. Der Kontext des Aufrufers (Trace-ID der Nachricht) gilt im Faden
    weiter — `run_in_executor` kopiert ihn nicht von selbst."""
    executor, _ = _pool()
    kontext = contextvars.copy_context()
    return await asyncio.get_running_loop().run_in_executor(
        executor, functools.partial(kontext.run, funktion, *args, **kwargs))


def belegt() -> int:
    with _sperre:
        return _belegt


def auf_laufende_warten(frist_s: float = ABSCHALT_FRIST_S, schritt_s: float = 0.2) -> int:
    """Wartet, bis keine Nachricht mehr in Arbeit ist, höchstens `frist_s`. Gibt die Zahl der noch laufenden zurück."""
    ende = time.monotonic() + frist_s
    while belegt() and time.monotonic() < ende:
        time.sleep(schritt_s)
    return belegt()


def zaehler() -> dict:
    with _sperre:
        return {"groesse": _groesse, "belegt": _belegt, "hoechst": _hoechst, "abgelehnt": _abgelehnt}


def zuruecksetzen_fuer_tests() -> None:
    global _executor, _belegt, _hoechst, _abgelehnt
    with _sperre:
        if _executor is not None:
            _executor.shutdown(wait=False)
        _executor = None
        _belegt = _hoechst = _abgelehnt = 0
        _schluessel.clear()
