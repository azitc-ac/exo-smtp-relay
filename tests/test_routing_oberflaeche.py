"""Mail-Routing in der Oberfläche (Einstellungen → Mail-Routing, /api/routing/*).

Rot, sobald
  * die Karte eine Einstellung des Kerns nicht anbietet oder /api/einstellungen sie annimmt,
  * eine über die Karte gesetzte Regel die Aufteilung nicht wirklich ändert,
  * ein anderes Ziel als `exo`/`direkt` angenommen wird,
  * eine eigene Domäne des Tenants auf `direkt` gesetzt werden kann,
  * Karte oder Schnittstelle außerhalb von Docker benutzbar sind,
  * Direktversand, DKIM und Mail-Routing in Oberfläche oder README nicht als Vorschau gekennzeichnet sind.
"""
import re
from pathlib import Path

import pytest

import direktweg
import routing_kern

WURZEL = Path(__file__).resolve().parents[1]


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    import config
    import exo_mailboxes
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"chefin@firma.at"})
    einstellungen.update({"DIREKT_ENABLED": True, "DKIM_DOMAINS": {}})
    return einstellungen


@pytest.fixture
def client(lage):
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        yield TestClient(app, base_url="https://testserver")
    finally:
        app.dependency_overrides.pop(_check_auth, None)


def _karte(html: str, kennung: str) -> str:
    return html.split(f'id="{kennung}"', 1)[1].split("<!-- ──", 1)[0]


# ── Jede Einstellung des Kerns hat genau einen Punkt in der Karte ────────────

def test_karte_bietet_genau_die_einstellungen_des_kerns(client):
    karte = _karte(client.get("/einstellungen").text, "routing")
    assert set(re.findall(r'data-einstellung="(\w+)"', karte)) == set(direktweg.ROUTING_SCHLUESSEL)


@pytest.mark.parametrize("schluessel,wert", [("EXTERN_ROUTE", "exo"), ("DOMAIN_ROUTES", {"example.net": "exo"})])
def test_allgemeiner_speicherweg_bleibt_gesperrt(client, lage, schluessel, wert):
    vorher = lage[schluessel]
    r = client.post("/api/einstellungen", json={schluessel: wert})
    assert r.status_code == 400 and "eigenen Abschnitt" in r.json()["error"]
    assert lage[schluessel] == vorher


# ── Externe Empfänger ─────────────────────────────────────────────────────────

def test_extern_umschalten_wirkt_auf_die_aufteilung(client, lage):
    empf = ["kunde@example.net", "chefin@firma.at"]
    assert client.get("/api/routing").json()["extern"] == "direkt"     # ab Werk
    assert direktweg.aufteilen(empf) == (["kunde@example.net"], ["chefin@firma.at"])

    r = client.post("/api/routing/extern", json={"ziel": "exo"}).json()
    assert r["ok"] and r["extern"] == "exo" and lage["EXTERN_ROUTE"] == ""
    assert direktweg.aufteilen(empf) == ([], empf)

    r = client.post("/api/routing/extern", json={"ziel": "direkt"}).json()
    assert r["extern"] == "direkt" and lage["EXTERN_ROUTE"] == "direkt"
    assert direktweg.aufteilen(empf) == (["kunde@example.net"], ["chefin@firma.at"])


@pytest.mark.parametrize("ziel", ["onprem", "", "smarthost"])
def test_extern_nur_exo_oder_direkt(client, lage, ziel):
    r = client.post("/api/routing/extern", json={"ziel": ziel})
    assert r.status_code == 400 and lage["EXTERN_ROUTE"] == "direkt"


# ── Ausnahmen nach Domäne ─────────────────────────────────────────────────────

def test_ausnahme_exo_gilt_vor_der_externregel_und_laesst_sich_entfernen(client, lage):
    empf = ["kunde@example.net", "b@contoso.com"]
    r = client.post("/api/routing/route", json={"domain": "Example.NET", "ziel": "exo"}).json()
    assert r["ok"] and r["routen"] == [{"domain": "example.net", "ziel": "exo"}]
    assert direktweg.aufteilen(empf) == (["b@contoso.com"], ["kunde@example.net"])

    r = client.post("/api/routing/route", json={"domain": "example.net", "ziel": ""}).json()
    assert r["ok"] and r["routen"] == [] and lage["DOMAIN_ROUTES"] == {}
    assert direktweg.aufteilen(empf) == (empf, [])


def test_ausnahme_direkt_gilt_auch_wenn_extern_ueber_exchange(client, lage):
    client.post("/api/routing/extern", json={"ziel": "exo"})
    client.post("/api/routing/route", json={"domain": "contoso.com", "ziel": "direkt"})
    assert direktweg.aufteilen(["kunde@example.net", "b@contoso.com"]) == (["b@contoso.com"], ["kunde@example.net"])


