"""Windows-Dienst-Wrapper: Eine Ausnahme beim Start steht mit Traceback im Ereignisprotokoll.

Der echte Wrapper (windows/service.py) läuft gegen Nachbauten von servicemanager/win32*. Der Test MUSS fehlschlagen,
wenn der Traceback nicht ins Ereignisprotokoll geschrieben wird oder die Ausnahme verschluckt wird
(dann endete der Dienst "sauber" statt mit dem Fehler, den der Installer erkennt).
"""
import importlib.util
import sys
import types

import pytest

from conftest import WURZEL

SERVICE = WURZEL / "windows" / "service.py"


@pytest.fixture
def wrapper(monkeypatch):
    meldungen = []
    sm = types.SimpleNamespace(LogInfoMsg=lambda m: meldungen.append(("info", m)),
                               LogErrorMsg=lambda m: meldungen.append(("fehler", m)),
                               LogWarningMsg=lambda m: meldungen.append(("warn", m)))

    class Rahmen:
        def ReportServiceStatus(self, status):
            meldungen.append(("status", status))

    monkeypatch.setitem(sys.modules, "servicemanager", sm)
    monkeypatch.setitem(sys.modules, "win32event", types.SimpleNamespace())
    monkeypatch.setitem(sys.modules, "win32service", types.SimpleNamespace(SERVICE_RUNNING=4, SERVICE_STOP_PENDING=3))
    monkeypatch.setitem(sys.modules, "win32serviceutil", types.SimpleNamespace(ServiceFramework=Rahmen))
    spec = importlib.util.spec_from_file_location("_service_unter_test", SERVICE)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    dienst = object.__new__(modul.RelayService)
    return dienst, meldungen


def test_ausnahme_beim_start_steht_mit_traceback_im_ereignisprotokoll(wrapper):
    dienst, meldungen = wrapper

    def kaputt():
        raise PermissionError("service.log gesperrt")
    dienst._lauf = kaputt
    with pytest.raises(PermissionError):
        dienst.SvcDoRun()
    fehler = [m for art, m in meldungen if art == "fehler"]
    assert len(fehler) == 1
    assert "PermissionError" in fehler[0] and "service.log gesperrt" in fehler[0] and "Traceback" in fehler[0]
    assert not any(art == "info" and m.endswith("Dienst beendet") for art, m in meldungen)


def test_normales_ende_schreibt_keinen_fehler(wrapper):
    dienst, meldungen = wrapper
    dienst._lauf = lambda: None
    dienst.SvcDoRun()
    assert [art for art, _ in meldungen if art == "fehler"] == []
    assert meldungen[-1] == ("info", "EXO SMTP Relay: Dienst beendet")
