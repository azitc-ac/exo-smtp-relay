"""Erstes Zertifikat → das Relay startet selbst neu und läuft danach über HTTPS (Vorbild Gateway
main._schedule_self_restart).

Die Oberfläche soll nach Let's Encrypt / PFX nicht auf HTTP bleiben, bis jemand im Band „Neustart
nötig“ klickt. Deshalb EIN Weg (tls_umschalten über die Wache in main), gleich für HTTP-01, DNS-01
und PFX; die Seite wechselt geprüft auf die neue Adresse (tlsWechseln in base.html). Das Band
bleibt für: anderer Name bei laufendem HTTPS, von Hand gestartet.

Die Wache-Tests sichern, dass `tls_umschalten.pruefen()` in der Wache läuft (auch im HTTP-Fall);
die Routen- und Browser-Tests sichern, dass ein neues Zertifikat wirklich zum Wechsel führt.
"""
import re
import sys
import time
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import zert_hilfe  # noqa: E402
from test_oberflaeche import client, _anmelden  # noqa: E402,F401


@pytest.fixture
def ohne_tls_gestartet(monkeypatch):
    import tls_stand
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    tls_stand.merken_beim_start(False)
    return tls_stand


def _pruefen():
    import tls_umschalten
    beendet = []
    ausgeloest = tls_umschalten.pruefen(beenden=beendet.append, warten=lambda s: None)
    return ausgeloest, beendet


# ── Bedingung ────────────────────────────────────────────────────────────────

def test_erstes_zertifikat_startet_neu_mit_code_3(client, ohne_tls_gestartet):
    assert _pruefen() == (False, []), "ohne Zertifikat nichts"
    zert_hilfe.ablegen("relay.firma.de")
    assert _pruefen() == (True, [3]), "Code 3: Wrapper, systemd (on-failure) und Docker starten neu"


@pytest.mark.parametrize("art", ["windows", "systemd", "docker"])
def test_gilt_in_jeder_betriebsart_mit_neustarter(client, ohne_tls_gestartet, monkeypatch, art):
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    zert_hilfe.ablegen("relay.firma.de")
    assert _pruefen() == (True, [3])


def test_von_hand_gestartet_kein_neustart_sondern_band(client, ohne_tls_gestartet, monkeypatch):
    monkeypatch.setenv("RELAY_BETRIEBSART", "manuell")
    zert_hilfe.ablegen("relay.firma.de")
    assert _pruefen() == (False, [])
    _anmelden(client)
    seite = client.get("/einstellungen").text
    assert "Neustart nötig" in seite and "Von Hand gestartet" in seite


def test_schon_https_anderer_name_kein_neustart_von_selbst(client, monkeypatch):
    import tls_stand
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    zert_hilfe.ablegen("alt.firma.de")
    tls_stand.merken_beim_start(True)
    zert_hilfe.ablegen("neu.firma.de")
    assert tls_stand.stand()["neustart_noetig"]
    assert _pruefen() == (False, []), "Namenswechsel bei laufendem HTTPS: angekündigt (Band), nicht still"


def test_nicht_gemerkt_keine_aussage(client, monkeypatch):
    """Werkzeuge/Tests außerhalb des Dienstes (tls_stand None) starten nie etwas neu."""
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    zert_hilfe.ablegen("relay.firma.de")
    assert _pruefen() == (False, [])


def test_schluessel_passt_nicht_wartet_statt_neustart(client, ohne_tls_gestartet):
    """Zwischen Zertifikat und Schlüssel (zwei Schreibvorgänge) — ein Neustart jetzt käme nicht
    mehr hoch (uvicorn lädt das Paar beim Start). Erst wenn beides passt."""
    import config
    zert_hilfe.ablegen("relay.firma.de")
    _c, fremd, _x, _y = zert_hilfe.erzeugen("relay.firma.de")
    Path(config.SMTP_TLS_KEY).write_bytes(fremd)
    assert _pruefen() == (False, [])
    zert_hilfe.ablegen("relay.firma.de")
    assert _pruefen() == (True, [3])


# ── Wache: ein Weg für alle Quellen ──────────────────────────────────────────

class _Halt(BaseException):
    pass


