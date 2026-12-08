"""Fehlschlagende Zugriffe auf die Weboberfläche (z. B. /.env) stehen im Protokoll.

Mit uvicorns Standard-Logging erreichen die Zugriffszeilen nur die Konsole, nicht das
Live-Protokoll und die Protokolldatei. Der Test startet einen echten Server."""
import logging
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import zugriffslog                                        # noqa: E402
from webui import deps                                     # noqa: E402
from webui.app import app                                  # noqa: E402


@pytest.fixture
def uvicorn_logger_zurueck():
    namen = ("uvicorn", "uvicorn.error", "uvicorn.access")
    alt = {n: (logging.getLogger(n).handlers[:], logging.getLogger(n).propagate,
               logging.getLogger(n).filters[:]) for n in namen}
    yield
    for n, (h, p, f) in alt.items():
        lg = logging.getLogger(n)
        lg.handlers[:], lg.propagate, lg.filters[:] = h, p, f


def _lauf(**cfg) -> str:
    """Server starten, ein paar Pfade abfragen, alles Protokollierte als Text zurückgeben."""
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    deps._LOG_BUFFER.clear()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info", **cfg))
    t = threading.Thread(target=server.run, daemon=True); t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    try:
        for pfad in ("/.env", "/admin.php", "/health", "/static/style.css"):
            httpx.get(f"http://127.0.0.1:{port}{pfad}", follow_redirects=False)
    finally:
        server.should_exit = True; t.join(5)
    return "\n".join(deps._LOG_BUFFER)


def test_fehlschlagende_zugriffe_stehen_im_protokoll(uvicorn_logger_zurueck):
    zugriffslog.anschliessen()
    text = _lauf(log_config=None)
    assert "/.env" in text and "/admin.php" in text and "127.0.0.1" in text
    assert "404" in text
    assert "/health" not in text and "/static/style.css" not in text      # Dauerrauschen bleibt draußen


def test_gegenprobe_mit_dem_standardlogging_fehlen_die_zugriffe(uvicorn_logger_zurueck):
    """Ohne log_config=None (alter Stand) erreicht keine Zugriffszeile das Protokoll."""
    zugriffslog.anschliessen()
    assert "/.env" not in _lauf()


def test_erfolgreiche_zugriffe_verdraengen_das_protokoll_nicht():
    import logging as lg
    f = zugriffslog.NurFehlschlaege()
    def satz(status, pfad="/api/dashboard"):
        return lg.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", pfad, "1.1", status), None)
    assert f.filter(satz(200)) is False and f.filter(satz(302)) is False
    assert f.filter(satz(404, "/.env")) is True and f.filter(satz(401)) is True
    assert f.filter(satz(404, "/static/x.js")) is False
