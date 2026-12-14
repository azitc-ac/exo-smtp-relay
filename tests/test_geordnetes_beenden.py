"""Beim Beenden führt das Relay laufende Übergaben zu Ende, statt sie abzubrechen: sonst hat Exchange Online die
Nachricht, das Gerät nicht seine Antwort, und die Nachricht kommt doppelt an."""
import re
import sys
import threading
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import arbeiter_pool  # noqa: E402
import handler  # noqa: E402


def test_warten_endet_mit_der_laufenden_uebergabe():
    arbeiter_pool.zuruecksetzen_fuer_tests()
    assert arbeiter_pool.zulassen("a") is None
    try:
        threading.Timer(0.3, lambda: arbeiter_pool.freigeben("a")).start()
        t0 = time.monotonic()
        rest = arbeiter_pool.auf_laufende_warten(5.0, 0.05)
        assert rest == 0
        assert 0.25 < time.monotonic() - t0 < 3.0
    finally:
        arbeiter_pool.zuruecksetzen_fuer_tests()


def test_warten_gibt_nach_der_frist_auf_und_meldet_den_rest():
    arbeiter_pool.zuruecksetzen_fuer_tests()
    assert arbeiter_pool.zulassen("a") is None
    try:
        assert arbeiter_pool.auf_laufende_warten(0.3, 0.05) == 1
    finally:
        arbeiter_pool.zuruecksetzen_fuer_tests()


def test_handle_data_zaehlt_die_laufende_uebergabe():
    quelle = (WURZEL / "app" / "handler.py").read_text(encoding="utf-8")
    kopf = quelle[quelle.index("    async def handle_DATA"):quelle.index("    async def _handle_data")]
    assert "arbeiter_pool.zulassen(" in kopf and "finally" in kopf and "arbeiter_pool.freigeben(" in kopf


def test_beenden_schliesst_listener_wartet_und_stoppt_erst_dann():
    quelle = (WURZEL / "app" / "main.py").read_text(encoding="utf-8")
    i = quelle.index('log.info("SMTP-Listener wird beendet")')
    rest = quelle[i:i + 1500]
    assert rest.index("server.close") < rest.index("auf_laufende_warten") < rest.index("controller.stop()")


def test_docker_wartet_laenger_als_das_relay():
    compose = (WURZEL / "docker-compose.yml").read_text(encoding="utf-8")
    m = re.search(r"^\s+stop_grace_period:\s*(\d+)s", compose, re.M)
    assert m, "stop_grace_period fehlt: Docker beendet das Relay sonst nach 10 Sekunden"
    assert int(m.group(1)) > arbeiter_pool.ABSCHALT_FRIST_S + 5
