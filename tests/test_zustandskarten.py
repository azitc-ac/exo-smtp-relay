"""Karten der Einstellungsseite, die einen Zustand ANDERER Karten zeigen, zeichnen nach jeder
erfolgreichen Schreibaktion neu — ohne Neuladen der Seite.

Sonst zeigt etwa Mail-Routing nach „Selbst zustellen“ und „Speichern“ weiter den alten Stand.

Abhängigkeiten in einstellungen.html:
  * Mail-Routing (Statuszeile)   ← Direktversand speichern, Hostname (Karte Relay)
  * Direktversand (Sperre, HELO, ob „Selbst zustellen“ wählbar) ← Hostname (Karte Relay)
  * Direktversand (Postfix-Zustand, Warnung zur Ausgangsadresse) ← eigene Aktionen, Speichern
  * DKIM zeigt nichts, was eine andere Karte ändert — bleibt draußen (Neuzeichnen löschte die
    Rückmeldung in der Zeile).
"""
import re
from pathlib import Path

import pytest

import direktversand

WURZEL = Path(__file__).resolve().parents[1]
VORLAGE = WURZEL / "app" / "webui" / "templates" / "einstellungen.html"
ZUSTANDSKARTEN = {"direktStatusLaden", "direktZustandLaden", "exoAnnahmeLaden", "routingLaden", "schalterZustandLaden"}


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    import config
    import exo_mailboxes
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"chefin@firma.at"})
    monkeypatch.setattr(direktversand, "status", lambda: {"erreichbar": True, "bericht": None})
    monkeypatch.setattr(direktversand, "port25_test", lambda: {"ok": True, "host": "mx.test", "antwort": "220"})
    monkeypatch.setattr(direktversand, "schreiben", lambda: None)
    # Die Seite rendert aus public_view() → get_all(), das den echten Speicher liest und nicht das
    # Wörterbuch dieser Fixture. Ohne diese Zeile hängt das Hostname-Feld von dem ab, was ein früherer
    # Test im Speicher hinterließ (in der vollen Suite: schon gefüllt, das Eintippen ändert nichts).
    import settings_store
    monkeypatch.setattr(settings_store, "get_all", lambda: {**settings_store.DEFAULTS, **einstellungen})
    einstellungen.update({"PUBLIC_HOSTNAME": "relay.firma.at", "DIREKT_ENABLED": False, "DIREKT_MODUS": "mx",
                          "DIREKT_AUSSEN_IP": "", "DIREKT_AUSSEN_IP_MESSUNG": {}, "DKIM_DOMAINS": {},
                          "EXTERN_ROUTE": "direkt", "DOMAIN_ROUTES": {}})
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


def test_zustandskarten_melden_sich_an():
    html = VORLAGE.read_text(encoding="utf-8")
    angemeldet = set(re.findall(r"^zustandsKarte\((\w+)\);", html, flags=re.M))
    assert angemeldet == ZUSTANDSKARTEN
    nur_beim_laden = set(re.findall(r"addEventListener\('DOMContentLoaded', (\w+)\)", html))
    assert not nur_beim_laden & ZUSTANDSKARTEN
    for name in ("postJSON", "sendJSON", "sendeFormular"):
        assert f"'{name}'" in html.split("const _zustandsKarten", 1)[1].split("</script>", 1)[0], name


def _browser(client):
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        anfrage = route.request
        r = client.request(anfrage.method, anfrage.url.replace("https://testserver", ""),
                           content=anfrage.post_data_buffer,
                           headers={"content-type": anfrage.headers.get("content-type", "")})
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    return sync_api, weiter


def test_direktversand_speichern_aendert_die_routing_statuszeile(client, lage):
    sync_api, weiter = _browser(client)
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen#direkt")
            seite.wait_for_function("document.querySelector('#direkt-status').textContent.startsWith('Direktversand ist aus')")
            assert "wirken erst" in seite.inner_text("#routing-stand")
            seite.check("#direkt-aktiv")
            seite.click("#direkt-btn")
            seite.wait_for_function("document.querySelector('#direkt-result').textContent.includes('gespeichert')")
            assert lage["DIREKT_ENABLED"] is True
            # Der Zustand steht oben in der Karte, in der geschaltet wurde — ohne Neuladen.
            seite.wait_for_function("document.querySelector('#direkt-status').textContent.startsWith('Direktversand läuft') && document.querySelector('#direkt-status').dataset.zustand === 'ok'",
                                    timeout=5000)
            seite.wait_for_function("document.querySelector('#routing-stand').textContent.includes('gelten, solange')",
                                    timeout=5000)
        finally:
            b.close()


