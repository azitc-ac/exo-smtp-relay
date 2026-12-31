"""Dashboard und Geräteseite passen bei 1280 px, ohne umzubrechen oder abzuschneiden.

Warum: Bei 1280 px darf die Kachel „davon mit TLS" den Wert „25 (78 %)" nicht
dreizeilig umbrechen (36px-Schrift in einer Sechstel-Kachel von 960px), und die
Gerätetabellen (min-width 820–980px) dürfen in `main` mit 960px Höchstbreite
nicht überlaufen — sonst steht die letzte Spalte abgeschnitten im Rollbereich.

Zwei Prüfungen:
- statisch (läuft immer): breite Seiten setzen `main_klasse` = weit, der
  Anteil steht nicht im Kachelwert;
- gemessen im Browser (nur mit Playwright + Chromium, sonst übersprungen).
"""
import asyncio
import re
from pathlib import Path

import pytest

VORLAGEN = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
BREITE_SEITEN = ("dashboard.html", "relay.html", "log.html", "aenderungen.html")   # log wie im Gateway


@pytest.mark.parametrize("name", BREITE_SEITEN)
def test_seiten_mit_breiten_tabellen_sind_weit(name):
    text = (VORLAGEN / name).read_text(encoding="utf-8")
    assert "{% block main_klasse %}weit{% endblock %}" in text, name


def test_jede_breite_tabelle_liegt_auf_einer_weiten_seite():
    """Gegenrichtung: eine neue Seite mit breiter Tabelle muss in BREITE_SEITEN."""
    for p in VORLAGEN.glob("*.html"):
        if re.search(r"<table[^>]*min-width:\s*(\d+)px", p.read_text(encoding="utf-8")):
            breiten = [int(b) for b in re.findall(r"<table[^>]*min-width:\s*(\d+)px",
                                                   p.read_text(encoding="utf-8"))]
            if max(breiten) >= 700:
                # Ein Teil (_name.html) hat keine eigene Breite: Es zählen die Seiten, die ihn einbinden.
                seiten = [p.name] if not p.name.startswith("_") else [
                    q.name for q in VORLAGEN.glob("*.html") if f'include "{p.name}"' in q.read_text(encoding="utf-8")]
                assert seiten and set(seiten) <= set(BREITE_SEITEN), f"{seiten}: Tabelle {max(breiten)}px, Seite nicht weit"


def test_tls_anteil_steht_nicht_im_kachelwert():
    text = (VORLAGEN.parent / "static" / "relay_kacheln.js").read_text(encoding="utf-8")
    zeilen = [z for z in text.splitlines() if ".textContent =" in z]
    assert len(zeilen) == 2 and "%" not in zeilen[0] and "k-tls-anteil" in zeilen[1], zeilen


# ── Messung im Browser ───────────────────────────────────────────────────────

class _Sitzung:
    def __init__(self, ip, tls):
        self.peer = (ip, 1)
        self.ssl = {"cipher": ("x",)} if tls else None


class _Umschlag:
    def __init__(self, empfaenger):
        self.mail_from, self.rcpt_tos = "drucker@firma.at", list(empfaenger)
        self.content = b"Subject: Scan\r\n\r\ny"


@pytest.fixture
def anlage(einstellungen, monkeypatch, tmp_path):
    import auth_cert
    import exo_mailboxes
    import handler
    import mail_audit
    import relay_hosts
    import smarthost
    einstellungen["SETUP_COMPLETE"] = True
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"chefin@firma.at"})
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    monkeypatch.setattr(mail_audit, "DB_PATH", tmp_path / "mail_audit.db")
    monkeypatch.setattr(mail_audit, "_initialised", False)
    monkeypatch.setattr(auth_cert, "PFX_PATH", tmp_path / "auth.pfx")
    mail_audit.init_db()
    monkeypatch.setattr(smarthost, "send", lambda *a, **kw: None)
    for i, name in enumerate(("Kopierer 2. OG Buchhaltung", "Scanner Empfang",
                              "Warenwirtschaft", "USV-Monitoring", "Zeiterfassung")):
        relay_hosts.speichern(f"10.1.5.3{i}", kommentar=name, extern=(i % 2 == 0))
    # 32 Einlieferungen, 25 mit TLS → „25 (78 %)": zweistellig plus Anteil.
    for k in range(32):
        asyncio.run(handler.RelayHandler().handle_DATA(
            None, _Sitzung(f"10.1.5.3{k % 5}", k < 25), _Umschlag(["chefin@firma.at"])))
    relay_hosts.merke_abweisung("192.168.77.200", "unbekannt@lieferant-mit-langem-namen.de",
                                ["chefin@firma.at"], "Gerät nicht in der Liste")


_MESSUNG = """() => ({
  werte: [...document.querySelectorAll('.stat-value')].map(e => [e.id, e.textContent,
          Math.round(e.getBoundingClientRect().height),
          parseFloat(getComputedStyle(e).lineHeight) || 1.2 * parseFloat(getComputedStyle(e).fontSize)]),
  tabellen: [...document.querySelectorAll('table')].map(t => [
          t.querySelector('th') ? t.querySelector('th').textContent : '?',
          t.scrollWidth, t.parentElement.clientWidth]),
  seite: [document.documentElement.scrollWidth, innerWidth],
})"""


