"""DEBUG gilt höchstens 24 Stunden, egal wie es eingestellt wurde, und danach steht im Protokoll, warum es endete."""
import logging
from pathlib import Path

import pytest

import aenderungsprotokoll
import log_manager
import log_stufe
import settings_store

T0 = 1_800_000_000.0
H = 3600


@pytest.fixture
def stand(monkeypatch):
    """Einstellungen im Speicher; der Wurzel-Logger bleibt, wie er war."""
    daten = {"LOG_LEVEL": "INFO", "LOG_DEBUG_BIS": ""}
    monkeypatch.setattr(settings_store, "get", lambda k, d=None: daten.get(k, d))
    monkeypatch.setattr(settings_store, "update", daten.update)
    daten_zeilen = []
    monkeypatch.setattr(aenderungsprotokoll, "merke", lambda *a, **k: daten_zeilen.append(a))
    namen = ("", "asyncio", "httpcore", "msal", "urllib3", "uvicorn", "uvicorn.error", "uvicorn.access")
    vorher = {n: logging.getLogger(n).level for n in namen}
    yield daten, daten_zeilen
    for n, stufe in vorher.items():
        logging.getLogger(n).setLevel(stufe)


def test_debug_endet_nach_24_stunden_mit_grund(stand):
    daten, zeilen = stand
    daten["LOG_LEVEL"] = "DEBUG"
    log_manager.stufe_anwenden()
    log_stufe.takt(T0)
    assert log_stufe.bis()
    log_stufe.takt(T0 + 24 * H - 1)
    assert daten["LOG_LEVEL"] == "DEBUG" and logging.getLogger().level == logging.DEBUG and not zeilen
    log_stufe.takt(T0 + 24 * H)
    assert daten["LOG_LEVEL"] == "INFO" and log_stufe.bis() == "" and daten["LOG_DEBUG_BIS"] == ""
    assert logging.getLogger().level == logging.INFO, "wirkt ohne Neustart"
    assert len(zeilen) == 1 and "24 Stunden" in zeilen[0][1]
    log_stufe.takt(T0 + 48 * H)
    assert len(zeilen) == 1


def test_erneutes_speichern_verlaengert_nicht_neu_einschalten_schon(stand):
    daten, _ = stand
    daten["LOG_LEVEL"] = "DEBUG"
    log_stufe.takt(T0)
    frist = daten["LOG_DEBUG_BIS"]
    log_stufe.takt(T0 + 5 * H)
    assert daten["LOG_DEBUG_BIS"] == frist
    daten["LOG_LEVEL"] = "INFO"
    log_stufe.takt(T0 + 6 * H)
    assert daten["LOG_DEBUG_BIS"] == ""
    daten["LOG_LEVEL"] = "DEBUG"
    log_stufe.takt(T0 + 7 * H)
    assert daten["LOG_DEBUG_BIS"] > frist


@pytest.mark.parametrize("wert", ["", "quatsch", None, "2099-01-01T00:00:00+00:00"])
def test_ohne_brauchbare_frist_beginnt_sie_jetzt(stand, wert):
    """Installationen, die schon auf DEBUG standen, und eine Frist aus einem Backup oder bei falscher Uhr."""
    daten, _ = stand
    daten.update({"LOG_LEVEL": "DEBUG", "LOG_DEBUG_BIS": wert})
    log_stufe.takt(T0)
    assert daten["LOG_LEVEL"] == "DEBUG"
    log_stufe.takt(T0 + 24 * H)
    assert daten["LOG_LEVEL"] == "INFO"


@pytest.mark.parametrize("stufe", ["INFO", "WARNING", "ERROR"])
def test_andere_stufen_bleiben(stand, stufe):
    daten, zeilen = stand
    daten["LOG_LEVEL"] = stufe
    log_stufe.takt(T0)
    log_stufe.takt(T0 + 100 * H)
    assert daten["LOG_LEVEL"] == stufe and not zeilen and log_stufe.bis() == ""


def test_bibliotheken_schweigen_auch_bei_debug_und_uvicorn_folgt_sofort(stand):
    log_manager.stufe_anwenden("DEBUG")
    for name in ("asyncio", "httpcore.connection", "msal.application", "urllib3.connectionpool"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO), name
        assert logging.getLogger(name).isEnabledFor(logging.WARNING), name
    assert logging.getLogger("exo_mailboxes").isEnabledFor(logging.DEBUG)
    assert logging.getLogger("uvicorn").level == logging.DEBUG
    log_manager.stufe_anwenden("ERROR")
    assert logging.getLogger("asyncio").level == logging.ERROR == logging.getLogger("uvicorn.access").level


def test_der_takt_laeuft_im_hintergrund_und_nach_dem_speichern():
    app = Path(log_stufe.__file__).parent
    assert "log_stufe.takt()" in (app / "scheduler.py").read_text(encoding="utf-8")
    routen = [p for p in (app / "webui" / "routen").glob("*.py") if "log_manager.stufe_anwenden()" in p.read_text(encoding="utf-8")]
    assert routen and all("log_stufe.takt()" in p.read_text(encoding="utf-8") for p in routen)
