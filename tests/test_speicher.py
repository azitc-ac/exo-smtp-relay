"""Plattenplatz-Zustand: Schwellen mit Attrappe für disk_usage (keine echte Platte)."""
from collections import namedtuple

import pytest

import speicher
from test_oberflaeche import client  # noqa: F401  (Fixture)

Nutzung = namedtuple("Nutzung", "total used free")
GB = 1024 ** 3


@pytest.mark.parametrize("frei,gesamt,erwartet", [
    (50 * GB, 100 * GB, "ok"),
    (15 * GB, 100 * GB, "ok"),             # genau 15 % ist noch ok
    (14 * GB, 100 * GB, "warnung"),
    (1.9 * GB, 10 * GB, "warnung"),        # unter 2 GB, obwohl 19 %
    (4 * GB, 100 * GB, "fehler"),          # unter 5 %
    (0.4 * GB, 4 * GB, "fehler"),          # unter 512 MB
    (0, 0, "ok"),                          # unbekannte Größe: keine Falschmeldung
])
def test_schwellen(frei, gesamt, erwartet):
    assert speicher.zustand(int(frei), int(gesamt)) == erwartet


def test_stand_mit_attrappe_und_text(tmp_path):
    r = speicher.stand(tmp_path, nutzung=lambda p: Nutzung(100 * GB, 90 * GB, 10 * GB))
    assert r["zustand"] == "warnung" and r["text"] == "10,0 GB frei von 100,0 GB (10 %)"
    log = tmp_path / "mta" / "log"
    log.mkdir(parents=True)
    (log / "postfix.log").write_bytes(b"x" * 1000)
    assert speicher.stand(tmp_path, nutzung=lambda p: Nutzung(100 * GB, 0, 100 * GB))["protokoll_bytes"] == 1000


def test_nicht_lesbar_ist_aus_nicht_ok(tmp_path):
    def kaputt(p):
        raise OSError("weg")
    r = speicher.stand(tmp_path, nutzung=kaputt)
    assert r["zustand"] == "aus" and r["frei"] == 0


def test_band_und_dashboard(client, monkeypatch):
    """Band nur bei knappem Platz (Gegenprobe: bei ok keins); das Dashboard liefert den Zustand immer."""
    from test_oberflaeche import _anmelden
    import settings_store
    knapp = {"zustand": "warnung", "text": "1,0 GB frei von 100,0 GB (1 %)", "frei": 1, "gesamt": 2,
             "anteil_frei": 0.01, "protokoll_bytes": 0}
    ok = dict(knapp, zustand="ok", text="50,0 GB frei von 100,0 GB (50 %)")
    from webui import deps
    monkeypatch.setitem(deps.templates.env.globals, "speicher_warnung", deps._speicher_warnung)
    _anmelden(client)
    monkeypatch.setattr(speicher, "stand", lambda *a, **k: knapp)
    html = client.get("/einstellungen").text
    assert 'id="speicher-banner"' in html and "Speicher wird knapp" in html and "1,0 GB frei" in html
    assert client.get("/api/dashboard").json()["speicher"]["zustand"] == "warnung"
    monkeypatch.setattr(speicher, "stand", lambda *a, **k: dict(knapp, zustand="fehler"))
    assert "Speicher fast voll" in client.get("/einstellungen").text
    monkeypatch.setattr(speicher, "stand", lambda *a, **k: ok)
    assert 'id="speicher-banner"' not in client.get("/einstellungen").text
    assert client.get("/api/dashboard").json()["speicher"]["zustand"] == "ok"