def test_hostname_speichern_hebt_die_sperre_ohne_neuladen_auf(client, lage):
    lage["PUBLIC_HOSTNAME"] = ""
    lage["DIREKT_ENABLED"] = True                     # eingeschaltet, aber ohne Hostname gesperrt
    sync_api, weiter = _browser(client)
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen#direkt")
            seite.wait_for_function("document.querySelector('#direkt-status').textContent.includes('aber gesperrt')")
            assert seite.is_visible("#direkt-sperre") and seite.inner_text("#direkt-helo") == "—"
            seite.click('.nav-sub-tab[data-reiter="allgemein"]')      # der Hostname steht im Reiter Allgemein
            seite.fill("#PUBLIC_HOSTNAME", "relay.firma.at")
            seite.click("#relay-btn")
            seite.click('.nav-sub-tab[data-reiter="erweitert"]')        # zurück: die Karte hat sich ohne Neuladen aktualisiert
            seite.wait_for_function("document.querySelector('#direkt-status').textContent.startsWith('Direktversand läuft') && document.querySelector('#direkt-status').dataset.zustand === 'ok'",
                                    timeout=5000)
            assert lage["PUBLIC_HOSTNAME"] == "relay.firma.at"
            seite.wait_for_selector("#direkt-sperre", state="hidden")
            assert seite.inner_text("#direkt-helo") == "relay.firma.at"
        finally:
            b.close()


def test_api_zustand(client, lage):
    r = client.get("/api/direkt/zustand").json()
    assert r["ok"] and r["direkt"]["helo"] == "relay.firma.at" and r["direkt"]["sperre"] == ""
    assert "smarthost_passwort" not in r["direkt"] and "DIREKT_SMARTHOST_PW" not in str(r)


def test_relay_schalter_zeigt_seinen_stand_ohne_neuladen(client, lage, monkeypatch, tmp_path):
    import relay_hosts
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    relay_hosts.speichern("192.0.2.10")               # ein freigegebenes Gerät: Das Relay nimmt wirklich Post an
    lage.update({"SMTP_RELAY_ENABLED": True, "SMTP_QUELL_NETZE": ["192.0.2.0/24"]})
    sync_api, weiter = _browser(client)
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen#relay")
            assert seite.inner_text("#relay-stand").startswith("Relay nimmt Post an")
            assert seite.get_attribute("#relay-stand", "data-zustand") == "ok"
            seite.uncheck("#SMTP_RELAY_ENABLED")
            assert seite.get_attribute("#relay-stand", "data-zustand") == "ok", "zeigt den GESPEICHERTEN Stand, nicht das Kästchen"
            seite.click("#relay-btn")
            seite.wait_for_function("document.querySelector('#relay-stand').textContent.includes('ausgeschaltet')",
                                    timeout=5000)
            assert lage["SMTP_RELAY_ENABLED"] is False
        finally:
            b.close()


# ── Regel: Jeder Schalter zeigt sein Ergebnis in SEINER Karte ────────────────

def _karten(html: str) -> list[str]:
    return re.split(r'(?=<div class="settings-card")', html)[1:]


def schalter_ohne_statuszeile(html: str) -> list[str]:
    """Kästchen ohne Einordnung (data-schalter oder data-option) und Schalter ohne Statuszeile
    (data-statuszeile="<id>") in derselben Karte."""
    fehler = []
    for karte in _karten(html):
        for tag in re.findall(r'<input[^>]*type="checkbox"[^>]*>', karte):
            kennung = re.search(r'id="([\w-]+)"', tag)
            kennung = kennung.group(1) if kennung else "?"
            if "data-option" in tag:
                continue                         # Wahl für EINE Aktion (z. B. Staging), kein Zustand
            if "data-schalter" not in tag:
                fehler.append(f"{kennung}: weder data-schalter noch data-option")
            elif f'data-statuszeile="{kennung}"' not in karte:
                fehler.append(f"{kennung}: keine Statuszeile in seiner Karte")
    return fehler


def test_jeder_schalter_hat_eine_statuszeile_in_seiner_karte(client):
    html = client.get("/einstellungen").text
    assert len(re.findall(r'type="checkbox"[^>]*data-schalter', html)) >= 4
    assert schalter_ohne_statuszeile(html) == []


@pytest.mark.parametrize("weg", ['data-statuszeile="direkt-aktiv"', "data-schalter"])
def test_gegenprobe_regel(client, weg):
    html = client.get("/einstellungen").text
    assert weg in html
    kaputt = html.replace(weg, "", 1)
    assert schalter_ohne_statuszeile(kaputt), weg


def test_seite_rendert_aus_der_fixture_nicht_aus_dem_echten_speicher(client, lage, monkeypatch):
    """Gegenprobe zur Isolation: Hinterließ ein früherer Test einen Hostnamen im echten Speicher,
    zeigt die Seite trotzdem den Wert der Fixture (leer) — sonst ändert Eintippen im Browser-Test nichts."""
    import settings_store
    settings_store.get_all()
    monkeypatch.setitem(settings_store._data, "PUBLIC_HOSTNAME", "hinterlassen.example")
    lage["PUBLIC_HOSTNAME"] = ""
    seite = client.get("/einstellungen").text
    assert re.search(r'id="PUBLIC_HOSTNAME" value=""', seite), "Seite zeigt den echten Speicher"
