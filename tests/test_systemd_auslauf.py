"""Die Betriebsart „Linux (systemd)“ läuft aus: Wer sie betreibt, sieht auf jeder Seite ein Band mit dem
Weg zum Umstieg auf Docker; unter Docker und Windows erscheint nichts davon. Die Anleitung steht dauerhaft
in der README, und die Adresse im Band muss auf genau diese Überschrift zeigen."""
import os
import re

import pytest

from conftest import WURZEL

ANKER = "umstieg-von-systemd-auf-docker"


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


@pytest.mark.parametrize("art,erwartet", [("systemd", True), ("docker", False), ("windows", False), ("manuell", False)])
def test_nur_unter_systemd_gibt_es_die_umstiegsadresse(monkeypatch, art, erwartet):
    import aktualisierung
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    assert bool(aktualisierung.systemd_auslauf()) is erwartet
    assert bool(aktualisierung.zustand()["umstieg"]) is erwartet
    if erwartet:
        assert aktualisierung.systemd_auslauf().endswith("#" + ANKER)


@pytest.mark.parametrize("art,erwartet", [("systemd", True), ("docker", False), ("windows", False)])
def test_band_auf_jeder_seite_nur_unter_systemd(seite, monkeypatch, art, erwartet):
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: art)
    for pfad in ("/", "/relay", "/aktualisierung"):
        html = seite.get(pfad).text
        assert ('id="systemd-banner"' in html) is erwartet, (art, pfad)
        if erwartet:
            assert "Linux (systemd) wird eingestellt" in html and "#" + ANKER in html


def test_aktualisierungsseite_nennt_die_betriebsart_mit_umstieg(seite, monkeypatch):
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: "systemd")
    html = seite.get("/aktualisierung").text
    assert "Linux (systemd) — wird eingestellt" in html and 'id="umstieg-hinweis"' in html
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: "docker")
    html = seite.get("/aktualisierung").text
    assert "wird eingestellt" not in html and 'id="umstieg-hinweis"' not in html


def test_anmeldeseite_zeigt_das_band_nicht(seite, monkeypatch):
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: "systemd")
    from webui import deps
    from types import SimpleNamespace
    html = deps.templates.env.get_template("base.html").render(
        request=SimpleNamespace(url=SimpleNamespace(path="/login")), active="login")
    assert "systemd-banner" not in html


def _anker(ueberschrift: str) -> str:
    """GitHub-Anker einer Überschrift (Kleinschrift, Leerzeichen → Bindestrich, nur Buchstaben/Ziffern/Bindestrich)."""
    return re.sub(r"[^\w\- ]", "", ueberschrift.strip().lower()).replace(" ", "-")


def test_die_adresse_im_band_zeigt_auf_eine_vorhandene_ueberschrift_der_readme():
    import aktualisierung
    readme = (WURZEL / "README.md").read_text("utf-8")
    anker = aktualisierung.UMSTIEG_SYSTEMD_ANKER.rsplit("#", 1)[1]
    ueberschriften = {_anker(m.group(1)) for m in re.finditer(r"^#{1,6} (.+)$", readme, re.M)}
    assert anker in ueberschriften, "die README braucht die Überschrift, auf die das Band zeigt"
    # Die Anleitung selbst: Dienst anhalten, Daten mit Rechten kopieren, Docker starten.
    teil = readme.split("### Umstieg von systemd auf Docker", 1)[1].split("\n### ", 1)[0]
    assert "systemctl disable --now" in teil and "cp -a /opt/exo-smtp-relay/data/." in teil
    assert "docker compose pull && docker compose up -d" in teil
    # Jeder Verweis der Anleitung auf einen Abschnitt zeigt auf eine vorhandene Überschrift.
    for ziel in re.findall(r"\]\(#([^)]+)\)", teil):
        assert ziel in ueberschriften, ziel


def test_gegenprobe_ohne_readme_abschnitt_faellt_auf(monkeypatch):
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "UMSTIEG_SYSTEMD_ANKER", "https://x.example#gibt-es-nicht")
    readme = (WURZEL / "README.md").read_text("utf-8")
    ueberschriften = {_anker(m.group(1)) for m in re.finditer(r"^#{1,6} (.+)$", readme, re.M)}
    assert aktualisierung.UMSTIEG_SYSTEMD_ANKER.rsplit("#", 1)[1] not in ueberschriften


def test_die_testumgebung_gilt_nicht_als_systemd_dienst(monkeypatch):
    """Ein Runner, der unter systemd läuft, gibt seinen Prozessen die INVOCATION_ID mit. Die Tests
    räumen sie ab (conftest) — sonst gälte jeder Lauf dort als systemd und zeigte das Band."""
    import os
    import aktualisierung
    assert "INVOCATION_ID" not in os.environ
    monkeypatch.delenv("RELAY_BETRIEBSART", raising=False)
    monkeypatch.setattr(aktualisierung.sys, "platform", "linux")      # auf jedem System dieselbe Prüfung
    echt = aktualisierung.Path.exists
    # Nur „/.dockerenv“ gibt es nicht; alles andere bleibt wie es ist (auch unter Windows, wo str(Path)
    # Rückstriche hat — deshalb as_posix).
    monkeypatch.setattr(aktualisierung.Path, "exists",
                        lambda self: False if self.as_posix() == "/.dockerenv" else echt(self))
    assert aktualisierung.betriebsart() != "systemd"
    assert aktualisierung.betriebsart() == "manuell"
    # Gegenprobe: mit der Kennung eines Dienstes wäre es systemd (so sah CI aus)
    monkeypatch.setenv("INVOCATION_ID", "abc")
    assert aktualisierung.betriebsart() == "systemd"


@pytest.mark.skipif(os.name != "nt", reason="die Erkennung unter Windows")
def test_windows_ohne_ausdrueckliche_betriebsart_ist_weder_docker_noch_systemd(monkeypatch):
    """Belegt für Windows: ohne RELAY_BETRIEBSART (der Dienst-Wrapper setzt sie sonst) gibt es hier
    weder /.dockerenv noch zählt die INVOCATION_ID — die Erkennung liefert „manuell“, nie „docker“."""
    import aktualisierung
    monkeypatch.delenv("RELAY_BETRIEBSART", raising=False)
    monkeypatch.setenv("INVOCATION_ID", "abc")
    assert aktualisierung.betriebsart() == "manuell"