def test_wache_ohne_tls_fragt_tls_umschalten(monkeypatch):
    import main
    import tls_umschalten
    gefragt = []

    def schlaf(s):
        # Begrenzt: Ruft die Wache pruefen() nicht (Mutation), endete die Schleife sonst nie —
        # die Liste wüchse bis zum OOM-Killer.
        if len(gefragt) > 10:
            raise _Halt
        gefragt.append(("schlaf", s))
    monkeypatch.setattr(main.time, "sleep", schlaf)

    def pruefen():
        gefragt.append("pruefen")
        raise _Halt
    monkeypatch.setattr(tls_umschalten, "pruefen", pruefen)
    with pytest.raises(_Halt):
        main._webui_tls_wache(False)
    assert gefragt == [("schlaf", 3), "pruefen"]


def test_wache_ohne_tls_laeuft_auch_ohne_zertifikat_beim_start(monkeypatch, tmp_path):
    """Der Thread muss auch im HTTP-Fall gestartet werden, nicht nur mit TLS."""
    import config
    import main
    import uvicorn
    monkeypatch.setattr(config, "SMTP_TLS_CERT", str(tmp_path / "fehlt.pem"))
    monkeypatch.setattr(config, "SMTP_TLS_KEY", str(tmp_path / "fehlt.key"))
    gestartet = []

    class _T:
        def __init__(self, target=None, args=(), **kw):
            gestartet.append((target, args))

        def start(self):
            pass
    monkeypatch.setattr(main.threading, "Thread", _T)
    monkeypatch.setattr(uvicorn.Server, "run", lambda *a, **kw: None)
    main._run_webui()
    assert (main._webui_tls_wache, (False,)) in gestartet


def test_kein_ausstellungsweg_ruft_den_neustart_selbst():
    """Ein Weg: Routen melden nur `umschalten` (kommt), beenden tun sie nicht — sonst zwei Pfade,
    die auseinanderlaufen."""
    for datei in ("le_certbot.py", "tls_acme_dns.py", "tls_cert.py", "webui/routen/einrichtung.py"):
        text = (WURZEL / "app" / datei).read_text(encoding="utf-8")
        assert "tls_umschalten.pruefen" not in text and "os._exit" not in text, datei


# ── Routen sagen der Seite, wohin ────────────────────────────────────────────

def test_pfx_import_antwortet_mit_ziel(client, ohne_tls_gestartet):
    import config
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de"})
    r = client.post("/api/tls/import", files={"datei": ("x.pfx", zert_hilfe.pfx("relay.firma.de"))},
                    data={"passwort": "", "hostname": "relay.firma.de"})
    assert r.status_code == 200
    assert r.json()["umschalten"] == {"ziel": f"https://relay.firma.de:{config.WEBUI_PORT}/"}


def test_pfx_import_bei_laufendem_https_ohne_umschalten(client, monkeypatch):
    import tls_stand
    _anmelden(client)
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    zert_hilfe.ablegen("relay.firma.de")
    tls_stand.merken_beim_start(True)
    r = client.post("/api/tls/import", files={"datei": ("x.pfx", zert_hilfe.pfx("relay.firma.de"))},
                    data={"passwort": "", "hostname": "relay.firma.de"})
    assert r.status_code == 200 and r.json()["umschalten"] is None


def test_alle_installierenden_routen_melden_umschalten():
    quelle = (WURZEL / "app" / "webui" / "routen" / "einstellungen.py").read_text(encoding="utf-8")
    zeilen = [z for z in quelle.splitlines() if '"neustart_webui": True' in z]
    assert len(zeilen) == 4, zeilen            # PFX, HTTP-01, DNS-01 von Hand, DNS-01 über API
    assert all('"umschalten": _umschalten()' in z for z in zeilen), zeilen


def test_band_beim_ersten_zertifikat_ohne_knopf_wechselt_selbst(client, ohne_tls_gestartet):
    _anmelden(client)
    zert_hilfe.ablegen("relay.firma.de")
    seite = client.get("/einstellungen").text
    assert "Wechsel auf HTTPS" in seite and 'id="tls-neustart-btn"' not in seite
    assert "tlsWechseln(" in seite.split('id="tls-neustart-banner"', 1)[1].split("</div>", 1)[0]


# ── Browser: die Seite wechselt nach der Ausstellung von selbst ──────────────

ZIEL = "https://relay.firma.de:8443/"
BASIS = "http://testserver:8443"      # wie ein Dienst ohne Port-Zuordnung: innen = außen


