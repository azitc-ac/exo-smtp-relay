"""Automatische Sicherung im Relay: Einschalten über die Oberfläche, Takt, Störung, Wiederherstellen der verschlüsselten Datei."""
import json

import pytest
from test_backup import client, relay  # noqa: F401

import backup_manager as bm
import relay_sicherung as rs
import sicherung
import sicherung_ziele

KENNWORT = "ein langes Kennwort"


@pytest.fixture
def an(client, monkeypatch, tmp_path):  # noqa: F811
    arbeit, frei = tmp_path / "arbeit", tmp_path / "frei"
    arbeit.mkdir(), frei.mkdir()
    monkeypatch.setattr(rs, "_arbeit", lambda: arbeit)
    monkeypatch.setattr(rs.config, "DATA_DIR", str(bm.DATA_DIR))
    monkeypatch.setattr(sicherung_ziele.Ordner, "pruefen", lambda self: self.ordner.mkdir(parents=True, exist_ok=True))
    r = client.post("/api/sicherung/einschalten", json={"ziel": "ordner", "ordner": str(frei), "uhrzeit": "03:15", "kennwort": KENNWORT})
    assert r.status_code == 200, r.text
    return client, r.json(), frei


def _dateien(frei):
    return sorted(p for p in frei.rglob("*.sicherung"))


def test_einschalten_sichert_gleich_und_verraet_nichts(an):
    client, stand, frei = an                                    # noqa: F811
    assert stand["lage"] == "ok" and stand["uhrzeit"] == "03:15" and len(_dateien(frei)) == 1
    assert KENNWORT not in json.dumps(stand) and KENNWORT not in client.get("/backup").text
    assert _dateien(frei)[0].read_bytes().startswith(sicherung.MAGIE)
    assert client.post("/api/sicherung/jetzt").status_code == 200
    assert len({p.name.rsplit("-", 2)[0] for p in _dateien(frei)}) == 1, "der Gerätename bleibt derselbe"


def test_zustand_steht_in_keinem_backup_und_kommt_nicht_zurueck(an):
    import io
    import zipfile
    assert not [p for p in bm.DATA_DIR.rglob("*") if p.is_file() and b"langes Kenn" in p.read_bytes()], "nirgends im Klartext"
    namen = zipfile.ZipFile(io.BytesIO(bm.create_backup()[0])).namelist()
    assert not [n for n in namen if "sicherung" in n or "geheim" in n] and "data/settings.json" in namen


def test_probe_und_wiederherstellen_brauchen_das_kennwort(an):
    client, _, frei = an                                        # noqa: F811
    assert client.post("/api/sicherung/probe", json={"kennwort": "falsch falsch falsch"}).status_code == 400
    assert client.post("/api/sicherung/probe", json={"kennwort": KENNWORT}).status_code == 200
    datei = {"file": ("s.sicherung", _dateien(frei)[0].read_bytes())}
    for wort in ("", "falsch falsch falsch"):
        d = client.post("/api/backup/inspect", files=datei, data={"passwort": wort}).json()
        assert d["passwort_noetig"] and not d["ok"]
    assert client.post("/api/backup/inspect", files=datei, data={"passwort": KENNWORT}).json()["ok"]
    assert client.post("/api/backup/restore", files=datei, data={"passwort": KENNWORT}).json()["ok"]


def test_stoerung_erst_wenn_etwas_zu_tun_ist(an, monkeypatch):
    import stoermeldung
    _, _, frei = an
    assert rs.stoerung() is None and "sicherung" not in stoermeldung.aktuelle()
    monkeypatch.setattr(rs, "stand", lambda: {"ein": True, "lage": "ueberfaellig", "fehler": {}, "verschwunden": {}})
    assert "älter als zwei Tage" in stoermeldung.aktuelle()["sicherung"]["text"]
    monkeypatch.setattr(rs, "stand", lambda: {"ein": True, "lage": "ok", "fehler": {}, "verschwunden": {"namen": ["a"]}})
    assert "fehlt eine Sicherung" in stoermeldung.aktuelle()["sicherung"]["text"]


def test_ohne_einrichtung_tut_der_takt_nichts(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rs.config, "DATA_DIR", str(bm.DATA_DIR))
    monkeypatch.setattr(sicherung, "lauf", lambda *a: pytest.fail("kein Lauf ohne Einrichtung"))
    rs.takt()
    assert rs.stoerung() is None and client.get("/api/sicherung/stand").json()["ein"] is False


def test_api_nur_fuer_angemeldete(client):                      # noqa: F811
    client.cookies.clear()
    assert client.post("/api/sicherung/ausschalten", follow_redirects=False).status_code in (302, 303, 307, 401, 403)


def test_azure_erneuern_einmal_am_tag_fehler_bleibt_sichtbar(client, monkeypatch):  # noqa: F811
    import datetime as dt
    import azure_sicherung
    monkeypatch.setattr(sicherung_ziele, "AZURE_FREI", True)
    bald = (dt.date.today() + dt.timedelta(days=5)).isoformat()
    ablage = {}                                                 # nicht in den echten Geheimspeicher: der gilt für alle Tests
    monkeypatch.setattr(rs, "laden", lambda: json.loads(ablage.get("d", "{}")))
    monkeypatch.setattr(rs, "speichern", lambda d: ablage.update(d=json.dumps(d)))
    rs.speichern({"ziel": "azure", "ein": True, "kennwort": KENNWORT, "azure": {"konto": "k", "zertifikat": "PEM", "bis": bald}})
    rufe = []

    def scheitert(a, heute):
        rufe.append(heute)
        raise azure_sicherung.Fehler("Microsoft lehnt ab")
    monkeypatch.setattr(azure_sicherung, "erneuern", scheitert)
    rs.azure_erneuern()
    rs.azure_erneuern()                                         # derselbe Tag: kein zweiter Versuch
    assert len(rufe) == 1 and rs.laden()["azure"]["erneuern_fehler"] == "Microsoft lehnt ab"
    monkeypatch.setattr(rs, "stand", lambda: {"ziel": "azure", "ein": True, "lage": "ok", "verschwunden": {}, "fehler": {}})
    titel, text = rs.stoerung()
    assert "Microsoft lehnt ab" in text and "läuft am" in text
    monkeypatch.setattr(azure_sicherung, "erneuern", lambda a, heute: {**a, "bis": "2099-01-01"})
    rs.azure_erneuern(dt.date.today() + dt.timedelta(days=1))
    assert rs.laden()["azure"]["bis"] == "2099-01-01" and rs.stoerung() is None
