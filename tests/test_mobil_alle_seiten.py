"""Jede Seite der Oberfläche auf Telefonbreite — gemessen, nicht fotografiert.

Typische Fehler: Eine Tabelle ragt rechts aus dem Fenster und wird von `main` still
abgeschnitten; Knöpfe per `nowrap` neben einem Text lassen dem Text nur wenige Zeichen.
Zwei Dinge machen sie unsichtbar: Bildschirmfotos ohne Urteil prüfen nichts, und Listen,
die per JavaScript aus einer API entstehen, sind in der Testumgebung leer — eine leere
Liste kann nicht überlaufen.

Deshalb hier: Seitenliste aus den Routen (eine neue Seite wird automatisch mitgeprüft),
Listen mit Beispieldaten gefüllt (Fixture `anlage` aus test_layout_breite), und je Seite
gerendert gemessen:

* bei 393 und 320 px: nichts ragt rechts aus dem Fenster ausser in einem eigenen
  Rollbereich, und kein zusammengequetschter Text neben Knöpfen;
* bei 1024 und 1280 px, hell und dunkel: Knöpfe haben Schrift der Seite, die Höhe ihrer
  Größenklasse und leuchten im Dunkelmodus nicht;
* bei 1280 und 390 px: Einstellungszeilen (Beschriftung über dem Feld, Erklärtext in
  voller Kartenbreite, „mehr“ links, Speichern gleich groß, Kästchen-Zeile).

Die Messungen haben je eine Gegenprobe an einer künstlichen Seite (ohne sie wäre ein
Grün leer).
"""
import json
import re
from pathlib import Path

import pytest
from fastapi.responses import HTMLResponse

from test_layout_breite import anlage  # noqa: F401 — Beispieldaten (Geräte, Einlieferungen, Abweisung)

STYLE = Path(__file__).resolve().parent.parent / "app" / "webui" / "static" / "style.css"
GRENZE_PX = 120
# Ab so vielen Zeilen gilt ein schmaler Textblock als gequetscht.
ZEILEN_MIN = 3
BREITEN = (393, 320)

# Seiten, die keine eigenständige Seite sind oder die man nicht aufrufen darf.
NICHT_AUFRUFEN = {
    "/log/stream": "Server-Sent Events — die Antwort endet nie",
    "/auth/logout": "beendet die Sitzung des Tests",
    "/auth/callback": "Rücksprung von Entra, braucht einen Code",
}
# Seite → Grund; NUR mit Grund. Leer ist der Sollzustand.
BEFUND_AKZEPTIERT: dict[str, str] = {}


def _seiten() -> list[str]:
    from webui.app import ROUTENMODULE
    return sorted({r.path for m in ROUTENMODULE for r in m.router.routes
                   if "GET" in getattr(r, "methods", ()) and getattr(r, "response_class", None) is HTMLResponse
                   and "{" not in r.path and r.path not in NICHT_AUFRUFEN})


@pytest.fixture
def browser(anlage):  # noqa: F811 — die Beispieldaten entstehen VOR Playwrights Ereignisschleife (asyncio.run)
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        yield b
        b.close()


@pytest.fixture
def seiten(anlage):  # noqa: F811
    """Die Seiten, die tatsächlich HTML liefern — ermittelt, nicht gepflegt."""
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        c = TestClient(app, base_url="https://testserver")
        liste = [p for p in _seiten()
                 if (r := c.get(p)).status_code == 200 and r.headers.get("content-type", "").startswith("text/html")]
    finally:
        app.dependency_overrides.clear()
    return liste


def _geoeffnet(browser, pfad, breite, hoehe=900):
    """Kontextmanager-frei: liefert (Kontext, Seite) mit der echten App hinter der Route."""
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="https://testserver")

    def weiter(route):
        if "/log/stream" in route.request.url:
            route.abort()                                 # Live-Protokoll endet nie
            return
        r = c.get(route.request.url.replace("https://testserver", ""))
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    ctx = browser.new_context(viewport={"width": breite, "height": hoehe})
    ctx.route("https://testserver/**", weiter)
    pg = ctx.new_page()
    pg.on("dialog", lambda d: d.dismiss())
    pg.goto("https://testserver" + pfad, wait_until="domcontentloaded", timeout=30000)
    try:
        pg.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass                                              # Seiten mit Dauerabfrage
    pg.wait_for_timeout(300)
    return ctx, pg


