"""Jede Instanz hat ein TLS-Zertifikat: Die Einrichtung ist erst mit Zertifikat fertig, und ohne Zertifikat steht ein Hinweis
im Dashboard und in der Karte „Sende-Identitäten“.

Diese Tests MÜSSEN fehlschlagen, wenn:
  - „Einrichtung abschließen“ ohne Zertifikat durchginge (Server prüft nicht),
  - die Prüfung auch MIT Zertifikat abwiese,
  - das Dashboard ohne Zertifikat nicht sagt, dass Port 587 zubleibt,
  - die Karte nicht sagt, dass Port 587 ohne Zertifikat zubleibt.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402
from conftest import WURZEL  # noqa: E402


def _ohne_zertifikat(monkeypatch):
    import tls_cert
    monkeypatch.setattr(tls_cert, "info", lambda *a, **k: {"vorhanden": False, "fehler": ""})


def test_abschliessen_ohne_zertifikat_wird_abgewiesen(client, monkeypatch):
    import settings_store
    settings_store.update({"SETUP_COMPLETE": False})
    _ohne_zertifikat(monkeypatch)
    r = client.post("/api/setup/mark-complete", json={})
    assert r.status_code == 409 and "Zertifikat" in r.json()["error"]
    assert not settings_store.get("SETUP_COMPLETE")


def test_abschliessen_mit_zertifikat_klappt(client):
    import settings_store
    settings_store.update({"SETUP_COMPLETE": False})
    r = client.post("/api/setup/mark-complete", json={})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert settings_store.get("SETUP_COMPLETE")


def test_zertifikat_mit_fehler_zaehlt_nicht(client, monkeypatch):
    import settings_store
    import tls_cert
    settings_store.update({"SETUP_COMPLETE": False})
    monkeypatch.setattr(tls_cert, "info", lambda *a, **k: {"vorhanden": True, "fehler": "abgelaufen"})
    assert client.post("/api/setup/mark-complete", json={}).status_code == 409


def test_dashboard_meldet_fehlendes_zertifikat_und_sagt_was_dann_gilt(client, monkeypatch):
    assert client.get("/api/dashboard").json()["tls"]["vorhanden"] is True
    _ohne_zertifikat(monkeypatch)
    assert client.get("/api/dashboard").json()["tls"]["vorhanden"] is False
    html = (WURZEL / "app" / "webui" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    zeile = next(z for z in html.splitlines() if "if (!r.tls.vorhanden)" in z)
    assert "Kein TLS-Zertifikat" in zeile and "Port 587" in zeile and "bleibt zu" in zeile and "step-2" in zeile


def test_karte_nennt_port_587_ohne_zertifikat(client, monkeypatch):
    assert client.get("/api/relay/identitaeten").json()["zertifikat"] is True
    _ohne_zertifikat(monkeypatch)
    assert client.get("/api/relay/identitaeten").json()["zertifikat"] is False
    html = (WURZEL / "app" / "webui" / "templates" / "relay.html").read_text(encoding="utf-8")
    assert "bleibt zu, solange kein TLS-Zertifikat" in html and "r.zertifikat ? 'none'" in html
