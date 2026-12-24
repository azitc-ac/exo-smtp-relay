"""Meldungen und Bedienelemente der Oberfläche im echten Browser: Einzahl/Mehrzahl, Information gegen Warnung,
Suchlauf ohne Sprung, Fehlerkasten der Aktualisierung, Wischhinweis, Dateifeld, Lesbarkeit im Dunkelthema."""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402  (Fixtures: Anmeldung und Datenverzeichnis)


@pytest.fixture
def seite(client):  # noqa: F811
    """Öffnet eine Seite der echten App in Chromium: `oeffnen(pfad, breite, dunkel)`."""
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        req = route.request
        pfad = req.url.replace("https://testserver", "")
        if "/log/stream" in pfad or "/api/logs/search" in pfad:
            return None                                  # bleibt offen: die Suche „läuft“
        r = client.get(pfad) if req.method == "GET" else client.post(pfad, content=req.post_data or "")
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                         # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")

        def oeffnen(pfad, breite=1200, dunkel=False):
            s = b.new_page(viewport={"width": breite, "height": 900}, locale="en-US")
            s.route("https://testserver/**", weiter)
            s.goto("https://testserver" + pfad, wait_until="domcontentloaded")
            s.evaluate("d => { if (d) document.documentElement.dataset.theme = 'dark'; "
                       "else delete document.documentElement.dataset.theme; }", dunkel)
            return s
        yield oeffnen
        b.close()


def _stand(n):
    return {"rueckweg": {"konfiguriert": True}, "tls": {"vorhanden": True}, "abgewiesen": [{}] * n,
            "exo_annahme": {"aktiv": True, "angenommen": n, "abgewiesen": 0},
            "bilanz": {"luecke": n, "doppelt": 0, "schleife": n, "proxy_unbekannt": n, "ueberlast": n,
                       "zeit_nach_data": n, "wiederholungen": n, "abgewiesen": n, "ndr": n},
            "exo": {"letzter_fehler": "x", "postfaecher": n}}


EINS = ["1 Gerät abgewiesen", "1 Mail angenommen", "hatte 1 Empfänger kein", "1 Mailschleife erkannt", "1 Verbindung mit",
        "1 Nachricht wegen", "1 Wiederholung nach", "1 Nachricht wurde 20-mal", "1 Unzustellbarkeitsbericht an", "(1 Postfach)"]
ZWEI = ["2 Geräte abgewiesen", "2 Mails angenommen", "hatten 2 Empfänger kein", "2 Mailschleifen erkannt", "2 Verbindungen mit",
        "2 Nachrichten wegen", "2 Wiederholungen nach", "2 Nachrichten wurden 20-mal", "2 Unzustellbarkeitsberichte an",
        "(2 Postfächer)"]


def test_dashboard_meldungen_in_einzahl_und_mehrzahl(seite):
    s = seite("/")
    for n, saetze in ((1, EINS), (2, ZWEI)):
        text = s.evaluate("r => { zeichneWarnungen(r); return document.getElementById('db-warnungen').textContent; }", _stand(n))
        fehlt = [x for x in saetze if x not in text]
        assert not fehlt, (n, fehlt, text)


def test_keine_mehrzahl_klammern_in_den_vorlagen():
    ordner = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
    treffer = [f"{f.name}: {m}" for f in ordner.glob("*.html")
               for m in re.findall(r"\b(?!Number\b)[A-ZÄÖÜ][a-zäöüß]+\((?:n|en|e|s)\)", f.read_text(encoding="utf-8"))]
    assert treffer == []


def test_sonderbetrieb_ist_information_fehlender_rueckweg_ist_fehler(seite):
    s = seite("/")
    r = {**_stand(0), "rueckweg": {"konfiguriert": False}}
    klassen = s.evaluate("""r => { zeichneWarnungen(r); return [...document.querySelectorAll('#db-warnungen > div')]
        .map(e => [e.className, e.textContent.slice(0, 13)]); }""", r)
    assert ["alert info", "Sonderbetrieb"] in klassen and ["alert error", "Das Relay nim"] in klassen, klassen