def _messen(pfad: str, breite: int, warte_js: str, messung: str = _MESSUNG, thema: str | None = None,
            hoehe: int = 900, vorab: str = ""):
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="https://testserver")

    def weiter(route):
        if "/log/stream" in route.request.url:
            # Live-Protokoll (EventSource) endet nie — über den TestClient hinge der Test ewig.
            # Die Seite sieht einen Verbindungsfehler wie offline.
            route.abort()
            return
        r = c.get(route.request.url.replace("https://testserver", ""))
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:                  # Chromium nicht installiert
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page(viewport={"width": breite, "height": hoehe}, device_scale_factor=1.5)
            seite.route("https://testserver/**", weiter)
            if vorab:                                 # Skript vor allem anderen auf der Seite
                seite.add_init_script(vorab)
            seite.goto("https://testserver" + pfad)
            seite.wait_for_function(warte_js)
            if thema:
                seite.evaluate(f"document.documentElement.setAttribute('data-theme', '{thema}')")
            m = seite.evaluate(messung)
            b.close()
            return m
    finally:
        app.dependency_overrides.clear()


_SEITEN = {
    "/": "document.getElementById('k-tls').textContent !== '–' && !document.body.textContent.includes('Wird geladen')",
    "/relay": "!document.body.textContent.includes('Wird geladen')",
}


@pytest.mark.parametrize("pfad", list(_SEITEN))
def test_bei_1280_bricht_nichts_um_und_nichts_wird_abgeschnitten(anlage, pfad):
    m = _messen(pfad, 1280, _SEITEN[pfad])
    if pfad == "/":
        assert any(w[0] == "k-tls" and w[1] == "25" for w in m["werte"]), m["werte"]
    for wid, text, hoehe, zeile in m["werte"]:
        assert hoehe < 1.5 * zeile, f"Kachel {wid} „{text}“ bricht um ({hoehe}px bei Zeile {zeile}px)"
    assert m["tabellen"], "keine Tabelle gefunden — Messung prüft nichts"
    for kopf, breit, platz in m["tabellen"]:
        assert breit <= platz, f"Tabelle ab „{kopf}“: {breit}px in {platz}px — rechts abgeschnitten"
    assert m["seite"][0] <= m["seite"][1], m["seite"]


@pytest.mark.parametrize("pfad", list(_SEITEN))
def test_schmal_kein_seitenueberlauf_und_kein_umbruch_in_der_zahl(anlage, pfad):
    m = _messen(pfad, 393, _SEITEN[pfad])
    for wid, text, hoehe, zeile in m["werte"]:
        assert hoehe < 1.5 * zeile, f"Kachel {wid} „{text}“ bricht um"
    assert m["seite"][0] <= m["seite"][1], f"Seite läuft waagerecht über: {m['seite']}"


# Warnkasten „komplette Adresse aus der Adressleiste“ — 393 px, hell und dunkel.
_HINWEIS_MESSUNG = """() => {
  const k = document.querySelector('#login-block .adressleiste-hinweis');
  if (!k) return null;
  const s = k.querySelector('strong'), r = k.getBoundingClientRect();
  return {rechts: r.right, links: r.left, innen: innerWidth,
          seite: document.documentElement.scrollWidth,
          farbe: getComputedStyle(s).color, grund: getComputedStyle(k).backgroundColor,
          gewicht: parseInt(getComputedStyle(s).fontWeight)};
}"""


def _leucht(rgb: str) -> float:
    werte = [int(x) / 255 for x in re.findall(r"\d+", rgb)[:3]]
    lin = [w / 12.92 if w <= 0.03928 else ((w + 0.055) / 1.055) ** 2.4 for w in werte]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


@pytest.mark.parametrize("thema", ["light", "dark"])
def test_adressleiste_hinweis_bei_393_lesbar_und_ohne_seitlichen_ueberlauf(anlage, thema):
    m = _messen("/einrichtung", 393, "!!document.getElementById('login-block')", _HINWEIS_MESSUNG, thema)
    assert m, "Warnkasten im Login-Block fehlt"
    assert m["seite"] <= m["innen"] and 0 <= m["links"] and m["rechts"] <= m["innen"], m
    hell, dunkel = sorted((_leucht(m["farbe"]), _leucht(m["grund"])), reverse=True)
    kontrast = (hell + 0.05) / (dunkel + 0.05)
    assert kontrast >= 4.5 and m["gewicht"] >= 600, (thema, kontrast, m)



_KNOPFZEILEN = """() => [...document.querySelectorAll('.actions')].filter(z => z.offsetParent).flatMap(z => {
  const knopf = [...z.querySelectorAll(':scope > button')].find(b => b.offsetParent);
  if (!knopf) return [];
  const kb = knopf.getBoundingClientRect(), km = kb.top + kb.height / 2;
  return [...z.querySelectorAll(':scope > span, :scope > a')].filter(s => s.offsetParent).map(s => {
    if (s.tagName === 'SPAN') s.textContent = 'Verbunden — 4 Zone(n)';   // wie nach „Verbindung testen“
    // Lage des TEXTS, nicht der Box: Ohne align-items streckt flex das span auf Zeilenhöhe —
    // die Box ist dann mittig, der Text darin kann trotzdem oben stehen.
    const r = document.createRange(); r.selectNodeContents(s);
    const sb = r.getBoundingClientRect();
    return [s.id || '?', Math.round(Math.abs(sb.top + sb.height / 2 - km))];
  });
})"""


