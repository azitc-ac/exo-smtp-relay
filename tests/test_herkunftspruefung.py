"""CSRF: Schreibende Anfragen an die Verwaltung nur von der eigenen Oberfläche."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def c():
    from webui.app import app
    with TestClient(app, base_url="https://gw.firma.example", follow_redirects=False) as c:
        yield c


def _abgewiesen(r) -> bool:
    return r.status_code == 403 and "Herkunft" in r.text


@pytest.mark.parametrize("kopf", [{"Origin": "https://boese.example"}, {"Origin": "null"}, {"Origin": "NULL"},
                                  {"Referer": "https://boese.example/x"}, {"Origin": "https://gw.firma.example.boese.example"},
                                  {"Origin": "https://boese.example", "Referer": "https://gw.firma.example/"}])
def test_fremde_herkunft(c, kopf):
    assert _abgewiesen(c.post("/settings", headers=kopf, json={}))
    assert not _abgewiesen(c.get("/health", headers=kopf))              # lesen darf jeder


@pytest.mark.parametrize("kopf", [{"Origin": "https://gw.firma.example"}, {"Referer": "https://gw.firma.example/setup"}, {}])
def test_eigene_oberflaeche(c, kopf):
    assert not _abgewiesen(c.post("/settings", headers=kopf, json={}))
