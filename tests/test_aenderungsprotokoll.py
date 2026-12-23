"""Änderungsprotokoll: Jeder schreibende Endpunkt steht darin oder nennt einen Grund, Geheimes nie, und ein
eingespieltes Backup dreht es nicht zurück. Kern und Weblogik sind mit dem Gateway gemeinsam."""
import inspect
import re
import sqlite3

import pytest
from starlette.testclient import TestClient

import aenderungen_routen as ar
import aenderungsprotokoll as ap
import relay_hosts
import settings_store
import sitzung

PROBE = "GeheimesProbewort4711"


@pytest.fixture
def web(tmp_path, monkeypatch):
    from webui import deps
    from webui.app import app
    for name, wert in (("_datei", None), ("_offen_fuer", ""), ("_luecke", {"anzahl": 0, "seit": ""}), ("_buendel", {})):
        monkeypatch.setattr(ap, name, wert)
    monkeypatch.setattr(settings_store, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(settings_store, "_data", {})
    monkeypatch.setattr(settings_store._protokoll_stand, "_stand", None)
    monkeypatch.setattr(deps, "_vorgabe_kennwort_sperre", lambda r, u: None)
    ap._jetzt.set(None)
    settings_store.init()
    c = TestClient(app, raise_server_exceptions=False, headers={"origin": "http://testserver"})
    c.cookies.set(sitzung.SESSION_COOKIE, sitzung.create_session_cookie("admin"))
    ap.einrichten(tmp_path / "aenderungen.db")
    yield c, lambda **k: ap.lesen(anzahl=5000, **k)["zeilen"]
    ap._jetzt.set(None)


def _schreibende() -> dict:
    from webui.app import ROUTENMODULE
    return {f"{m} {r.path}": r.endpoint for modul in ROUTENMODULE for r in modul.router.routes
            for m in getattr(r, "methods", None) or () if m not in ("GET", "HEAD", "OPTIONS")}


def test_jeder_schreibende_endpunkt_steht_im_protokoll_oder_nennt_einen_grund():
    routen = _schreibende()
    assert len(routen) > 50, "Suche findet die Routen nicht mehr"
    assert sorted(set(routen) - set(ar.ROUTEN)) == [], "neue Route: in aenderungen_routen.ROUTEN eintragen"
    assert sorted(set(ar.ROUTEN) - set(routen)) == [], "Eintrag ohne Route"
    for k, e in ar.ROUTEN.items():
        assert isinstance(e, ar.R) and e.satz or isinstance(e, str) and len(e) > 10, k
        for f in e.felder if isinstance(e, ar.R) else ():
            assert re.search(rf"[\"']{f}[\"']", inspect.getsource(routen[k])), f"{k}: Feld {f} kommt in der Route nicht vor"
            assert not ap._GEHEIM.search(f), f"{k}: {f}"


def test_einstellung_mit_konto_alt_und_neu(web):
    c, zeilen = web
    assert c.post("/api/einstellungen", json={"LOG_LEVEL": "WARNING"}).status_code == 200
    e, = [z for z in zeilen() if z["was"] == "LOG_LEVEL"]
    assert (e["wer"], e["ip"], e["alt"], e["neu"]) == ("admin", "testclient", "INFO", "WARNING")


def test_kein_geheimnis_im_protokoll(web, tmp_path):
    _, zeilen = web
    geheime = settings_store.SECRET_KEYS & set(settings_store.DEFAULTS)
    settings_store.update({k: PROBE for k in geheime})
    settings_store.update({k: PROBE + "2" for k in geheime})
    assert {z["was"] for z in zeilen()} == geheime and all(z["geheim"] for z in zeilen())
    con = sqlite3.connect(tmp_path / "aenderungen.db")
    alles = str(con.execute("SELECT * FROM aenderung").fetchall())
    con.close()
    assert PROBE not in alles


def test_geraet_mit_altem_und_neuem_wert(web, monkeypatch):
    import smtp_acl
    c, zeilen = web
    stand = {}
    monkeypatch.setattr(relay_hosts, "host", lambda ip: dict(stand[ip]) if ip in stand else None)
    monkeypatch.setattr(relay_hosts, "speichern", lambda ip, **f: stand.setdefault(ip, {}).update(f) or True)
    monkeypatch.setattr(relay_hosts, "vergiss_abweisung", lambda ip: None)
    monkeypatch.setattr(smtp_acl, "ergaenzen", lambda n: [])
    c.post("/api/relay/geraet", json={"ip": "10.99.0.5", "kommentar": "Drucker", "extern": False})
    c.post("/api/relay/geraet", json={"ip": "10.99.0.5", "extern": True})
    e, = [z for z in zeilen() if z["feld"] == "extern"]
    assert (e["ziel"], e["alt"], e["neu"]) == ("10.99.0.5", "aus", "an")


def test_anmeldung_gelungen_und_abgewiesen(web, monkeypatch):
    from webui.routen import anmeldung
    c, zeilen = web
    c.cookies.clear()
    monkeypatch.setattr(anmeldung, "_check_password", lambda p: p == "richtig")
    for p in ("falsch", "falsch", "richtig"):
        c.post("/auth/local", json={"username": "admin", "password": p})
    was = [(z["was"], z["wer"], z["anzahl"]) for z in zeilen() if z["bereich"] == "Zugang"]
    assert was == [("Angemeldet", "admin", 1), ("Anmeldung abgewiesen", "", 2)]


def test_seite_und_csv_nur_angemeldet(web):
    c, _ = web
    ap.merke("Betrieb", "Backup erstellt")
    assert "Änderungen" in c.get("/log/aenderungen").text
    assert [z["was"] for z in c.get("/api/aenderungen").json()["zeilen"]] == ["Backup erstellt"]
    assert "Backup erstellt" in c.get("/api/aenderungen.csv").text
    assert c.get("/api/aenderungen", params={"von": "quatsch"}).status_code == 400
    c.cookies.clear()
    assert c.get("/api/aenderungen").status_code == 401 and c.get("/api/aenderungen.csv").status_code == 401


def test_eingespieltes_backup_ergaenzt_statt_zu_ersetzen(web, tmp_path, monkeypatch):
    import backup_manager
    daten = tmp_path / "data"
    daten.mkdir()
    monkeypatch.setattr(backup_manager, "DATA_DIR", daten)
    monkeypatch.setattr(settings_store, "init", lambda *a, **k: None)
    (daten / "settings.json").write_text("{}")
    ap.einrichten(daten / "aenderungen.db")
    ap.merke("Test", "vor dem Backup")
    sicherung = backup_manager.create_backup()
    sicherung = sicherung[0] if isinstance(sicherung, tuple) else sicherung
    ap.merke("Test", "nach dem Backup")
    r = backup_manager.restore_backup(sicherung)
    assert r["ok"] and not any("Änderungsprotokoll" in w for w in r["warnings"])
    assert [z["was"] for z in ap.lesen()["zeilen"]] == ["nach dem Backup", "vor dem Backup"]
    (daten / "aenderungen.db").unlink()                       # neues System, noch ohne Eintrag
    monkeypatch.setattr(ap, "_offen_fuer", "")
    r = backup_manager.restore_backup(sicherung)
    assert r["ok"] and not any("Änderungsprotokoll" in w for w in r["warnings"])
    assert [z["was"] for z in ap.lesen()["zeilen"]] == ["vor dem Backup"]