@pytest.mark.parametrize("pfad", ["/einstellungen", "/einrichtung"])
def test_ergebnistext_steht_mittig_neben_den_knoepfen(pfad):
    """Ergebnistexte neben Knöpfen stehen vertikal mittig, nicht oben — etwa „Verbunden — 4 Zone(n) …“
    neben „Verbindung testen“ (Einstellungen → TLS, DNS-01) und „Fenster zeigt eine Fehlerseite?
    Adresse hier einfügen“ neben „Jetzt anmelden →“ (Einrichtung, Schritt 3). Jede sichtbare
    Knopfzeile: Mitte von Text bzw. Link = Mitte des Knopfs (±2 px)."""
    import settings_store
    settings_store.update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    abweichungen = _messen(pfad, 1280, "document.readyState === 'complete'", _KNOPFZEILEN)
    assert abweichungen, "keine Knopfzeile mit Ergebnistext gemessen"
    schief = [a for a in abweichungen if a[1] > 2]
    assert not schief, f"nicht mittig (id, Abstand in px): {schief}"


_NACH_SPEICHERN = """async () => {
  const aus = [];
  for (const btn of document.querySelectorAll('.actions > button[data-wache], .actions > button[data-wache-container]')) {
    if (!btn.offsetParent || !btn.id) continue;
    const zeile = btn.closest('.actions');
    zeile.querySelectorAll(':scope > span:not(.speicher-hinweis)').forEach(s => { if (!s.textContent) s.textContent = 'Verbunden — 4 Zone(n)'; });
    const andere = [...zeile.children].filter(e => e !== btn && e.offsetParent && !e.classList.contains('speicher-hinweis'));
    const vorher = andere.map(e => e.getBoundingClientRect());
    wacheFertig(btn.id, true);                          // wie nach dem Speichern (z. B. dns01Auto)
    await new Promise(r => setTimeout(r, 50));
    andere.forEach((e, i) => {
      const n = e.getBoundingClientRect();
      const dx = Math.round(n.left - vorher[i].left), dy = Math.round(n.top - vorher[i].top);
      if (dx || dy) aus.push([btn.id, e.id || e.tagName, dx, dy]);
    });
  }
  return aus;
}"""


@pytest.mark.parametrize("pfad", ["/einstellungen", "/einrichtung"])
def test_nach_dem_speichern_springt_nichts_in_der_knopfzeile(pfad):
    """Beim Klick auf „Zertifikat über DNS-01 ausstellen“ darf das Ergebnis von „Verbindung testen“
    nicht kurz verschwinden und wiederkommen — das sähe aus, als würde neu getestet. Ausstellen
    speichert zuerst; stünde der Hinweis „✓ gespeichert“ der Speicher-Wache direkt hinter „Speichern“,
    schöbe er alles Folgende zur Seite. Jede Knopfzeile mit Wache: nach dem Speichern bewegt sich nichts."""
    import settings_store
    settings_store.update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos", "PUBLIC_HOSTNAME": "relay.firma.at"})
    gesprungen = _messen(pfad, 1280, "document.readyState === 'complete'", _NACH_SPEICHERN)
    assert gesprungen == [], f"springt nach dem Speichern (Knopf, Element, dx, dy): {gesprungen}"


def _ankerziele():
    """Jedes Ankerziel, auf das die Oberfläche verlinkt (Vorlagen und Weiterleitungen im Code)."""
    import pathlib
    import re as _re
    wurzel = pathlib.Path(__file__).resolve().parents[1] / "app"
    ziele = set()
    for p in (wurzel / "webui" / "templates").glob("*.html"):
        t = p.read_text(encoding="utf-8")
        for m in _re.finditer(r'href="(/[a-z_]*)?#([A-Za-z][\w-]*)"', t):
            seite = m.group(1) or (None if p.stem.startswith("_") or p.stem == "base" else "/" + p.stem)
            if seite:
                ziele.add((seite, m.group(2)))
    for p in wurzel.rglob("*.py"):
        for m in _re.finditer(r"[\"'](/[a-z_]+)#([A-Za-z][\w-]*)[\"']", p.read_text(encoding="utf-8")):
            ziele.add((m.group(1), m.group(2)))
    return sorted(ziele)


# Merkt bei jedem Sprung, ob die Seite dabei schon am unteren Ende stand. Danach wächst sie noch: Rund 100 ms
# nach dem Laden kürzt common.js lange Hinweise und setzt „mehr“ darunter. Ob der Browser die Rolllage dabei
# nachführt (scroll anchoring), hängt vom Zeitpunkt ab. Am Ende ist dann „nicht am Ende“, ohne dass falsch
# gesprungen wurde.
_SPRUNG_MERKEN = """(() => {
  const merken = () => { window.__sprungAmEnde =
    scrollY >= document.documentElement.scrollHeight - innerHeight - 2; };
  const zu = window.scrollTo, rein = Element.prototype.scrollIntoView;
  window.scrollTo = function (...a) { zu.apply(window, a); merken(); };
  Element.prototype.scrollIntoView = function (...a) { rein.apply(this, a); merken(); };
})()"""