def _auf_seite(browser, pfad, breite, messung, arg, themen=None):
    ctx, pg = _geoeffnet(browser, pfad, breite)
    try:
        if not themen:
            return pg.evaluate(messung, arg)
        erg = {}
        for thema in themen:
            pg.evaluate("t => document.documentElement.setAttribute('data-theme', t)", thema)
            pg.wait_for_timeout(50)
            erg[thema] = pg.evaluate(messung, arg)
        return erg
    finally:
        from webui.app import app
        app.dependency_overrides.clear()
        ctx.close()


def _auf_html(browser, html, breite, messung, arg):
    ctx = browser.new_context(viewport={"width": breite, "height": 900})
    try:
        pg = ctx.new_page()
        pg.set_content(f"<html><head><link rel='stylesheet' href='/static/style.css'><style>{STYLE.read_text('utf-8')}</style></head><body><main>{html}</main></body></html>")
        return pg.evaluate(messung, arg)
    finally:
        ctx.close()


# ── Messung: Überlauf und gequetschter Text ──────────────────────────────────

_MESSUNG = """([grenze, zeilenMin]) => {
  const sichtbar = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = e => (e.id ? '#' + e.id : e.tagName.toLowerCase()
                     + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\\s+/).join('.') : ''));
  // a) Abgeschnitten oder seitlich rollend. `main` hat `overflow-x: clip` als
  // Netz (style.css) — die Seite rollt dann nie, zu Breites wird still
  // abgeschnitten und ist unerreichbar. Gemessen wird deshalb nicht die
  // Dokumentbreite, sondern jedes Element in `main`, das rechts aus dem
  // Fenster ragt, ohne in einem EIGENEN Roll-/Schneidebereich zu stecken
  // (.tabellen-rollbereich, wischbare Reiter, Ellipsen). Das Netz von `main`
  // selbst zählt nicht als solcher Bereich.
  const ueberlauf = [];
  const haupt = document.querySelector('main') || document.body;
  const eingeschlossen = e => { for (let p = e.parentElement; p && p !== haupt; p = p.parentElement)
      if (getComputedStyle(p).overflowX !== 'visible') return true; return false; };
  // Gemeldet wird das ÄUSSERSTE Element, das hinausragt (sein Elternelement
  // passt noch) — nicht nur Blätter: Eine Tabelle mit `overflow: hidden`
  // schliesst ihre eigenen Zellen ein, ragt aber selbst hinaus.
  const ragt = e => e.getBoundingClientRect().right > innerWidth + 1;
  for (const e of haupt.querySelectorAll('*')) {
    if (!sichtbar(e) || !ragt(e) || eingeschlossen(e)) continue;
    if (e.parentElement && e.parentElement !== haupt && ragt(e.parentElement)) continue;
    ueberlauf.push(name(e) + ' bis x=' + Math.round(e.getBoundingClientRect().right));
    if (ueberlauf.length >= 5) break;
  }
  if (document.documentElement.scrollWidth > innerWidth + 1)
    ueberlauf.push('Dokument ' + document.documentElement.scrollWidth + ' px breit');
  const gequetscht = [];
  for (const c of document.body.querySelectorAll('*')) {
    const s = getComputedStyle(c);
    if (!s.display.includes('flex') || !s.flexDirection.startsWith('row') || !sichtbar(c)) continue;
    const kinder = [...c.children].filter(sichtbar);
    const knopf = k => k.matches('button, .btn') || k.querySelector('button, .btn');
    if (!kinder.some(knopf)) continue;
    for (const k of kinder) {
      if (knopf(k)) continue;
      const text = (k.innerText || '').trim();
      if (text.length < 12) continue;                       // Kurzbeschriftung, Symbol
      const r = k.getBoundingClientRect();
      if (r.width >= grenze) continue;
      // Schmal allein ist kein Fehler („nur bei Bedarf“ in einer engen Spalte).
      // Gequetscht heisst: der Text bricht auf ZEILEN_MIN+ Zeilen um, oder ein
      // Wort läuft über. Gemessen an der ersten Textzeile (Schrift des Blocks).
      const ks = getComputedStyle(k);
      const zeile = parseFloat(ks.lineHeight) || parseFloat(ks.fontSize) * 1.25;
      const zeilen = Math.round(r.height / zeile);
      if (zeilen < zeilenMin && k.scrollWidth <= k.clientWidth + 1) continue;
      gequetscht.push(name(k) + ' ' + Math.round(r.width) + ' px, ' + zeilen + ' Zeilen: „'
                      + text.replace(/\\s+/g, ' ').slice(0, 40) + '“');
    }
  }
  return {ueberlauf, gequetscht};
}"""