def test_eigene_domaene_nie_direkt(client, lage):
    for d in ("firma.at", "firma.onmicrosoft.com"):
        r = client.post("/api/routing/route", json={"domain": d, "ziel": "direkt"})
        assert r.status_code == 400 and "Tenant" in r.json()["error"], d
    assert lage["DOMAIN_ROUTES"] == {}
    assert client.post("/api/routing/route", json={"domain": "firma.at", "ziel": "exo"}).json()["ok"]


@pytest.mark.parametrize("domain,ziel", [("example.net", "onprem"), ("ohnepunkt", "exo"), ("", "exo")])
def test_ungueltige_ausnahme_abgewiesen(client, lage, domain, ziel):
    r = client.post("/api/routing/route", json={"domain": domain, "ziel": ziel})
    assert r.status_code == 400 and lage["DOMAIN_ROUTES"] == {}


# ── Nur Docker ────────────────────────────────────────────────────────────────

def test_ausserhalb_von_docker_gesperrt(client, lage, monkeypatch):
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    for methode, pfad, daten in [("get", "/api/routing", None),
                                 ("post", "/api/routing/extern", {"ziel": "exo"}),
                                 ("post", "/api/routing/route", {"domain": "example.net", "ziel": "exo"})]:
        r = getattr(client, methode)(pfad, **({"json": daten} if daten else {}))
        assert r.status_code == 400 and "Docker" in r.json()["error"], pfad
    assert lage["EXTERN_ROUTE"] == "direkt" and lage["DOMAIN_ROUTES"] == {}
    karte = _karte(client.get("/einstellungen").text, "routing")
    assert re.search(r'<fieldset id="routing-felder"[^>]*\bdisabled\b', karte)


# ── Vorschau-Kennzeichnung ────────────────────────────────────────────────────

def test_direktversand_als_vorschau_gekennzeichnet(client):
    html = client.get("/einstellungen").text
    for kennung in ("direkt", "routing", "dkim"):
        kopf = _karte(html, kennung).split("</h2>", 1)[0]
        assert 'class="vorschau"' in kopf and "PREVIEW" in kopf, kennung
    readme = (WURZEL / "README.md").read_text(encoding="utf-8")
    absatz = readme.split("**Direktversand, Mail-Routing und DKIM", 1)[1].split("\n\n", 1)[0]
    assert "Vorschau" in absatz


# ── Im Browser ────────────────────────────────────────────────────────────────

def test_karte_im_browser(client, lage):
    """Externregel umschalten, Ausnahme anlegen, eigene Domäne abgewiesen, Ausnahme entfernen."""
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        anfrage = route.request
        r = client.request(anfrage.method, anfrage.url.replace("https://testserver", ""),
                           content=anfrage.post_data_buffer,
                           headers={"content-type": anfrage.headers.get("content-type", "")})
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen#routing")
            seite.wait_for_function("document.querySelector('#routing-body').textContent.includes('Keine Ausnahmen')")
            assert "gelten, solange der Direktversand läuft" in seite.inner_text("#routing-stand")
            assert seite.get_attribute("#routing-stand a", "href") == "#direkt"
            assert seite.input_value("#routing-extern") == "direkt"

            seite.select_option("#routing-extern", "exo")
            seite.click("#routing-extern-btn")
            seite.wait_for_function("document.querySelector('#routing-result').textContent.includes('gespeichert')")
            assert lage["EXTERN_ROUTE"] == ""

            seite.fill("#routing-domain", "example.net")
            seite.select_option("#routing-ziel", "direkt")
            seite.click("#routing-hinzu-btn")
            zeile = '#routing-body tr[data-domain="example.net"]'
            seite.wait_for_selector(zeile + ' [data-weg="direkt"]')
            assert lage["DOMAIN_ROUTES"] == {"example.net": "direkt"}
            assert seite.input_value("#routing-domain") == ""

            seite.fill("#routing-domain", "firma.at")
            seite.select_option("#routing-ziel", "direkt")
            seite.click("#routing-hinzu-btn")
            seite.wait_for_function("document.querySelector('#routing-result').textContent.includes('Tenant')")
            assert "firma.at" not in lage["DOMAIN_ROUTES"]

            seite.click(zeile + ' button:has-text("Entfernen")')
            seite.wait_for_function("document.querySelector('#routing-body').textContent.includes('Keine Ausnahmen')")
            assert lage["DOMAIN_ROUTES"] == {}
            assert routing_kern.extern_ziel() == ""
        finally:
            b.close()
