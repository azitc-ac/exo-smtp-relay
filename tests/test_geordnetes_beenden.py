"""Beim Beenden führt das Relay laufende Übergaben zu Ende, statt sie abzubrechen: sonst hat Exchange Online die
Nachricht, das Gerät nicht seine Antwort, und die Nachricht kommt doppelt an."""
import re
import sys
import threading
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import handler  # noqa: E402


def test_warten_endet_mit_der_laufenden_uebergabe():
    with handler._LAUFEND_SPERRE:
        handler._laufend[0] += 1
    try:
        threading.Timer(0.3, lambda: _fertig()).start()
        t0 = time.monotonic()
        rest = handler.auf_laufende_warten(5.0, 0.05)
        assert rest == 0
        assert 0.25 < time.monotonic() - t0 < 3.0
    finally:
        with handler._LAUFEND_SPERRE:
            handler._laufend[0] = 0


def _fertig():
    with handler._LAUFEND_SPERRE:
        handler._laufend[0] -= 1


def test_warten_gibt_nach_der_frist_auf_und_meldet_den_rest():
    with handler._LAUFEND_SPERRE:
        handler._laufend[0] += 1
    try:
        assert handler.auf_laufende_warten(0.3, 0.05) == 1
    finally:
        with handler._LAUFEND_SPERRE:
            handler._laufend[0] = 0


def test_handle_data_zaehlt_die_laufende_uebergabe():
    quelle = (WURZEL / "app" / "handler.py").read_text(encoding="utf-8")
    kopf = quelle[quelle.index("    async def handle_DATA"):quelle.index("    async def _handle_data")]
    assert "_laufend[0] += 1" in kopf and "finally" in kopf and "_laufend[0] -= 1" in kopf


def test_beenden_schliesst_listener_wartet_und_stoppt_erst_dann():
    quelle = (WURZEL / "app" / "main.py").read_text(encoding="utf-8")
    i = quelle.index('log.info("SMTP-Listener wird beendet")')
    rest = quelle[i:i + 1500]
    assert rest.index("server.close") < rest.index("auf_laufende_warten") < rest.index("controller.stop()")


def test_docker_wartet_laenger_als_das_relay():
    compose = (WURZEL / "docker-compose.yml").read_text(encoding="utf-8")
    m = re.search(r"^\s+stop_grace_period:\s*(\d+)s", compose, re.M)
    assert m, "stop_grace_period fehlt: Docker beendet das Relay sonst nach 10 Sekunden"
    assert int(m.group(1)) > handler.ABSCHALT_FRIST_S + 5