@pytest.mark.parametrize("pfeil", ["", "20px"])                # Ersatzschrift des Systems: Pfeil höher als der Text
@pytest.mark.parametrize("breite", [360, 1200])
def test_suche_sperrt_die_knoepfe_und_verschiebt_keines_davon(seite, breite, pfeil):
    s = seite("/log", breite)
    if pfeil:
        s.add_style_tag(content=f".btn[data-laeuft]::before, .statuszeile::before {{ font-size: {pfeil} !important; }}")
    # Die Trefferzeile steht unter allen Bedienelementen der Suche: Suchfeld, Zeitraum und Schnellsuche bleiben stehen.
    lage = ("[...document.querySelectorAll('#searchBtn, #searchFrom, #qs-details summary, #qs-details button')]"
            ".map(e => Math.round(e.getBoundingClientRect().top + scrollY))")
    # Ausgangslage erst messen, wenn die Seite steht: Nachgeladenes darüber verschöbe sie sonst um einige Pixel.
    s.wait_for_load_state("networkidle")
    s.wait_for_function("() => { const j = JSON.stringify(%s), f = window.__lage === j; window.__lage = j; return f; }" % lage, polling=150)
    vorher = s.evaluate(lage)
    s.evaluate("() => { document.getElementById('searchInput').value = 'x'; doSearch(); }")
    s.wait_for_selector("#searchStats[data-zustand=laedt]")
    z = s.evaluate("""() => { const k = document.getElementById('searchBtn'), c = getComputedStyle(k);
        return {gesperrt: k.disabled, rand: c.outlineStyle, schnell: [...document.querySelectorAll('#qs-details button')].every(b => b.disabled)}; }""")
    assert z == {"gesperrt": True, "rand": "dashed", "schnell": True}
    assert s.evaluate(lage) == vorher
    assert s.evaluate("() => document.getElementById('searchStats').getBoundingClientRect().top"
                      " >= document.getElementById('qs-details').getBoundingClientRect().bottom")


def test_fehlerkasten_nennt_grund_und_naechsten_schritt_einmal(seite):
    s = seite("/aktualisierung")
    s.evaluate("() => _aktFehler('neue Fassung kam nicht hoch', 'Ursache beheben')")
    kasten = s.inner_text("#status")
    seite_text = s.inner_text("main")
    assert "Grund: neue Fassung kam nicht hoch." in kasten and "Nächster Schritt: Ursache beheben." in kasten
    assert seite_text.count("neue Fassung kam nicht hoch") == 1 and seite_text.count("nicht bestätigt") == 1


def test_wischhinweis_nur_wenn_die_tabelle_breiter_ist(seite):
    sichtbar = "() => [...document.querySelectorAll('.wisch-hinweis')].map(e => e.offsetHeight > 0)"
    assert seite("/", 360).evaluate(sichtbar) == [True]
    assert not any(seite("/", 1200).evaluate(sichtbar))


def test_dateifeld_zeigt_deutschen_text_und_den_dateinamen(seite, tmp_path):
    s = seite("/backup", 360, True)
    assert s.inner_text(".datei-wahl") .split() == ["Datei", "wählen", "Keine", "Datei", "gewählt"]
    assert s.evaluate("() => getComputedStyle(document.getElementById('backup-file-input')).opacity") == "0"
    f = tmp_path / "sicherung.zip"
    f.write_bytes(b"x")
    s.set_input_files("#backup-file-input", str(f))
    assert "sicherung.zip" in s.inner_text(".datei-wahl")


KONTRAST = """sel => {
  const z = c => c.match(/[\\d.]+/g).map(Number);
  const hell = c => { const [r, g, b] = c.slice(0, 3).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
                      return .2126 * r + .7152 * g + .0722 * b; };
  const e = document.querySelector(sel), c = getComputedStyle(e);
  let f = e, bg = z(c.backgroundColor);
  while (bg.length === 4 && bg[3] === 0) { f = f.parentElement; bg = z(getComputedStyle(f).backgroundColor); }
  const a = hell(z(c.color)), b = hell(bg);
  return c.opacity === '1' ? (Math.max(a, b) + .05) / (Math.min(a, b) + .05) : 0;
}"""