_ANKER_LAGE = """z => new Promise(fertig => setTimeout(() => {
  const nav = document.querySelector('nav').getBoundingClientRect().bottom;
  const el = document.getElementById(z);
  if (!el || !el.getClientRects().length) return fertig(null);
  const karte = el.closest('.wizard-step, .settings-card, .card') || el;
  fertig({nav, karte: karte.getBoundingClientRect().top, ziel: el.getBoundingClientRect().top,
          hoehe: innerHeight, y: scrollY,
          ende: scrollY >= document.documentElement.scrollHeight - innerHeight - 16
                || (window.__sprungAmEnde === true && el.getBoundingClientRect().top + 80 <= innerHeight)});
}, 600))"""


# Schaltet das Nachführen der Rolllage ab: So liegt die letzte Karte der Seite, wenn der Browser es auslässt.
# Nur für sie — bei Karten weiter oben verschiebt das Kürzen auch die Lage zur Kopfleiste.
_OHNE_NACHFUEHREN = """document.addEventListener('DOMContentLoaded', () => {
  const s = document.createElement('style'); s.textContent = '* {overflow-anchor: none !important}';
  document.head.append(s); }, {capture: true})"""


@pytest.mark.parametrize("breite, vorab", [(1280, ""), (393, ""), (393, _OHNE_NACHFUEHREN)],
                         ids=["1280", "393", "393-ohne-nachfuehren"])
def test_ankersprung_zeigt_die_karte_ab_ihrem_kopf(breite, vorab):
    """Nach einem Ankersprung (etwa /einrichtung#step-1 nach der Anmeldung oder /einstellungen#tls)
    darf die Überschrift nicht unter der festen Kopfleiste liegen. Lösung und Prüfung wie im
    Gateway (test_ui_browser.py test_ankersprung_zeigt_die_karte_ab_ihrem_kopf). Über die ganze
    Oberfläche: JEDES verlinkte Ankerziel der Oberfläche wird angesprungen."""
    import settings_store
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.at", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    ziele = _ankerziele()
    if vorab:
        ziele = [z for z in ziele if z == ("/einstellungen", "proxy-details")]
        lage = _messen("/einstellungen#proxy-details", breite, "document.readyState === 'complete'",
                       "() => (" + _ANKER_LAGE + ")('proxy-details')", vorab=_SPRUNG_MERKEN + ";" + vorab)
        assert ziele and lage["ende"] and lage["ziel"] >= lage["nav"], (ziele, lage)
        return
    assert ("/einrichtung", "step-1") in ziele and ("/einstellungen", "tls") in ziele, ziele
    gemessen, falsch = [], []
    for seite, anker in ziele:
        lage = _messen(f"{seite}#{anker}", breite, "document.readyState === 'complete'",
                       "() => (" + _ANKER_LAGE + ")(" + repr(anker) + ")", vorab=_SPRUNG_MERKEN)
        if lage is None:          # manche Ziele gibt es nur in bestimmten Zuständen (#le-block)
            continue
        gemessen.append((seite, anker))
        passt = lage["ziel"] - lage["karte"] + 80 <= lage["hoehe"] - lage["nav"]
        oben = lage["karte"] if passt else lage["ziel"]
        if lage["ziel"] < lage["nav"]:                      # verdeckt von der Kopfleiste
            falsch.append((seite, anker, lage))
        elif lage["ende"] and lage["y"] > 0:                # Seite zu Ende: tiefer liegen ist erlaubt
            continue
        elif lage["y"] > 0 and not (lage["nav"] <= oben <= lage["nav"] + 16):
            falsch.append((seite, anker, lage))
    assert not falsch, falsch
    assert len(gemessen) >= 8 and ("/einrichtung", "step-1") in gemessen, gemessen


@pytest.mark.parametrize("pfad, bereich", [("/einrichtung", "#step-5"), ("/relay", "main")])
def test_lernmodus_beschriftungen_buendig(anlage, pfad, bereich):
    """„Minuten“ darf nicht höher stehen als „Bereich“ (<br> + margin). Je Feldzeile liegen
    alle Beschriftungen über Feldern auf einer Höhe — in der Einrichtung und auf der Seite Relay."""
    m = _messen(pfad, 1280, "document.readyState === 'complete'", """() =>
      [...document.querySelectorAll('BEREICH .feldzeile')].map(z =>
        [...z.querySelectorAll('label[for]')].map(l => Math.round(l.getBoundingClientRect().top)))"""
                .replace("BEREICH", bereich))
    assert len(m) == 2, m
    for zeile in m:
        assert len(zeile) == 2 and max(zeile) - min(zeile) <= 1, m


def test_keine_beschriftung_mit_zeilenumbruch_davor_im_feld():
    """<label>…</label><br> über einem Feld setzt die Beschriftung höher als eine mit display:block
    daneben. Beschriftete Feldzeilen sind .feldzeile mit display:block-Beschriftungen."""
    funde = [f"{p.name}:{nr}" for p in VORLAGEN.glob("*.html")
             for nr, z in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"</label>\s*<br", z)]
    assert not funde, funde


