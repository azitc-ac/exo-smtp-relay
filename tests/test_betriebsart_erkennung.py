"""Die Betriebsart kommt aus RELAY_BETRIEBSART oder, ersatzweise, aus /.dockerenv — sonst läuft das Relay
„von Hand“. Es gibt keine Betriebsart „systemd“ mehr; die INVOCATION_ID, die jeder systemd-Dienst
(auch ein CI-Runner) mitbekommt, spielt keine Rolle."""
import pytest

import aktualisierung


@pytest.fixture
def ohne_dockerenv(monkeypatch):
    echt = aktualisierung.Path.exists
    monkeypatch.setattr(aktualisierung.Path, "exists",
                        lambda self: False if self.as_posix() == "/.dockerenv" else echt(self))


@pytest.mark.parametrize("art", ["docker", "windows", "manuell"])
def test_ausdruecklich_gesetzte_betriebsart_gilt(monkeypatch, art):
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    assert aktualisierung.betriebsart() == art


def test_systemd_ist_keine_betriebsart_mehr(monkeypatch, ohne_dockerenv):
    assert "systemd" not in aktualisierung.BETRIEBSARTEN
    monkeypatch.setenv("RELAY_BETRIEBSART", "systemd")
    monkeypatch.setenv("INVOCATION_ID", "abc")
    assert aktualisierung.betriebsart() == "manuell"
    monkeypatch.delenv("RELAY_BETRIEBSART")
    assert aktualisierung.betriebsart() == "manuell", "die INVOCATION_ID eines Dienstes macht kein systemd daraus"


def test_dockerenv_ist_der_rueckfall(monkeypatch):
    monkeypatch.delenv("RELAY_BETRIEBSART", raising=False)
    monkeypatch.setattr(aktualisierung.Path, "exists", lambda self: self.as_posix() == "/.dockerenv")
    assert aktualisierung.betriebsart() == "docker"