@pytest.mark.parametrize("breite", BREITEN)
def test_keine_seite_laeuft_seitlich_ueber_oder_quetscht_text(browser, seiten, breite):
    befunde = []
    for pfad in seiten:
        m = _auf_seite(browser, pfad, breite, _MESSUNG, [GRENZE_PX, ZEILEN_MIN])
        if (m["ueberlauf"] or m["gequetscht"]) and pfad not in BEFUND_AKZEPTIERT:
            befunde.append(f"{pfad}: " + "; ".join(
                [f"ragt hinaus ({', '.join(m['ueberlauf'])})"] * bool(m["ueberlauf"])
                + [f"gequetscht: {g}" for g in m["gequetscht"]]))
    assert not befunde, f"Bei {breite} px:\n  " + "\n  ".join(befunde)


def test_gegenprobe_ueberlauf_wird_gemessen(browser):
    """Eine künstlich zu breite Tabelle muss die Messung auslösen — sonst ist ihr Grün leer."""
    m = _auf_html(browser, '<table style="width:900px"><tr><td>x</td></tr></table>', 393, _MESSUNG,
                  [GRENZE_PX, ZEILEN_MIN])
    assert m["ueberlauf"], m
    ok = _auf_html(browser, '<div class="tabellen-rollbereich"><table style="width:900px"><tr><td>x</td></tr></table></div>',
                   393, _MESSUNG, [GRENZE_PX, ZEILEN_MIN])
    assert not ok["ueberlauf"], ok


def test_seitenliste_ist_vollstaendig(seiten):
    """Die Ermittlung muss die Hauptseiten finden — sonst prüft der Test still weniger, als er vorgibt."""
    for pfad in ("/", "/relay", "/einrichtung", "/einstellungen", "/backup", "/aktualisierung", "/log"):
        assert pfad in seiten, f"{pfad} fehlt in der ermittelten Seitenliste: {seiten}"


def test_beispieldaten_kommen_an(browser, anlage):  # noqa: F811
    """Ohne gefüllte Listen misst der Test nur leere Platzhalter."""
    ctx, pg = _geoeffnet(browser, "/relay", 393)
    try:
        assert "Kopierer 2. OG Buchhaltung" in pg.content()                    # Name steht im Eingabefeld
        assert "Gerät nicht in der Liste" in pg.inner_text("main")             # abgewiesene Mail in der Liste
    finally:
        from webui.app import app
        app.dependency_overrides.clear()
        ctx.close()


# ── Knöpfe gerendert: eine Linie auf jeder Seite ─────────────────────────────

KNOPF_BREITEN = (1024, 1280)
# Höhe je Größenklasse in px (einzeilige Beschriftung).
KNOPF_HOEHE = {"btn-sm": 22, "btn": 32}
KNOPF_TOLERANZ = 3
KNOPF_AKZEPTIERT: dict[str, str] = {}

_KNOPF_MESSUNG = """([hoehe, toleranz]) => {
  const sichtbar = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = e => (e.id ? '#' + e.id : e.tagName.toLowerCase()
      + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\\s+/).join('.') : ''))
      + ' „' + (e.innerText || e.value || '').trim().slice(0, 25) + '“';
  // Seiten mit eigenem Stylesheet (Add-in-Aufgabenbereich, Self-Service) haben
  // eigene Klassen; die Linie gilt für Seiten mit style.css.
  if (!document.querySelector('link[href*="/static/style.css"]')) return {schrift: [], hoehen: [], leuchtet: []};
  const erste = f => f.split(',')[0].replace(/["']/g, '').trim();
  // Feste Breite für Schlüssel, Kennungen und Konfigurationstext ist Absicht.
  const code = f => /mono|consolas|menlo|courier/i.test(f);
  const seite = erste(getComputedStyle(document.body).fontFamily);
  const hell = farbe => { const m = farbe.match(/\\d+(\\.\\d+)?/g); if (!m) return false;
    const [r, g, b, a] = m.map(Number); if (a === 0 || farbe === 'transparent') return false;
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.6; };
  const dunkel = document.documentElement.getAttribute('data-theme') === 'dark';
  const schrift = [], hoehen = [], leuchtet = [];
  for (const e of document.querySelectorAll('button, input, select, textarea, a.btn, label.btn')) {
    if (!sichtbar(e)) continue;
    const s = getComputedStyle(e);
    if (erste(s.fontFamily) !== seite && !code(s.fontFamily)) schrift.push(name(e) + ': ' + erste(s.fontFamily));
    if (e.classList.contains('btn') && !e.classList.contains('btn-toggle')) {
      const soll = e.classList.contains('btn-sm') ? hoehe['btn-sm'] : hoehe['btn'];
      const ist = Math.round(e.getBoundingClientRect().height);
      if (Math.abs(ist - soll) > toleranz) hoehen.push(name(e) + ': ' + ist + ' px statt ' + soll);
      if (dunkel && hell(s.backgroundColor)) leuchtet.push(name(e) + ': ' + s.backgroundColor);
    }
    if (dunkel && e.type === 'file') {
      const k = getComputedStyle(e, '::file-selector-button').backgroundColor;
      if (hell(k)) leuchtet.push(name(e) + ' Dateiknopf: ' + k);
    }
  }
  return {schrift: schrift.slice(0, 6), hoehen: hoehen.slice(0, 6), leuchtet: leuchtet.slice(0, 6)};
}"""