_PFX_ABLAUF = """async () => {
  const btn = document.getElementById('tls-pfx-btn');
  const vorher = btn.disabled;
  const dt = new DataTransfer();
  dt.items.add(new File([new Uint8Array([48, 130])], 'relay.pfx'));
  const inp = document.getElementById('tls-pfx-datei');
  inp.files = dt.files;
  let gesendet = 0;
  window.fetch = async (url, opt) => { gesendet++; return new Response(JSON.stringify({ok: true,
      hostnames: ['relay.firma.at'], not_after: '2027-01-01T00:00:00+00:00', aussteller: 'CN=Firmen-CA',
      aussteller_name: 'Firmen-CA', oeffentlich: false, warnung: '', fingerabdruck: 'AB:CD:EF'}), {status: 200}); };
  inp.dispatchEvent(new Event('change'));
  const nachWahl = {gesendet, disabled: btn.disabled};
  btn.click();
  await new Promise(r => setTimeout(r, 200));
  return {vorher, nachWahl, gesendet,
          status: document.querySelector('[data-tls-status]').textContent,
          ergebnis: document.getElementById('tls-pfx-result').textContent};
}"""


def test_pfx_import_erst_auf_knopf_statuszeile_und_ca_hinweis(anlage):
    """Der Import startet erst auf Knopfdruck (nicht bei der Dateiauswahl), die Statuszeile folgt dem
    Import (nicht „Kein Zertifikat“), und das Ergebnis sagt, dass die interne CA verteilt werden muss."""
    m = _messen("/einstellungen", 1280, "document.readyState === 'complete'", _PFX_ABLAUF)
    assert m["vorher"] is True, m                                   # Knopf gesperrt ohne Datei
    assert m["nachWahl"] == {"gesendet": 0, "disabled": False}, m   # Wahl lädt NICHT hoch
    assert m["gesendet"] == 1, m                                    # erst der Knopf
    assert "relay.firma.at" in m["status"] and "Kein Zertifikat" not in m["status"], m
    assert "Firmen-CA" in m["ergebnis"] and "Verteile diese CA" in m["ergebnis"], m
    # Darf man die Browserwarnung übergehen? Ja, nach Vergleich — mit Fingerabdruck.
    assert "Bis die CA verteilt ist" in m["ergebnis"] and "AB:CD:EF" in m["ergebnis"], m
    assert "für die Einrichtung fortfahren" in m["ergebnis"], m


# Nach „Testmail senden“, „Gerät eintragen“, dem Entra-Login (Rückadresse eingefügt) usw. darf
# /einrichtung nicht wieder bei Schritt 1 stehen. Jede Aktion endet in location.reload(); die Adresse
# trägt noch den Anker vom Einstieg (#step-1 aus „Jetzt ändern“/Anmeldung), und ankersprungEinrichten
# (common.js) springt beim Laden zum Anker — das überschriebe die Rücksprung-Position des Browsers.
# Deshalb im gemeinsamen common.js: beim Neuladen/Zurück kein Ankersprung, der Browser stellt die
# Stelle wieder her (EIN Mechanismus, keine eigene Zwischenlösung im Relay).
_AKTIONEN = {
    "testmail": ("step-6", """() => { document.getElementById('testmail-btn').click(); }""",
                 {"ok": True, "zeit": "2026-12-03T10:00:00+00:00"}),
    "geraet": ("step-5", """() => { document.querySelector('#step-5 button[onclick^="geraetHinzufuegen"]').click(); }""",
               {"ok": True}),
    "entra": ("step-3", """() => { document.getElementById('paste').style.display = '';
                 const e = document.getElementById('paste-url');
                 e.focus(); e.value = 'http://localhost/?code=abc&state=xyz';
                 e.dispatchEvent(new Event('input')); }""", {"ok": True, "app_id": "0000"}),
}


@pytest.mark.parametrize("aktion", list(_AKTIONEN))
def test_nach_einer_aktion_bleibt_die_ansicht_beim_schritt(anlage, aktion):
    import json
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    karte, ausloesen, antwort = _AKTIONEN[aktion]
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="https://testserver")

    def weiter(route):
        r = c.get(route.request.url.replace("https://testserver", ""))
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    lage = """(k) => { const n = document.querySelector('nav').getBoundingClientRect().bottom;
                       const r = document.getElementById(k).getBoundingClientRect();
                       return {nav: n, oben: r.top, unten: r.bottom, hoehe: innerHeight, y: scrollY}; }"""
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einrichtung#step-1")
            seite.wait_for_function("document.readyState === 'complete'")
            seite.wait_for_timeout(300)
            seite.evaluate(f"""() => {{
              document.getElementById({karte!r}).scrollIntoView();
              window.fetch = async () => new Response({json.dumps(json.dumps(antwort))}, {{status: 200, headers: {{"content-type": "application/json"}}}});
            }}""")
            seite.mouse.move(5, 5)                        # Nutzer „rollt“ nicht — wie nach Mausklick
            with seite.expect_navigation(wait_until="load", timeout=10000):
                seite.evaluate(ausloesen)
            seite.wait_for_timeout(400)
            m = seite.evaluate(lage, karte)
            b.close()
    finally:
        app.dependency_overrides.clear()
    # Die Karte, in der gearbeitet wurde, steht im Bild: Kopf in der oberen Hälfte, oder — am Seitenende,
    # wenn der Browser die Stelle wiederherstellt (common.js) — ganz sichtbar.
    assert m["unten"] > m["nav"] and (m["oben"] < m["hoehe"] / 2 or m["unten"] <= m["hoehe"]), (aktion, m)


