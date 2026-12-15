"""„Gesehen“ an den Hinweisen im Dashboard: Ein Hinweis, den der Betreiber weggeklickt hat, erscheint erst wieder,
wenn neue Ereignisse dazukommen — nicht erst, wenn 30 Tage vergangen sind. Neues geht nie unter."""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402  (Fixtures: Anmeldung und Datenverzeichnis)

WURZEL = Path(__file__).resolve().parent.parent
T0 = 1_765_000_000.0                         # ein Tag im Dezember 2026 (UTC)
TAG = 86400.0


def test_gesehen_blendet_aus_und_neues_kommt_wieder(relay):
    import bilanz
    bilanz.zaehlen("ueberlast", 5, jetzt=T0)
    assert bilanz.stand_offen()["ueberlast"] == 5
    bilanz.quittieren(["ueberlast"])
    assert bilanz.stand_offen()["ueberlast"] == 0
    assert bilanz.stand()["ueberlast"] == 5                  # die Rohzahl (Quelle der Wahrheit) bleibt
    bilanz.zaehlen("ueberlast", 2, jetzt=T0 + 60)            # am selben Tag: nur das Neue zählt
    assert bilanz.stand_offen()["ueberlast"] == 2
    bilanz.zaehlen("ueberlast", 1, jetzt=T0 + TAG)           # am nächsten Tag ebenso
    assert bilanz.stand_offen()["ueberlast"] == 3


def test_gesehen_betrifft_nur_den_gewaehlten_zaehler(relay):
    import bilanz
    bilanz.zaehlen("ueberlast", 5, jetzt=T0)
    bilanz.zaehlen("schleife", 3, jetzt=T0)
    bilanz.quittieren(["ueberlast"])
    assert bilanz.stand_offen()["schleife"] == 3


def test_tage_die_aus_den_30_tagen_fallen_verschieben_nichts(relay):
    """Der Vermerk gilt je Tag: Fällt der alte Tag heraus, zählt ein neues Ereignis trotzdem voll."""
    import bilanz
    bilanz.zaehlen("schleife", 10, jetzt=T0)
    bilanz.quittieren(["schleife"])
    bilanz.zaehlen("schleife", 1, jetzt=T0 + 40 * TAG)       # der Tag von T0 ist jetzt aus den 30 Tagen gefallen
    assert bilanz.stand_offen()["schleife"] == 1


def test_unbekannter_zaehler_ist_ein_programmfehler(relay):
    import bilanz
    with pytest.raises(ValueError):
        bilanz.quittieren(["gibt_es_nicht"])


def test_route_quittiert_und_lehnt_unbekanntes_ab(client):
    import bilanz
    bilanz.zaehlen("ueberlast", 4, jetzt=T0)
    assert client.get("/api/dashboard").json()["bilanz"]["ueberlast"] == 4
    assert client.post("/api/dashboard/gesehen", json={"hinweis": "gibt_es_nicht"}).status_code == 400
    assert client.post("/api/dashboard/gesehen", json={}).status_code == 400
    assert client.post("/api/dashboard/gesehen", json={"hinweis": "ueberlast"}).json() == {"ok": True}
    assert client.get("/api/dashboard").json()["bilanz"]["ueberlast"] == 0
    bilanz.zaehlen("ueberlast", 1, jetzt=T0 + 5)
    assert client.get("/api/dashboard").json()["bilanz"]["ueberlast"] == 1


def test_route_verlangt_anmeldung(relay):
    from fastapi.testclient import TestClient
    from webui.app import app
    r = TestClient(app, base_url="https://testserver").post("/api/dashboard/gesehen", json={"hinweis": "ueberlast"},
                                                          follow_redirects=False)
    assert r.status_code in (401, 302, 303, 307)


def test_hinweis_abgewiesen_nimmt_seine_berichtszahlen_mit(relay):
    from webui.routen import betrieb
    import bilanz
    bilanz.zaehlen("abgewiesen", 22, jetzt=T0)
    bilanz.zaehlen("ndr", 3, jetzt=T0)
    bilanz.quittieren(list(betrieb.QUITTIERBAR["abgewiesen"]))
    st = bilanz.stand_offen()
    assert (st["abgewiesen"], st["ndr"]) == (0, 0)


