"""Texte, die je Betriebsart anders sein müssen (HV1-Test 0.2.65-beta, GELB 1 und 2).

Unter systemd stand „Wechsel: windows\\install.ps1 aus dem jeweils anderen Paket“ (für Linux gibt es
kein Offline-Paket), und die Neustart-Hinweise der Backup-Seite nannten nur Windows und Docker.
Geprüft wird an den ECHTEN Seiten je Betriebsart; die Neustart-Befehle kommen aus EINER Quelle
(aktualisierung.NEUSTART_BEFEHL) — kein Template schreibt sie selbst hin.
"""
import re

import pytest

from conftest import WURZEL


@pytest.fixture
def seite(monkeypatch, einstellungen):
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        yield TestClient(app, base_url="https://testserver")
    finally:
        app.dependency_overrides.pop(_check_auth, None)


def _zustand(art):
    return {"ok": True, "aktuell": "0.3.1-beta", "betriebsart": art, "bereit": True, "hinweis": "",
            "offline": False, "ruecknahme_offen": False, "paket": "exo-smtp-relay-<neu>-x.zip",
            "schluessel": True, "kanal": "beta", "intervall": 0,
            "stand": {"neueste": "", "verfuegbar": False}, "status": {},
            "docker": {"image": "x", "befehl": "x"}, "zeit": 0}


@pytest.mark.parametrize("art", ["windows", "systemd", "docker", "manuell"])
def test_aktualisierung_wechselhinweis_nur_unter_windows(seite, monkeypatch, art):
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "zustand", lambda: _zustand(art))
    html = seite.get("/aktualisierung").text
    assert ("install.ps1" in html) == (art == "windows"), art
    if art == "systemd":
        assert "exo-smtp-relay-update.service" in html and "Dienst-Wrapper" not in html
    if art == "manuell":
        assert "exo-smtp-relay-update.service" not in html and "Dienst-Wrapper" not in html


@pytest.mark.parametrize("art", ["windows", "systemd", "docker", "manuell"])
def test_backup_nennt_den_neustart_dieser_betriebsart(seite, monkeypatch, art):
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: art)
    html = seite.get("/backup").text
    for andere, befehl in aktualisierung.NEUSTART_BEFEHL.items():
        assert (befehl in html) == (andere == art), (art, befehl)
    if art == "manuell":
        assert "das Relay neu starten" in html and 'const NEUSTART = "";' in html


def test_neustart_befehle_kommen_aus_einer_quelle():
    """Kein Template (und kein Backup-README) schreibt einen Neustart-Befehl selbst hin — sonst
    fehlt beim nächsten Mal wieder eine Betriebsart."""
    import aktualisierung
    assert set(aktualisierung.NEUSTART_BEFEHL) == set(aktualisierung.BETRIEBSARTEN) - {"manuell"}
    for f in (WURZEL / "app" / "webui" / "templates").glob("*.html"):
        text = f.read_text(encoding="utf-8")
        for befehl in aktualisierung.NEUSTART_BEFEHL.values():
            assert befehl not in text, f"{f.name}: '{befehl}' fest im Template"
        assert not re.search(r"Restart-Service|systemctl restart|compose restart", text), f.name


def test_backup_readme_nennt_alle_betriebsarten():
    """Das Archiv geht auf ein beliebiges Zielsystem: alle drei Befehle."""
    import aktualisierung
    quelle = (WURZEL / "app" / "backup_manager.py").read_text(encoding="utf-8")
    for art in aktualisierung.NEUSTART_BEFEHL:
        assert f"_neustart('{art}')" in quelle, art


@pytest.mark.parametrize("windows", [True, False])
def test_certbot_hinweis_apt_nicht_unter_windows(seite, monkeypatch, windows):
    """Echte Einstellungsseite; nur „windows“ im LE-Zustand vorgegeben, certbot fehlt."""
    import le_certbot
    import webui.routen.einstellungen as e
    monkeypatch.setattr(le_certbot, "verfuegbar", lambda: False)
    echt = e._le_zustand
    monkeypatch.setattr(e, "_le_zustand", lambda: {**echt(), "windows": windows})
    html = seite.get("/einstellungen").text
    assert 'id="le-ohne-certbot"' in html
    assert ("apt install certbot" in html) is (not windows)