def test_dashboard_kennzeichnet_testmails_als_nicht_gezaehlt(anlage):
    """Kachel „Zugestellt 0“ und darunter in der Tabelle eine zugestellte Testmail verwirren ohne
    Erklärung. Testmails zählen bewusst nicht — das steht an der Kachelreihe und an der Zeile."""
    import mail_audit
    mail_audit.log_event(sender="scanner@firma.at", recipients=["chefin@firma.at"],
                         subject="Testmail vom EXO SMTP Relay", message_id="<t@x>", action="relay",
                         quelle=mail_audit.testmail_quelle("10.1.5.30"), tls=True)
    # Kacheln (/api/dashboard) und Tabelle (/api/einlieferungen) kommen aus zwei Abrufen: auf beide warten.
    m = _messen("/", 1280, "document.getElementById('k-zugestellt').textContent !== '–'"
                " && !document.getElementById('ereignis-body').textContent.includes('Wird geladen')", """() => ({
      zugestellt: document.getElementById('k-zugestellt').textContent,
      hinweis: (document.getElementById('zaehler-ohne-testmail') || {}).textContent || '',
      zeilen: [...document.querySelectorAll('#ereignis-body tr')].map(z => z.textContent)})""")
    assert m["zugestellt"] == "32", m["zugestellt"]                    # die Testmail zählt nicht mit
    assert "Testmails" in m["hinweis"] and "nicht in die Zahlen" in m["hinweis"], m["hinweis"]
    test = [z for z in m["zeilen"] if "Testmail (" in z]
    assert test and all("Testmail, nicht gezählt" in z for z in test), test
    assert not any("nicht gezählt" in z for z in m["zeilen"] if "Testmail (" not in z)


_KONSOLE = """() => { const p = document.getElementById('conn-output'); if (!p) return null;
  p.textContent = '[RELAY-SETUP] Connector angelegt\\n[OK] Fertig.'; p.style.display = '';
  let g = p, grund = 'rgba(0, 0, 0, 0)';
  while (g && (grund === 'rgba(0, 0, 0, 0)' || grund === 'transparent')) { grund = getComputedStyle(g).backgroundColor; g = g.parentElement; }
  return {farbe: getComputedStyle(p).color, grund: grund}; }"""


@pytest.mark.parametrize("thema", ["light", "dark"])
def test_connector_protokoll_ist_lesbar(anlage, thema):
    """„[RELAY-SETUP] … [OK] Fertig.“ darf nicht in sehr hellem Grau auf Weiß stehen — .log-pre ist für
    die dunkle Konsolenfläche (.log-wrap) gebaut, die deshalb dazugehört. Gemessen auf
    /einstellungen; dass JEDES Protokollfeld (auch Einrichtung Schritt 4) dieselbe Klasse trägt, prüft
    test_jedes_connector_protokoll_auf_der_konsolenflaeche (kein Skip: die CI-Wache wertet Skips als Fehler)."""
    pfad = "/einstellungen"
    m = _messen(pfad, 1280, "document.readyState === 'complete'", _KONSOLE, thema)
    assert m is not None, "Connector-Protokoll fehlt auf " + pfad
    hell, dunkel = sorted((_leucht(m["farbe"]), _leucht(m["grund"])), reverse=True)
    assert (hell + 0.05) / (dunkel + 0.05) >= 4.5, (pfad, thema, m)


def test_jedes_connector_protokoll_auf_der_konsolenflaeche():
    vorlagen = Path(__file__).resolve().parents[1] / "app" / "webui" / "templates"
    funde = {f.name: re.findall(r'<pre id="conn-output" class="([^"]*)"', f.read_text(encoding="utf-8"))
             for f in vorlagen.glob("*.html") if 'id="conn-output"' in f.read_text(encoding="utf-8")}
    assert set(funde) == {"einrichtung.html", "einstellungen.html"}, funde
    assert all(k == ["log-wrap log-pre"] for k in funde.values()), funde


@pytest.mark.parametrize("breite, hoehe", [(1366, 768), (393, 851)])
def test_anmeldefelder_so_breit_wie_der_knopf(breite, hoehe):
    """„Benutzername“ und „Passwort“ sind so breit wie der Knopf „Anmelden“ (nicht fest 200px neben
    einem 100 % breiten Knopf)."""
    m = _messen("/auth/login", breite, "document.readyState === 'complete'", """() => {
      const w = id => document.getElementById(id).getBoundingClientRect();
      const k = document.querySelector('button[onclick="localLogin()"]').getBoundingClientRect();
      return {user: [w('local-user').left, w('local-user').width], pw: [w('local-pw').left, w('local-pw').width],
              knopf: [k.left, k.width], seite: [document.documentElement.scrollWidth, innerWidth]}; }""", hoehe=hoehe)
    for feld in ("user", "pw"):
        assert abs(m[feld][1] - m["knopf"][1]) <= 1 and abs(m[feld][0] - m["knopf"][0]) <= 1, (breite, feld, m)
    assert m["seite"][0] <= m["seite"][1], m


