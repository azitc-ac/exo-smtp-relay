"""Dashboard und Geräteseite passen bei 1280 px, ohne umzubrechen oder abzuschneiden.

ANLASS (2026-10-13): Bei 1280 px brach die Kachel „davon mit TLS" den Wert
„25 (78 %)" dreizeilig um (36px-Schrift in einer Sechstel-Kachel von 960px),
und die Gerätetabellen (min-width 820–980px) liefen in `main` mit 960px
Höchstbreite über — die letzte Spalte stand abgeschnitten im Rollbereich.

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
BREITE_SEITEN = ("dashboard.html", "relay.html")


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
                assert p.name in BREITE_SEITEN, f"{p.name}: Tabelle {max(breiten)}px, Seite nicht weit"


def test_tls_anteil_steht_nicht_im_kachelwert():
    text = (VORLAGEN / "dashboard.html").read_text(encoding="utf-8")
    zeile = next(z for z in text.splitlines() if "getElementById('k-tls').textContent" in z)
    assert "%" not in zeile, zeile


# ── Messung im Browser ───────────────────────────────────────────────────────

class _Sitzung:
    def __init__(self, ip, tls):
        self.peer = (ip, 1)
        self.ssl = {"cipher": ("x",)} if tls else None


class _Umschlag:
    def __init__(self, empfaenger):
        self.mail_from, self.rcpt_tos = "drucker@firma.de", list(empfaenger)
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
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"chefin@firma.de"})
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
            None, _Sitzung(f"10.1.5.3{k % 5}", k < 25), _Umschlag(["chefin@firma.de"])))
    relay_hosts.merke_abweisung("192.168.77.200", "unbekannt@lieferant-mit-langem-namen.de",
                                ["chefin@firma.de"], "Gerät nicht in der Liste")


_MESSUNG = """() => ({
  werte: [...document.querySelectorAll('.stat-value')].map(e => [e.id, e.textContent,
          Math.round(e.getBoundingClientRect().height),
          parseFloat(getComputedStyle(e).lineHeight) || 1.2 * parseFloat(getComputedStyle(e).fontSize)]),
  tabellen: [...document.querySelectorAll('table')].map(t => [
          t.querySelector('th') ? t.querySelector('th').textContent : '?',
          t.scrollWidth, t.parentElement.clientWidth]),
  seite: [document.documentElement.scrollWidth, innerWidth],
})"""


def _messen(pfad: str, breite: int, warte_js: str, messung: str = _MESSUNG, thema: str | None = None):
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="https://testserver")

    def weiter(route):
        r = c.get(route.request.url.replace("https://testserver", ""))
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:                  # Chromium nicht installiert
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page(viewport={"width": breite, "height": 900}, device_scale_factor=1.5)
            seite.route("https://testserver/**", weiter)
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


# 0.2.59-beta: Warnkasten „komplette Adresse aus der Adressleiste“ — 393 px, hell und dunkel.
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
    // die Box ist dann mittig, der Text darin steht oben (die erste Fassung dieses Tests übersah das).
    const r = document.createRange(); r.selectNodeContents(s);
    const sb = r.getBoundingClientRect();
    return [s.id || '?', Math.round(Math.abs(sb.top + sb.height / 2 - km))];
  });
})"""


@pytest.mark.parametrize("pfad", ["/einstellungen", "/einrichtung"])
def test_ergebnistext_steht_mittig_neben_den_knoepfen(pfad):
    """Abnahme Alex 02.12.2026 (0.2.69-beta): Neben „Verbindung testen“ (Einstellungen → TLS, DNS-01)
    stand „Verbunden — 4 Zone(n) …“ oben statt mittig, ebenso „Fenster zeigt eine Fehlerseite?
    Adresse hier einfügen“ neben „Jetzt anmelden →“ (Einrichtung, Schritt 3). Alex: „vertikal
    zentriert, in all diesen Fällen“. Jede sichtbare Knopfzeile: Mitte von Text bzw. Link = Mitte
    des Knopfs (±2 px)."""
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
    """Abnahme Alex 02.12.2026 (0.2.69-beta): Beim Klick auf „Zertifikat über DNS-01 ausstellen“ war das
    Ergebnis von „Verbindung testen“ kurz weg und kam wieder — „als ob neu getestet würde“. Ausstellen
    speichert zuerst; der Hinweis „✓ gespeichert“ der Speicher-Wache stand direkt hinter „Speichern“
    und schob alles Folgende um 77 px. Jede Knopfzeile mit Wache: nach dem Speichern bewegt sich nichts."""
    import settings_store
    settings_store.update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos", "PUBLIC_HOSTNAME": "relay.firma.de"})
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