@pytest.mark.parametrize("breite", KNOPF_BREITEN)
def test_knoepfe_gerendert_einheitlich(browser, seiten, breite):
    befunde = []
    for pfad in seiten:
        if pfad in KNOPF_AKZEPTIERT:
            continue
        erg = _auf_seite(browser, pfad, breite, _KNOPF_MESSUNG, [KNOPF_HOEHE, KNOPF_TOLERANZ], ("light", "dark"))
        for thema, m in erg.items():
            for art, liste in (("fremde Schrift", m["schrift"]), ("Höhe", m["hoehen"]),
                               ("hell im Dunkelmodus", m["leuchtet"])):
                if liste:
                    befunde.append(f"{pfad} [{thema}] {art}: " + "; ".join(liste))
    assert not befunde, f"Bei {breite} px:\n  " + "\n  ".join(befunde)


# ── Einstellungszeilen gerendert: Beschriftung über dem Feld ─────────────────

ZEILEN_BREITEN = (1280, 390)
ZEILEN_TOLERANZ = 3
ZEILEN_AKZEPTIERT: dict[str, str] = {}

_ZEILEN_MESSUNG = """(tol) => {
  const sichtbar = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const text = e => '„' + (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40) + '“';
  if (!document.querySelector('link[href*="/static/style.css"]')) return {oben: [], schmal: [], mehr: [], speichern: [], breit: [], kaestchen: []};
  const oben = [], schmal = [], mehr = [], speichern = [], breit = [], kaestchen = [];
  // Kästchen-Zeile (Beschriftung, dahinter ein Kästchen): Kästchen links neben der
  // Beschriftung auf derselben Höhe, Knöpfe rechts daneben, Erklärtext darunter bündig.
  for (const z of document.querySelectorAll('.settings-row')) {
    const l = z.firstElementChild, k = l && l.nextElementSibling;
    if (!l || l.tagName !== 'LABEL' || !k || !k.matches('input[type=checkbox]')) continue;
    if (!sichtbar(l) || !sichtbar(k)) continue;
    const lr = l.getBoundingClientRect(), kr = k.getBoundingClientRect(), km = (kr.top + kr.bottom) / 2;
    if (km < lr.top - tol || km > lr.bottom + tol || kr.right > lr.left + tol)
      kaestchen.push(text(l) + ': Kästchen nicht links neben der Beschriftung');
    for (const b of z.querySelectorAll(':scope > .btn')) {
      if (!sichtbar(b)) continue;
      const br = b.getBoundingClientRect(), bm = (br.top + br.bottom) / 2;
      if (Math.abs(bm - km) > br.height / 2 || br.left < lr.right - tol)
        kaestchen.push(text(l) + ': Knopf ' + text(b) + ' nicht rechts daneben');
    }
    for (const h of z.querySelectorAll(':scope > .hint')) {
      if (!sichtbar(h)) continue;
      const hr = h.getBoundingClientRect();
      if (hr.top < lr.bottom - tol || Math.abs(hr.left - lr.left) > tol)
        kaestchen.push(text(l) + ': Erklärtext nicht darunter bündig zur Beschriftung');
    }
  }
  // Felder einer Zeile höchstens 560 px (style.css, Feldgrenze).
  for (const f of document.querySelectorAll(':is(.settings-row, .settings-control) > :is(input:not([type=checkbox]):not([type=radio]), select, textarea)')) {
    if (!sichtbar(f)) continue;
    const w = Math.round(f.getBoundingClientRect().width);
    if (w > 560 + tol) breit.push((f.id ? '#' + f.id : f.tagName.toLowerCase()) + ': ' + w + ' px');
  }
  // Ein Knopf in der Zeile behält seine eigene Breite; gestreckt über die ganze
  // Zeile sieht er gesperrt aus wie ein gestrichelter Balken.
  for (const b of document.querySelectorAll(':is(.settings-row, .settings-control) > .btn')) {
    if (!sichtbar(b)) continue;
    const zw = b.parentElement.getBoundingClientRect().width, bw = b.getBoundingClientRect().width;
    if (zw > 300 && bw >= zw - tol) breit.push((b.id ? '#' + b.id : text(b)) + ': Knopf über die ganze Zeile (' + Math.round(bw) + ' px)');
  }
  for (const z of document.querySelectorAll('.settings-row')) {
    const l = z.firstElementChild, f = l && l.nextElementSibling;
    if (!l || l.tagName !== 'LABEL' || l.classList.contains('checkbox-label') || !f
        || f.matches('input[type=checkbox]')) continue;
    if (!sichtbar(l) || !sichtbar(f)) continue;
    if (l.getBoundingClientRect().bottom > f.getBoundingClientRect().top + tol)
      oben.push(text(l) + ' steht neben, nicht über dem Feld');
  }
  // Erklärtexte einer Zeile: in ihr oder direkt unter ihr.
  const hinweise = new Set();
  for (const z of document.querySelectorAll('.settings-row')) {
    z.querySelectorAll('.hint').forEach(h => hinweise.add(h));
    const n = z.nextElementSibling; if (n && n.classList.contains('hint')) hinweise.add(n);
  }
  for (const h of hinweise) {
    if (!sichtbar(h) || getComputedStyle(h).display === 'inline') continue;
    const k = h.closest('.settings-card, .card'); if (!k) continue;
    const ks = getComputedStyle(k), kr = k.getBoundingClientRect();
    const rechts = kr.left + parseFloat(ks.borderLeftWidth) + k.clientWidth - parseFloat(ks.paddingRight);
    const hr = h.getBoundingClientRect();
    if (hr.right < rechts - tol) schmal.push(text(h) + ': endet ' + Math.round(rechts - hr.right) + ' px vor dem Kartenrand');
  }
  for (const t of document.querySelectorAll('.hint-toggle')) {
    const h = t.previousElementSibling;
    if (!sichtbar(t) || !h || !sichtbar(h)) continue;
    const d = Math.round(t.getBoundingClientRect().left - h.getBoundingClientRect().left);
    if (Math.abs(d) > tol) mehr.push('„mehr“ unter ' + text(h) + ': ' + d + ' px eingerückt');
  }
  const groessen = {};
  for (const b of document.querySelectorAll('button, a.btn')) {
    if (!sichtbar(b) || (b.innerText || '').trim() !== 'Speichern' || b.closest('table, .modal, dialog')) continue;
    const h = Math.round(b.getBoundingClientRect().height);
    (groessen[h] = groessen[h] || []).push(b.id ? '#' + b.id : text(b.parentElement));
  }
  if (Object.keys(groessen).length > 1)
    speichern.push(Object.entries(groessen).map(([h, l]) => h + ' px: ' + l.slice(0, 4).join(', ')).join(' | '));
  return {oben: oben.slice(0, 6), schmal: schmal.slice(0, 6), mehr: mehr.slice(0, 6), speichern, breit: breit.slice(0, 6),
          kaestchen: kaestchen.slice(0, 6)};
}"""

@pytest.mark.parametrize("breite", ZEILEN_BREITEN)
def test_einstellungszeilen_gerendert(browser, seiten, breite):
    befunde = []
    for pfad in seiten:
        if pfad in ZEILEN_AKZEPTIERT:
            continue
        m = _auf_seite(browser, pfad, breite, _ZEILEN_MESSUNG, ZEILEN_TOLERANZ)
        for art, liste in (("Beschriftung", m["oben"]), ("Erklärtext schmaler als die Karte", m["schmal"]),
                           ("„mehr“", m["mehr"]), ("Speichern-Knöpfe verschieden groß", m["speichern"]),
                           ("Feld breiter als 560 px", m["breit"]), ("Kästchen-Zeile", m["kaestchen"])):
            if liste:
                befunde.append(f"{pfad} {art}: " + "; ".join(liste))
    assert not befunde, f"Bei {breite} px:\n  " + "\n  ".join(befunde)