@pytest.fixture
def seiten_lesen_dieselben_werte(anlage, einstellungen, monkeypatch):
    """Die Seiten lesen über settings_store.get_all, die Fixture `einstellungen` ersetzt nur get —
    ohne das sähe /einrichtung keinen Hostnamen (Schritt 2 „Nicht konfiguriert“, kein Let's Encrypt)."""
    import settings_store
    monkeypatch.setattr(settings_store, "get_all", lambda: {**settings_store.DEFAULTS, **einstellungen})
    return einstellungen


@pytest.mark.parametrize("pfad", ["/einrichtung", "/einstellungen", "/aktualisierung"])
def test_speicherhinweis_nennt_jeden_abschnitt_eindeutig(seiten_lesen_dieselben_werte, pfad):
    """Nach Änderungen an Let's Encrypt (Einrichtung Schritt 2) darf der schwebende Hinweis nicht
    „Noch nicht gespeichert: Hostname“ melden — common.js nimmt ohne data-wache-label die Überschrift
    des Schritts, und die ist für beide Knöpfe „Hostname“.
    Gemessen wird mit DERSELBEN Funktion wie die Leiste (_wacheLabel aus common.js)."""
    m = _messen(pfad, 1280, "document.readyState === 'complete' && typeof _wacheLabel === 'function'",
                "() => [...document.querySelectorAll('[data-wache]')].map(b => [b.id, _wacheLabel(b)])")
    namen = [n for _, n in m]
    assert m and all(namen) and len(set(namen)) == len(namen), m
    if pfad != "/aktualisierung":
        assert ["le-btn", "Let's Encrypt"] in m, m


def test_haken_automatisch_erneuern_kommt_mit_dem_dns_provider(seiten_lesen_dieselben_werte):
    """DNS-01 ohne Provider sperrt und leert den Haken. Mit einem Provider (z. B. IONOS) wird er
    bedienbar und darf nicht leer bleiben — „Speichern“ schriebe sonst „aus“. Er zeigt wieder den
    gespeicherten Wert (ab Werk an), und gesperrt wird er nicht mitgespeichert."""
    seiten_lesen_dieselben_werte.update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "", "LE_AUTO_RENEW": True})
    m = _messen("/einstellungen", 1280, "document.readyState === 'complete'", """() => {
      const h = document.getElementById('LE_AUTO_RENEW'), s = document.getElementById('DNS01_PROVIDER');
      const vor = [h.checked, h.disabled];
      s.value = [...s.options].map(o => o.value).find(v => v);
      s.dispatchEvent(new Event('change', {bubbles: true}));
      const nach = [h.checked, h.disabled];
      s.value = ''; s.dispatchEvent(new Event('change', {bubbles: true}));
      let gesendet = null;
      window.postJSON = async (url, daten) => { gesendet = daten; return {ok: true}; };
      speichern('le-btn', LE_FELDER);
      return {vor, nach, gesperrt_gesendet: gesendet && ('LE_AUTO_RENEW' in gesendet)}; }""")
    assert m == {"vor": [False, True], "nach": [True, False], "gesperrt_gesendet": False}, m


@pytest.mark.parametrize("breite", [1280, 393])
def test_rechte_vor_der_microsoft_anmeldung_vollstaendig(seiten_lesen_dieselben_werte, breite):
    """Die Rechte stehen vor dem Knopf in einem Aufklapper, der sagt, was darin steht. Aufgeklappt darf die Liste nicht mit „mehr“ enden — genau sie will ein Admin vor der Zustimmung prüfen. Gemessen nachdem der Kürzer (common.js, beim Sichtbarwerden)
    gelaufen ist: jede Zeile sichtbar, nichts abgeschnitten, kein „mehr“."""
    m = _messen("/einrichtung", breite, "document.readyState === 'complete'", """() => new Promise(fertig => {
      const klappe = document.getElementById('login-rechte');
      const box = klappe.querySelector('.hint');
      const vorher = {titel: klappe.querySelector('summary').textContent.trim(),
                      vor_dem_knopf: !!(klappe.compareDocumentPosition(document.querySelector('#login-block button')) & 4)};
      klappe.open = true;
      box.scrollIntoView();
      setTimeout(() => {
        const b = box.getBoundingClientRect();
        fertig({...vorher, zeilen: [...box.querySelectorAll('li')].map(l => l.getClientRects().length > 0
                         && l.getBoundingClientRect().bottom <= b.bottom + 1),
                abgeschnitten: box.scrollHeight - box.clientHeight,
                // Der Kürzer (common.js) hängt seinen Schalter direkt dahinter an
                mehr: !!(box.nextElementSibling && box.nextElementSibling.classList.contains('hint-toggle')),
                zustand: box.dataset.clamp || ''});
      }, 900); })""")
    # ≤ 8 px: Rundung der Schriftmetrik (CI-Runner: 2 px); gekürzt fehlen ganze Zeilen (rund 100 px)
    assert m["titel"] == "Welche Rechte fragt Microsoft ab?" and m["vor_dem_knopf"], m
    assert len(m["zeilen"]) == 4 and all(m["zeilen"]) and m["abgeschnitten"] <= 8 and not m["mehr"], m