def test_jeder_hinweis_mit_zaehler_hat_den_knopf():
    """Die Oberfläche und die Liste QUITTIERBAR gehören zusammen: kein Knopf ohne Eintrag, kein Eintrag ohne Knopf;
    und jeder Zähler, den ein Hinweis aus `b.<name>` zeigt, steht in der Liste seines Hinweises."""
    from webui.routen.betrieb import QUITTIERBAR
    html = (WURZEL / "app/webui/templates/dashboard.html").read_text(encoding="utf-8")
    benutzt = set(re.findall(r"gesehenKnopf\('([a-z_]+)'", html))
    assert benutzt == set(QUITTIERBAR)
    zeilen = [z for z in html.splitlines() if "gesehenKnopf('" in z and z.strip().startswith("if (")]
    assert len(zeilen) == len(QUITTIERBAR)
    for z in zeilen:
        schluessel = re.search(r"gesehenKnopf\('([a-z_]+)'", z).group(1)
        for name in re.findall(r"\bb\.([a-z_]+)\b", z.split("w.push(")[0]):
            assert name in QUITTIERBAR[schluessel], (schluessel, name)


# ── im Browser: Klick, Aktualisierung ohne Neuladen, Fehlerzustand ─────────────────────────────────────

def _browser(client, fehler=False):
    """Öffnet das Dashboard in Chromium gegen die echte App (Anfragen laufen über den TestClient) und klickt
    „Gesehen“ am Hinweis der Auslastung. → (Text der Hinweise vorher, nachher, Seitenaufrufe, Fehlerband)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    gesendet = []

    def weiter(route):
        req = route.request
        pfad = req.url.replace("https://testserver", "")
        if req.method == "POST":
            gesendet.append((pfad, req.post_data))
            if fehler:
                route.fulfill(status=500, body='{"ok": false, "error": "Platte voll"}',
                              headers={"content-type": "application/json"})
                return
            r = client.post(pfad, content=req.post_data, headers={"content-type": "application/json"})
        else:
            r = client.get(pfad)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                                   # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        seite = b.new_page(viewport={"width": 1200, "height": 900})
        seite.route("https://testserver/**", weiter)
        laden = []
        seite.on("load", lambda: laden.append(1))
        seite.goto("https://testserver/")
        seite.wait_for_selector("#db-warnungen button")
        vorher = seite.inner_text("#db-warnungen")
        seite.click("#db-warnungen div:has-text('Auslastung') button")
        seite.wait_for_timeout(800)
        nachher = seite.inner_text("#db-warnungen")
        band = seite.evaluate("(() => { const e = document.getElementById('db-gesehen-fehler');"
                              " return e && getComputedStyle(e).display !== 'none' ? e.textContent : ''; })()")
        b.close()
    return vorher, nachher, len(laden), band, gesendet


@pytest.fixture
def mit_hinweisen(client):
    import bilanz
    import settings_store
    settings_store.update({"SETUP_COMPLETE": True})
    bilanz.zaehlen("ueberlast", 4, jetzt=__import__("time").time())
    bilanz.zaehlen("schleife", 2, jetzt=__import__("time").time())
    return client


def test_browser_gesehen_blendet_nur_diesen_hinweis_aus_ohne_neuladen(mit_hinweisen):
    vorher, nachher, geladen, band, gesendet = _browser(mit_hinweisen)
    assert "wegen Auslastung" in vorher and "Mailschleife" in vorher
    assert "wegen Auslastung" not in nachher and "Mailschleife" in nachher
    assert geladen == 1, "die Seite darf nicht neu geladen werden"
    assert not band
    assert [pfad for pfad, _ in gesendet] == ["/api/dashboard/gesehen"] and "ueberlast" in gesendet[0][1]


def test_browser_gesehen_fehler_bleibt_sichtbar_und_hinweis_bleibt(mit_hinweisen):
    vorher, nachher, geladen, band, _ = _browser(mit_hinweisen, fehler=True)
    assert "wegen Auslastung" in nachher, "ein gescheitertes Speichern darf den Hinweis nicht verschwinden lassen"
    assert "Konnte nicht gespeichert werden" in band and "Platte voll" in band