def _im_browser(monkeypatch, antwort: dict, frist_s: float = 6.0,
                alter_dienst_weg: bool = True, basis: str = BASIS, ziel: str = ZIEL) -> tuple[str, int]:
    """/einstellungen laden, leFertig(box, antwort) wie nach Let's Encrypt aufrufen.
    `alter_dienst_weg`: /health der eigenen Adresse antwortet nicht mehr (der alte Prozess ist
    beendet) — erst dann darf die Seite auf das Ziel wechseln (wie im Gateway).
    `basis`: Adresse, unter der der Browser die Oberfläche aufruft (mit Port, wie von außen);
    `ziel`: wohin die Seite danach wechseln soll.
    Rückgabe: (URL am Ende, Zahl der Ladevorgänge von /einstellungen)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="http://testserver")
    zaehler = {"seite": 0, "ziel": 0}

    def weiter(route):
        url = route.request.url.replace(basis, "")
        if url.split("?")[0] == "/health" and alter_dienst_weg:
            route.abort()
            return
        if url.split("?")[0] == "/einstellungen":
            zaehler["seite"] += 1
        r = c.get(url)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    def am_ziel(route):
        zaehler["ziel"] += 1
        route.fulfill(status=200, body="<!doctype html><title>Ziel</title>", headers={"content-type": "text/html"})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page()
            seite.add_init_script("window.TLS_TEST = {erst: 200, takt: 100, danach: 300, frist: 60000};")
            seite.route(basis + "/**", weiter)
            seite.route(ziel + "**", am_ziel)
            seite.goto(basis + "/einstellungen")
            seite.evaluate("r => leFertig(document.getElementById('le-result'), r)", antwort)
            ende = time.time() + frist_s
            while time.time() < ende and not seite.url.startswith(ziel) and zaehler["seite"] < 2:
                seite.wait_for_timeout(100)
            url = seite.url
            b.close()
            return url, zaehler["seite"]
    finally:
        app.dependency_overrides.clear()


_ANTWORT = {"ok": True, "neustart_webui": True, "hostnames": ["relay.firma.de"], "not_after": "2027-03-01"}


def test_browser_wechselt_nach_erstem_zertifikat_auf_https(client, monkeypatch):
    url, _ = _im_browser(monkeypatch, {**_ANTWORT, "umschalten": {"ziel": ZIEL}})
    assert url == ZIEL + "einstellungen", url


def test_browser_wechselt_auf_den_port_aus_der_adressleiste(client, monkeypatch):
    """Docker: Der Dienst lauscht im Container auf 8080 und kennt nur diesen Port; außen ist er z. B.
    auf 8450 zugeordnet. Die Seite wechselt auf den Port, über den der Browser sie erreicht — nicht auf
    8080, wo auf dem Rechner etwas anderes laufen kann."""
    url, _ = _im_browser(monkeypatch, {**_ANTWORT, "umschalten": {"ziel": "https://relay.example.com:8080/"}},
                         basis="http://testserver:8450", ziel="https://relay.example.com:8450/")
    assert url == "https://relay.example.com:8450/einstellungen", url


def test_angezeigte_zieladresse_mit_dem_port_aus_der_adressleiste(client, monkeypatch):  # noqa: F811
    """Das Band „Neustart nötig“ nennt die Adresse danach mit dem Port, den der Browser nutzt."""
    import tls_stand
    import aktualisierung
    import tls_umschalten
    monkeypatch.setattr(tls_stand, "stand", lambda: {"neustart_noetig": True,
                                                     "datei": {"namen": ["relay.example.com"]}})
    monkeypatch.setattr(aktualisierung, "betriebsart", lambda: "dienst")
    monkeypatch.setattr(tls_umschalten, "kommt", lambda: None)   # Band „Neustart nötig“ mit Knopf
    sync_api = pytest.importorskip("playwright.sync_api")  # noqa: F841
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="http://testserver")

    def weiter(route):
        url = route.request.url.replace("http://testserver:8450", "")
        r = c.get(url)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    import startmenue
    monkeypatch.setattr(startmenue, "ziel_url", lambda: "https://relay.example.com:8080/")
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page()
            seite.route("http://testserver:8450/**", weiter)
            seite.goto("http://testserver:8450/einstellungen")
            texte = seite.evaluate("() => [...document.querySelectorAll('[data-ziel-port]')].map(e => e.textContent)")
            b.close()
    finally:
        app.dependency_overrides.clear()
    assert texte and all(t == "https://relay.example.com:8450/" for t in texte), texte


def test_browser_ohne_umschalten_laedt_nur_neu(client, monkeypatch):
    """Gegenstück (laufendes HTTPS, anderer Name): kein Sprung, sondern Neuladen → Band."""
    url, seiten = _im_browser(monkeypatch, {**_ANTWORT, "umschalten": None})
    assert not url.startswith(ZIEL) and seiten >= 2, (url, seiten)


def test_browser_wechselt_nicht_solange_der_alte_dienst_antwortet(client, monkeypatch):
    """Gegenstück: Läuft der alte Prozess noch (/health antwortet), springt die Seite nicht —
    sonst landete der Browser auf einer Adresse, unter der noch nichts lauscht."""
    url, _ = _im_browser(monkeypatch, {**_ANTWORT, "umschalten": {"ziel": ZIEL}},
                         frist_s=2.0, alter_dienst_weg=False)
    assert not url.startswith(ZIEL), url


def test_browser_zeigt_waehrend_des_neustarts_einen_festen_hinweis(client, monkeypatch):
    """Rund eine Minute nur „offline“ oben rechts ließe den Betreiber rätseln. Er braucht den Hinweis,
    dass der Dienst neu startet und die Seite gleich selbst wechselt: fester Hinweis unter der
    Kopfleiste — sichtbar, auch wenn die Seite gerollt ist — in zwei Schritten mit Laufanzeige (ohne
    Sekundenzähler)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="http://testserver")
    weg = {"alt": False}

    def weiter(route):
        url = route.request.url.replace(BASIS, "")
        if url.split("?")[0] == "/health" and weg["alt"]:
            route.abort()
            return
        r = c.get(url)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    lage = """() => { const h = document.getElementById('tls-wechsel-hinweis'); if (!h) return null;
      const r = h.getBoundingClientRect(), n = document.querySelector('nav').getBoundingClientRect();
      const f = document.getElementById('LE_EMAIL').getBoundingClientRect();
      return {text: h.textContent, oben: r.top, unten: r.bottom, nav: n.bottom, hoehe: innerHeight,
              feld: f.top, feld_hoehe: f.height,
              fest: getComputedStyle(h).position, laeuft: !!h.querySelector('[data-laeuft]')}; }"""
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page(viewport={"width": 1280, "height": 800})
            seite.add_init_script("window.TLS_TEST = {erst: 200, takt: 100, danach: 60000, frist: 60000};")
            seite.route(BASIS + "/**", weiter)
            seite.goto(BASIS + "/einstellungen")
            # Gerollt, ein Eingabefeld direkt unter der Kopfleiste: Das Band darf es nicht verdecken.
            seite.evaluate("""() => { const f = document.getElementById('LE_EMAIL'),
                n = document.querySelector('nav').getBoundingClientRect().bottom;
                window.scrollBy(0, f.getBoundingClientRect().top - n - 4); }""")
            seite.evaluate("r => leFertig(document.getElementById('le-result'), r)",
                           {**_ANTWORT, "umschalten": {"ziel": ZIEL}})
            seite.wait_for_timeout(500)
            frueh = seite.evaluate(lage)                       # alter Dienst antwortet noch
            weg["alt"] = True
            seite.wait_for_timeout(800)
            spaet = seite.evaluate(lage)                       # alter Dienst beendet
            b.close()
    finally:
        app.dependency_overrides.clear()
    assert frueh and spaet, "kein Hinweis während des Neustarts"
    for m in (frueh, spaet):
        assert m["fest"] == "fixed" and m["oben"] >= m["nav"] and m["unten"] <= m["hoehe"] and m["laeuft"], m
        assert m["feld_hoehe"] > 0 and m["feld"] >= m["unten"], ("Band verdeckt das Eingabefeld", m)
        for teil in ("bitte warten", "etwa eine Minute", "relay.firma.de:8443", "offline"):
            assert teil in m["text"], (teil, m["text"])
    assert "Teil 1 von 2" in frueh["text"] and "Teil 2 von 2" in spaet["text"], (frueh["text"], spaet["text"])
    assert "Dort meldest du dich einmal neu an" in spaet["text"], spaet["text"]


def test_jede_zieladresse_vom_dienst_laeuft_ueber_den_port_der_adressleiste():
    """Die Zieladresse vom Dienst (startmenue.ziel_url) trägt den Port im Container bzw. Prozess.
    In den Vorlagen wird sie nur über zielMitEigenemPort (direkt, in tlsWechseln oder über
    data-ziel-port/data-ziel) benutzt — nie roh angezeigt oder angesprungen."""
    vorlagen = Path(__file__).resolve().parent.parent / "app/webui/templates"
    erlaubt = ("zielMitEigenemPort(", "tlsWechseln(", "data-ziel-port", "data-ziel=")
    funde = []
    for p in vorlagen.glob("*.html"):
        for nr, z in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\{\{[^}]*\bziel\b[^}]*\}\}", z) and not any(e in z for e in erlaubt):
                funde.append(f"{p.name}:{nr}: {z.strip()[:100]}")
    assert not funde, funde