def test_protokoll_leiste_sichtbar_und_seite_weit(anlage):
    """Protokollseite: sichtbare Leiste statt Umbruch, Seite weit wie im Gateway.
    1. Die horizontale Bildlaufleiste ist eine feste (12px, style.css), keine Überlagerungs-Leiste.
    2. Wächst die Suche darüber, folgt die Höhe des Kastens: Er passt weiter ins Fenster bzw. hat die
       Mindesthöhe — gälte die Höhe nur beim Laden, rutschten Kasten und Leiste unter den Rand.
    3. Die Seite ist weit (main.weit), lange Zeilen haben mehr Platz."""
    m = _messen("/log", 1600, "document.readyState === 'complete'", """() => new Promise(fertig => {
      const w = document.getElementById('logWrap'), pre = document.getElementById('logPre');
      pre.textContent = '09:48:02 INFO pkce: PKCE-Token-Austausch erfolgreich, Rechte im Token: ' + 'x'.repeat(400);
      const vorher = w.getBoundingClientRect().height;
      document.getElementById('searchResults').style.display = '';
      document.getElementById('searchPre').textContent = 'Treffer\\n'.repeat(40);
      setTimeout(() => {
        const r = w.getBoundingClientRect(), oben = r.top + scrollY;
        // Playwright startet Chromium mit --hide-scrollbars: die Leiste selbst ist nicht messbar,
        // ihr Stil schon (feste statt Überlagerungs-Leiste, style.css wie im Gateway).
        fertig({leiste: getComputedStyle(w, '::-webkit-scrollbar').height, ueberlauf: w.scrollWidth > w.clientWidth,
                vorher, hoehe: r.height,
                // _resizeLog: Fensterhöhe minus Oberkante minus 20, mind. 200 — und nie unter min-height aus style.css
                soll: Math.max(parseFloat(getComputedStyle(w).minHeight) || 0, 200, innerHeight - oben - 20),
                main: document.querySelector('main').getBoundingClientRect().width,
                weit: document.querySelector('main').classList.contains('weit')});
      }, 400); })""", hoehe=900)
    assert m["ueberlauf"] and m["leiste"] == "12px", m
    assert m["hoehe"] < m["vorher"] and abs(m["hoehe"] - m["soll"]) <= 2, m
    assert m["weit"] and m["main"] > 1200, m


def test_protokoll_kopieren_nimmt_den_eigenen_kasten(anlage):
    """Abgleich der Protokollseite mit dem Gateway: Die Suchergebnisse haben einen eigenen
    Kopieren-Knopf, und er kopiert die Treffer — nicht das Live-Protokoll."""
    m = _messen("/log", 1280, "document.readyState === 'complete'", """() => new Promise(fertig => {
      let kopiert = null;
      Object.defineProperty(navigator, 'clipboard', {value: {writeText: async t => { kopiert = t; }}});
      document.getElementById('logPre').textContent = 'LIVE-ZEILE';
      document.getElementById('searchResults').style.display = '';
      document.getElementById('searchPre').textContent = 'TREFFER-ZEILE';
      document.getElementById('btnKopierenSuche').click();
      setTimeout(() => fertig({kopiert, knopf: document.getElementById('btnKopierenSuche').textContent}), 200); })""")
    assert m == {"kopiert": "TREFFER-ZEILE", "knopf": "kopiert ✓"}, m


def test_protokoll_kopieren_meldet_sich_auch_ohne_antwort_der_zwischenablage(anlage):
    """Antwortet die Zwischenablage nie (offene Berechtigungsabfrage), zeigt der Knopf trotzdem sofort
    eine Rückmeldung und markiert nach kurzer Zeit den Text — er bleibt nicht stumm."""
    m = _messen("/log", 1280, "document.readyState === 'complete'", """() => new Promise(fertig => {
      // Der Live-Stream ist im Test abgeschaltet; nach zwei Fehlversuchen lüde die Seite neu (~6 s).
      wiederverbinden = function () {};
      Object.defineProperty(navigator, 'clipboard', {value: {writeText: () => new Promise(() => {})}});
      document.getElementById('searchResults').style.display = '';
      document.getElementById('searchPre').textContent = 'TREFFER-ZEILE';
      const b = document.getElementById('btnKopierenSuche');
      b.click();
      const sofort = b.textContent;
      let spaeter = null, markiert = null;
      setTimeout(() => { spaeter = b.textContent; markiert = String(window.getSelection()); }, 2300);
      // Muss der Nutzer noch selbst kopieren, bleibt die Rückmeldung länger stehen (8 s, nicht 2,5 s).
      setTimeout(() => fertig({sofort, spaeter, markiert, nachVier: b.textContent}), 6000); })""")
    assert m["sofort"] != "Treffer kopieren", m
    assert m["spaeter"] == "markiert — jetzt kopieren" and m["markiert"] == "TREFFER-ZEILE", m
    assert m["nachVier"] == "markiert — jetzt kopieren", m


def test_aktualisierung_kopieren_meldet_jeden_ausgang():
    """Der Kopieren-Knopf im Aktualisierungsdialog meldet sich sofort, und schlägt auch der Ersatzweg
    fehl (execCommand liefert false oder wirft), sagt er das — statt stumm zu bleiben oder „Kopiert!“
    zu zeigen."""
    text = (VORLAGEN / "aktualisierung.html").read_text(encoding="utf-8")
    rumpf = text.split("function _aktKopieren(btn) {", 1)[1].split("\n}\n", 1)[0]
    assert "btn.textContent = 'kopiere …'" in rumpf.split("const ersatz", 1)[0]
    assert "ok = document.execCommand('copy')" in rumpf and "nicht kopiert" in rumpf