def test_dunkelthema_ist_lesbar(seite):
    s = seite("/einstellungen", 1200, True)
    s.evaluate("""() => { const m = document.querySelector('.settings-card');
        m.insertAdjacentHTML('beforeend', '<code id="t1">x</code><button id="t2" class="btn primary" disabled>x</button>'
          + '<button id="t3" class="btn danger" disabled>x</button><button id="t4" class="btn secondary" disabled>x</button>'
          + '<div id="t5" class="alert info">x</div>'); }""")
    werte = {k: s.evaluate(KONTRAST, k) for k in ("#t1", "#t2", "#t3", "#t4", "#t5", "#direkt-helo")}
    assert all(v >= 4.5 for v in werte.values()), werte
    # Der HELO-Wert steht links unter seiner Beschriftung und nur so breit wie sein Text
    s.evaluate("() => { location.hash = '#reiter-erweitert'; }")
    s.wait_for_function("document.getElementById('direkt-helo').offsetWidth > 0")
    links, breite, label = s.evaluate("""() => { const e = document.getElementById('direkt-helo'), r = e.getBoundingClientRect();
        return [r.left, r.width, e.parentElement.querySelector('label').getBoundingClientRect().left]; }""")
    assert abs(links - label) <= 1 and breite < 400, (links, breite, label)


def test_adressquelle_nennt_die_folge_in_der_statuszeile(client):  # noqa: F811
    import settings_store
    settings_store.update({"CLIENT_ID": "", "ADRESSEN_ZUSAETZLICH": []})
    text = client.get("/einstellungen").text
    zeile = re.search(r'<div id="adressen-status" class="statuszeile" data-zustand="(\w+)".*?</div>', text, re.S)
    assert zeile and zeile.group(1) == "fehler"
    assert "weist jede Einlieferung vorübergehend ab" in zeile.group(0) and "App-ID (Client-ID) fehlt." in zeile.group(0)
    settings_store.update({"ADRESSEN_ZUSAETZLICH": ["a@firma.at"]})
    assert re.search(r'id="adressen-status" class="statuszeile" data-zustand="warnung"', client.get("/einstellungen").text)


def test_voraussetzung_des_direktversands_steht_nur_im_aus_zustand(client):  # noqa: F811
    import settings_store
    muster = r'<span class="hint" id="direkt-voraussetzung"([^>]*)>(.*?)</span>'
    settings_store.update({"DIREKT_ENABLED": False})
    aus = re.search(muster, client.get("/einstellungen").text)
    assert "hidden" not in aus.group(1) and "Port 25 muss ausgehend offen sein." in aus.group(2)
    settings_store.update({"DIREKT_ENABLED": True})
    assert "hidden" in re.search(muster, client.get("/einstellungen").text).group(1)


@pytest.mark.parametrize("bereit, erreichbar, zustand, text", [
    (True, True, "ok", ""),
    (True, False, "fehler", "Postfix-Container des Direktversands ist nicht erreichbar"),
    (False, True, "warnung", "der Direktversand läuft nicht"),
])
def test_beide_karten_beurteilen_den_direktversand_gleich(client, monkeypatch, bereit, erreichbar, zustand, text):  # noqa: F811
    """Karte Direktversand und Karte Spezialfunktionen: Ist der Postfix-Container weg, ist keine von beiden grün."""
    import direktversand
    import direktweg
    import exo_quelle
    import nur_docker
    monkeypatch.setattr(nur_docker, "pruefen", lambda: None)
    monkeypatch.setattr(direktweg, "bereit", lambda: bereit)
    monkeypatch.setattr(direktversand, "status", lambda: {"erreichbar": erreichbar, "bericht": None})
    monkeypatch.setattr(exo_quelle, "zustand", lambda: {"aktiv": True, "docker": True, "mandant": True, "sperre": "",
                                                        "direkt_bereit": bereit, "angenommen": 1, "abgewiesen": 0})
    z = client.get("/api/exo-annahme/zustand").json()
    assert z["mta_erreichbar"] is erreichbar
    sync_api = pytest.importorskip("playwright.sync_api")
    quelle = (Path(__file__).resolve().parent.parent / "app/webui/templates/einstellungen.html").read_text(encoding="utf-8")
    funktion = quelle[quelle.index("async function exoAnnahmeLaden()"):quelle.index("zustandsKarte(exoAnnahmeLaden)")]
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                         # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        s = b.new_page()
        s.set_content('<div id="exo-annahme-sperre"><span data-sperre-text></span></div><input type="checkbox" id="exo-annahme-aktiv">'
                      '<span id="exo-annahme-kurz"></span>')
        erg = s.evaluate("""async ([f, z]) => { let aus; window.getJSON = async () => z;
            window.statusZeigen = (id, zustand, text) => { aus = [zustand, text]; };
            const s = document.createElement('script'); s.textContent = f; document.head.append(s);
            await exoAnnahmeLaden(); return aus; }""", [funktion, z])
        b.close()
    assert erg[0] == zustand and text in erg[1], erg
