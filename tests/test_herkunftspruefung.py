"""CSRF: Schreibende Anfragen an die Verwaltung nur von der eigenen Oberfläche."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def c():
    from webui.app import app
    with TestClient(app, base_url="https://gw.firma.example", follow_redirects=False) as c:
        c.headers.pop("origin", None)          # conftest setzt sie sonst wie ein Browser
        yield c


def _abgewiesen(r) -> bool:
    return r.status_code == 403 and "Herkunft" in r.text


@pytest.mark.parametrize("kopf", [{"Origin": "https://boese.example"}, {"Origin": "null"}, {"Origin": "NULL"},
                                  {"Referer": "https://boese.example/x"}, {"Origin": "https://gw.firma.example.boese.example"},
                                  {"Origin": "https://boese.example", "Referer": "https://gw.firma.example/"}])
def test_fremde_herkunft(c, kopf):
    assert _abgewiesen(c.post("/settings", headers=kopf, json={}))
    assert not _abgewiesen(c.get("/health", headers=kopf))              # lesen darf jeder


@pytest.mark.parametrize("kopf", [{"Origin": "https://gw.firma.example"}, {"Referer": "https://gw.firma.example/setup"}])
def test_eigene_oberflaeche(c, kopf):
    assert not _abgewiesen(c.post("/settings", headers=kopf, json={}))


def test_ohne_herkunft(c):
    """Mit Sitzung abgewiesen, ohne Sitzung (Skript mit Kennwort) erlaubt; „von anderer Seite“ immer abgewiesen."""
    assert not _abgewiesen(c.post("/settings", json={}))
    assert _abgewiesen(c.post("/settings", json={}, headers={"Sec-Fetch-Site": "cross-site"}))
    assert _abgewiesen(c.post("/settings", json={}, headers={"Sec-Fetch-Site": "same-site"}))
    c.cookies.set("relay_session", "x", domain="gw.firma.example")
    assert _abgewiesen(c.post("/settings", json={}))
    assert not _abgewiesen(c.post("/settings", json={}, headers={"Origin": "https://gw.firma.example"}))
    assert not _abgewiesen(c.get("/health"))


def test_protokollstrom_ohne_marke_in_der_adresse(c):
    from webui.app import app
    from webui.deps import _make_log_token, _require_admin
    assert c.get("/log/stream?token=" + _make_log_token()).status_code == 401, "nur der Keks zählt"
    app.dependency_overrides[_require_admin] = lambda: "admin"
    try:
        r = c.get("/log")
    finally:
        app.dependency_overrides.clear()
    keks = r.headers["set-cookie"]
    assert all(x in keks.lower() for x in ("log_strom=", "httponly", "secure", "samesite=strict", "path=/log/stream"))
    marke = keks.split("log_strom=")[1].split(";")[0]
    assert marke not in r.text and "new EventSource('/log/stream')" in r.text