_ANKER_LAGE = """z => new Promise(fertig => setTimeout(() => {
  const nav = document.querySelector('nav').getBoundingClientRect().bottom;
  const el = document.getElementById(z);
  if (!el || !el.getClientRects().length) return fertig(null);
  const karte = el.closest('.wizard-step, .settings-card, .card') || el;
  fertig({nav, karte: karte.getBoundingClientRect().top, ziel: el.getBoundingClientRect().top,
          hoehe: innerHeight, y: scrollY,
          ende: scrollY >= document.documentElement.scrollHeight - innerHeight - 16});
}, 600))"""


@pytest.mark.parametrize("breite", [1280, 393])
def test_ankersprung_zeigt_die_karte_ab_ihrem_kopf(breite):
    """Kunden-Klicktest M8 (03.12.2026): Nach der Anmeldung (/einrichtung#step-1) und bei
    /einstellungen#tls lag die Überschrift unter der festen Kopfleiste. Lösung und Prüfung wie im
    Gateway (test_ui_browser.py test_ankersprung_zeigt_die_karte_ab_ihrem_kopf). Geschwister-Suchlauf als
    Test: JEDES verlinkte Ankerziel der Oberfläche wird angesprungen."""
    import settings_store
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    ziele = _ankerziele()
    assert ("/einrichtung", "step-1") in ziele and ("/einstellungen", "tls") in ziele, ziele
    gemessen, falsch = [], []
    for seite, anker in ziele:
        lage = _messen(f"{seite}#{anker}", breite, "document.readyState === 'complete'",
                       "() => (" + _ANKER_LAGE + ")(" + repr(anker) + ")")
        if lage is None:          # manche Ziele gibt es nur in bestimmten Zuständen (#le-block)
            continue
        gemessen.append((seite, anker))
        passt = lage["ziel"] - lage["karte"] + 80 <= lage["hoehe"] - lage["nav"]
        oben = lage["karte"] if passt else lage["ziel"]
        if lage["ziel"] < lage["nav"]:                      # verdeckt — der Befund M8
            falsch.append((seite, anker, lage))
        elif lage["ende"] and lage["y"] > 0:                # Seite zu Ende: tiefer liegen ist erlaubt
            continue
        elif lage["y"] > 0 and not (lage["nav"] <= oben <= lage["nav"] + 16):
            falsch.append((seite, anker, lage))
    assert not falsch, falsch
    assert len(gemessen) >= 8 and ("/einrichtung", "step-1") in gemessen, gemessen


def test_schritt5_beschriftungen_buendig(anlage):
    """Kunden-Klicktest M14: „Minuten“ stand höher als „Bereich“ (<br> + margin). Je Feldzeile liegen
    alle Beschriftungen auf einer Höhe."""
    m = _messen("/einrichtung", 1280, "document.readyState === 'complete'", """() =>
      [...document.querySelectorAll('#step-5 .feldzeile')].map(z =>
        [...z.querySelectorAll('label')].map(l => Math.round(l.getBoundingClientRect().top)))""")
    assert len(m) == 2, m
    for zeile in m:
        assert len(zeile) == 2 and max(zeile) - min(zeile) <= 1, m


_PFX_ABLAUF = """async () => {
  const btn = document.getElementById('tls-pfx-btn');
  const vorher = btn.disabled;
  const dt = new DataTransfer();
  dt.items.add(new File([new Uint8Array([48, 130])], 'relay.pfx'));
  const inp = document.getElementById('tls-pfx-datei');
  inp.files = dt.files;
  let gesendet = 0;
  window.fetch = async (url, opt) => { gesendet++; return new Response(JSON.stringify({ok: true,
      hostnames: ['relay.firma.de'], not_after: '2027-01-01T00:00:00+00:00', aussteller: 'CN=Firmen-CA',
      aussteller_name: 'Firmen-CA', oeffentlich: false, warnung: ''}), {status: 200}); };
  inp.dispatchEvent(new Event('change'));
  const nachWahl = {gesendet, disabled: btn.disabled};
  btn.click();
  await new Promise(r => setTimeout(r, 200));
  return {vorher, nachWahl, gesendet,
          status: document.querySelector('[data-tls-status]').textContent,
          ergebnis: document.getElementById('tls-pfx-result').textContent};
}"""


def test_pfx_import_erst_auf_knopf_statuszeile_und_ca_hinweis(anlage):
    """Kunden-Klicktest M22/M18/M19 (03.12.2026): Import startete bei der Dateiauswahl, die Statuszeile
    blieb auf „Kein Zertifikat“, und niemand sagte, dass die interne CA verteilt werden muss."""
    m = _messen("/einstellungen", 1280, "document.readyState === 'complete'", _PFX_ABLAUF)
    assert m["vorher"] is True, m                                   # Knopf gesperrt ohne Datei
    assert m["nachWahl"] == {"gesendet": 0, "disabled": False}, m   # Wahl lädt NICHT hoch
    assert m["gesendet"] == 1, m                                    # erst der Knopf
    assert "relay.firma.de" in m["status"] and "Kein Zertifikat" not in m["status"], m
    assert "Firmen-CA" in m["ergebnis"] and "Verteile diese CA" in m["ergebnis"], m
