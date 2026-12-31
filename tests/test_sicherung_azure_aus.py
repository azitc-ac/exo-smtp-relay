"""Azure als Sicherungsziel ausgeblendet (sicherung_ziele.AZURE_FREI): nicht wählbar, nicht einrichtbar, und eine schon
eingerichtete Sicherung scheitert sichtbar statt still. Mit Schalter an ist alles wieder da."""
import json

import pytest
from test_backup import client, relay  # noqa: F401

import backup_manager as bm
import relay_sicherung as rs
import sicherung
import sicherung_ziele

KENNWORT = "ein langes Kennwort"
ROUTEN = [("post", "anmelden"), ("post", "einloesen"), ("post", "anlegen"), ("get", "stand"), ("post", "rechte")]


@pytest.fixture
def ablage(monkeypatch, tmp_path):
    a = {}                                                      # nicht in den echten Geheimspeicher: der gilt für alle Tests
    monkeypatch.setattr(rs, "laden", lambda: json.loads(a.get("d", "{}")))
    monkeypatch.setattr(rs, "speichern", lambda d: a.update(d=json.dumps(d)))
    monkeypatch.setattr(rs.config, "DATA_DIR", str(bm.DATA_DIR))
    return a


def test_schalter_ist_aus():
    assert sicherung_ziele.AZURE_FREI is False


@pytest.mark.parametrize("frei", [False, True])
def test_auswahl_zeigt_azure_nur_mit_schalter(client, monkeypatch, frei):  # noqa: F811
    monkeypatch.setattr(sicherung_ziele, "AZURE_FREI", frei)
    seite = client.get("/backup")
    assert seite.status_code == 200 and 'id="sich-ziel"' in seite.text
    assert ('<option value="azure">' in seite.text) is frei
    assert ('id="sich-azure"' in seite.text) is frei


@pytest.mark.parametrize("frei", [False, True])
@pytest.mark.parametrize("art, pfad", ROUTEN)
def test_einrichtung_antwortet_404_nur_ohne_schalter(client, monkeypatch, frei, art, pfad):  # noqa: F811
    monkeypatch.setattr(sicherung_ziele, "AZURE_FREI", frei)
    import azure_sicherung
    for name in ("anmelden", "einloesen", "anlegen", "stand", "rechte_pruefen", "rechte"):
        if hasattr(azure_sicherung, name):
            monkeypatch.setattr(azure_sicherung, name, lambda *a, **k: {"ok": True})
    r = getattr(client, art)(f"/api/sicherung/azure/{pfad}", **({"json": {}} if art == "post" else {}))
    assert (r.status_code == 404) is not frei, (pfad, r.status_code, r.text[:200])


def test_einschalten_mit_ziel_azure_abgelehnt(client, ablage):  # noqa: F811
    rs.speichern({"geraet": "relay-test"})                       # sonst setzt laden() den Namen, das ist hier ersetzt
    r = client.post("/api/sicherung/einschalten", json={"ziel": "azure", "uhrzeit": "03:15", "kennwort": KENNWORT})
    assert r.status_code == 400 and "Azure steht als Ziel" in r.text
    assert not rs.laden().get("ein")


def test_eingerichtete_azure_sicherung_faellt_nicht_still_aus(ablage, monkeypatch):
    """Nichts wird gelöscht; der tägliche Lauf scheitert mit Grund, die Oberfläche und die Störung nennen ihn."""
    import azure_sicherung
    gerufen = []
    monkeypatch.setattr(azure_sicherung, "erneuern", lambda *a, **k: gerufen.append(1))
    rs.speichern({"ziel": "azure", "ein": True, "kennwort": KENNWORT, "uhrzeit": "00:00", "geraet": "relay-test",
                  "azure": {"konto": "k", "container": "sicherungen", "zertifikat": "PEM", "tage": 90}})
    assert sicherung.lauf(rs.anwendung()) == "gescheitert"
    assert rs.laden().get("azure", {}).get("konto") == "k", "die Einrichtung bleibt liegen"
    st = rs.stand()
    assert st["lage"] in ("gescheitert", "ueberfaellig") and "Azure steht als Ziel" in (st["fehler"].get("text") or "")
    titel, text = rs.stoerung()
    assert "Azure steht als Ziel" in text
    rs.azure_erneuern()
    assert gerufen == [], "ohne Schalter kein Aufruf bei Azure"
