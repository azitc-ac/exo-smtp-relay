"""Einstellungen sind in Reiter geteilt; jede Karte liegt in genau einem Reiter, jeder Anker öffnet ihn.

Regeln:
* Jede Karte (`settings-card`) der Einstellungsseite liegt in genau einem Reiterfenster
  (`reiter-fenster`); keine Karte steht daneben, keine zweimal.
* Jedes Reiterfenster hat genau einen Eintrag in der Reiterleiste (`#reiter-…`) und umgekehrt.
* Jeder Anker, der auf die Einstellungen zeigt (`/einstellungen#x` aus anderen Seiten, `#x` auf der
  Seite selbst), hat sein Ziel — und ein Ziel auf der Seite selbst liegt in einem Reiterfenster,
  sonst bliebe es versteckt oder fände sich nie.
* Im Browser: ein alter Anker (`#direkt`) öffnet den Reiter der Karte; ein Reiterwechsel steht in
  der Adresse, damit Neuladen im Reiter bleibt.

Gegenprobe: jede Regel wird an einer veränderten Seite vorgeführt."""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from test_layout_breite import anlage  # noqa: F401 — Beispieldaten, entstehen vor Playwrights Schleife

WURZEL = Path(__file__).resolve().parent.parent
VORLAGEN = WURZEL / "app" / "webui" / "templates"
STATIC = WURZEL / "app" / "webui" / "static"
SEITE = (VORLAGEN / "einstellungen.html").read_text("utf-8")

# Die gewollte Zuordnung. Ändert sie sich, ändert sich dieser Test mit — bewusst.
ERWARTET = {
    "allgemein": ["relay", "tls", "passwort", "betrieb", "stoermeldung"],
    "exo": ["rueckweg", "tenant", "adressen", "connector"],
    "erweitert": ["lastgrenzen", "direkt", "routing", "dkim", "exo-annahme", "proxy"],
}


class _Baum(HTMLParser):
    """Ordnet jeder Karte und jeder Kennung das Reiterfenster zu, in dem sie steht (nur `div`
    zählt für die Verschachtelung)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stapel: list[str | None] = []      # je offenem <div>: Name des Reiters oder None
        self.karten: list[tuple[str, str | None]] = []   # (Kennung, Reiter)
        self.kennungen: dict[str, str | None] = {}
        self.fenster: list[str] = []
        self.leiste: list[str] = []

    def _reiter(self):
        for r in reversed(self.stapel):
            if r:
                return r
        return None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        klassen = (a.get("class") or "").split()
        if tag == "a" and "nav-sub-tab" in klassen:
            self.leiste.append((a.get("href") or "").removeprefix("#reiter-"))
        if a.get("id"):
            self.kennungen.setdefault(a["id"], self._reiter())
        if tag != "div":
            return
        name = None
        if "reiter-fenster" in klassen:
            name = a.get("data-reiter") or "?"
            self.fenster.append(name)
        elif "settings-card" in klassen:
            self.karten.append((a.get("id") or "?", self._reiter()))
        self.stapel.append(name)

    def handle_endtag(self, tag):
        if tag == "div" and self.stapel:
            self.stapel.pop()


def _lesen(text: str) -> _Baum:
    b = _Baum()
    b.feed(text)
    return b


def verstoesse(text: str, andere: dict[str, str] | None = None) -> list[str]:
    b = _lesen(text)
    f: list[str] = []
    for kennung, reiter in b.karten:
        if reiter is None:
            f.append(f"Karte „{kennung}“ steht in keinem Reiterfenster")
    zaehler: dict[str, int] = {}
    for kennung, _ in b.karten:
        zaehler[kennung] = zaehler.get(kennung, 0) + 1
    for kennung, n in zaehler.items():
        if n > 1:
            f.append(f"Karte „{kennung}“ steht {n}-mal da")
    if sorted(b.fenster) != sorted(set(b.fenster)):
        f.append("ein Reiterfenster kommt doppelt vor")
    if sorted(b.leiste) != sorted(b.fenster):
        f.append(f"Reiterleiste {sorted(b.leiste)} passt nicht zu den Fenstern {sorted(b.fenster)}")
    # Seiten-Anker: Ziel vorhanden und in einem Reiterfenster
    for m in re.finditer(r'href="#([A-Za-z][\w-]*)"', text):
        ziel = m.group(1)
        if ziel.startswith("reiter-"):          # wählt einen Reiter, hat bewusst kein Element (kein Sprung)
            if ziel.removeprefix("reiter-") not in b.fenster:
                f.append(f"Anker #{ziel} nennt keinen Reiter")
        elif ziel not in b.kennungen:
            f.append(f"Anker #{ziel} hat auf der Seite kein Ziel")
        elif b.kennungen[ziel] is None:
            f.append(f"Anker #{ziel} liegt in keinem Reiterfenster")
    # Verweise anderer Seiten
    for quelle, inhalt in (andere or {}).items():
        for m in re.finditer(r"/einstellungen#([A-Za-z][\w-]*)", inhalt):
            ziel = m.group(1)
            if ziel not in b.kennungen and f'id="{ziel}"' not in _teilvorlagen():
                f.append(f"{quelle}: /einstellungen#{ziel} hat kein Ziel")
    return f


def _teilvorlagen() -> str:
    return "".join((VORLAGEN / n).read_text("utf-8")
                   for n in ("_letsencrypt.html", "_testmail.html", "_pfx.html"))


def _verweise() -> dict[str, str]:
    d = {}
    for p in sorted(VORLAGEN.glob("*.html")) + sorted(STATIC.glob("*.js")):
        if p.name != "einstellungen.html":
            d[p.name] = p.read_text("utf-8")
    return d


def test_seite_ist_in_ordnung():
    assert verstoesse(SEITE, _verweise()) == []


def test_zuordnung_wie_geplant():
    b = _lesen(SEITE)
    ist: dict[str, list[str]] = {}
    for kennung, reiter in b.karten:
        ist.setdefault(reiter, []).append(kennung)
    assert ist == ERWARTET


def test_dns_felder_haben_genau_einen_speichernknopf(anlage):  # noqa: F811
    """Let's Encrypt und DNS-Provider stehen in einer Karte mit EINEM Speichern-Knopf für alle Felder des Blocks:
    kein Feld hat zwei (die Speicherleiste würde sonst doppelt klicken), keines hat keinen."""
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        html = TestClient(app, base_url="https://testserver").get("/einstellungen").text
    finally:
        app.dependency_overrides.pop(_check_auth, None)
    le = set(re.search(r'id="le-btn" data-wache="([^"]*)"', html).group(1).split(","))
    andere = {f for w in re.findall(r'data-wache="([^"]*)"', html) for f in w.split(",")} - le
    alle = set(json.loads(re.search(r"const LE_FELDER = (\[.*?\]);", html).group(1)))
    assert html.count('data-wache="LE_DOMAIN,') == 1 and not alle & andere, alle & andere
    assert le == alle, (alle - le, le - alle)
    assert {"DNS01_PROVIDER", "DNS01_WARTEN_S", "LE_DOMAIN"} <= le


# ── Gegenprobe ───────────────────────────────────────────────────────────────

def test_gegenprobe_karte_ausserhalb():
    kaputt = SEITE.replace('<div class="reiter-fenster" id="fenster-exo" data-reiter="exo" role="tabpanel" hidden>',
                           '<div id="fenster-exo" data-reiter="exo" role="tabpanel" hidden>')
    assert kaputt != SEITE
    assert any("in keinem Reiterfenster" in s for s in verstoesse(kaputt))


def test_gegenprobe_karte_doppelt():
    kaputt = SEITE.replace('<div class="settings-card" id="betrieb">',
                           '<div class="settings-card" id="relay"><div class="settings-card" id="betrieb">', 1)
    assert kaputt != SEITE
    assert any("-mal da" in s for s in verstoesse(kaputt))


def test_gegenprobe_reiter_ohne_eintrag():
    kaputt = SEITE.replace('href="#reiter-erweitert"', 'href="#reiter-woanders"')
    assert kaputt != SEITE
    assert any("Reiterleiste" in s for s in verstoesse(kaputt))


def test_gegenprobe_anker_ohne_ziel():
    kaputt = SEITE.replace('href="#relay"', 'href="#gibtsnicht"')
    assert kaputt != SEITE
    assert any("#gibtsnicht" in s for s in verstoesse(kaputt))


def test_gegenprobe_verweis_anderer_seite():
    f = verstoesse(SEITE, {"x.html": '<a href="/einstellungen#gibtsnicht">x</a>'})
    assert any("x.html" in s for s in f)


# ── Im Browser ───────────────────────────────────────────────────────────────

@pytest.fixture
def client(anlage):  # noqa: F811
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        yield TestClient(app, base_url="https://testserver")
    finally:
        app.dependency_overrides.pop(_check_auth, None)


@pytest.mark.parametrize("anker,reiter", [("#direkt", "erweitert"), ("#dkim", "erweitert"), ("#exo-annahme", "erweitert"),
                                           ("#reiter-routing", "erweitert"), ("#tls", "allgemein"),
                                           ("#rueckweg", "exo"), ("#letsencrypt", "allgemein"), ("#dns-provider", "allgemein"),
                                           ("#proxy-details", "erweitert"), ("#tenant", "exo"),
                                           ("#reiter-exo", "exo"), ("", "allgemein")])
def test_anker_oeffnet_reiter(client, anker, reiter):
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
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen" + anker)
            sichtbar = seite.eval_on_selector_all(
                ".reiter-fenster", "els => els.filter(e => !e.hidden).map(e => e.dataset.reiter)")
            assert sichtbar == [reiter]
            assert seite.get_attribute(".nav-sub-tab.active", "data-reiter") == reiter
            if anker.startswith("#reiter-") or not anker:
                seite.wait_for_timeout(200)
                assert seite.evaluate("window.scrollY") == 0, "Reiterleiste wäre unter der Kopfleiste verschwunden"
            # Reiterwechsel steht in der Adresse
            seite.click('.nav-sub-tab[data-reiter="exo"]')
            assert seite.url.endswith("#reiter-exo")
            assert seite.is_visible("#rueckweg") and seite.is_hidden("#relay")
        finally:
            b.close()


# ── Tabellen auf Telefonbreite ──────────────────────────────────────────────

def _tabellen_ueberlauf(client, breite: int, rollen_erlaubt_ab: str | None = None) -> list[str]:
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        anfrage = route.request
        r = client.request(anfrage.method, anfrage.url.replace("https://testserver", ""),
                           content=anfrage.post_data_buffer,
                           headers={"content-type": anfrage.headers.get("content-type", "")})
        koerper = r.content
        if rollen_erlaubt_ab:                       # Gegenprobe: die Telefon-Regel greift nie
            koerper = koerper.replace(b"@media (max-width: 600px)", b"@media (max-width: 1px)")
        route.fulfill(status=r.status_code, body=koerper,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": breite, "height": 800})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen#direkt")
            seite.evaluate("""() => { direktAbhaengigZeigen(true);          // Karten wie bei laufendem Direktversand, aufgeklappt
                document.querySelectorAll('#routing details, #dkim details').forEach(d => { d.open = true; }); }""")
            return seite.evaluate("""() => [...document.querySelectorAll('.einst-tabelle')].map(t => {
                const r = t.closest('.tabellen-rollbereich');
                return (r.scrollWidth > r.clientWidth + 1 ? 'rollt: ' : 'passt: ') + t.querySelector('tbody').id;
            })""")
        finally:
            b.close()


@pytest.mark.parametrize("breite", [393, 320])
def test_tabellen_von_routing_und_dkim_passen_auf_telefonbreite(client, breite):
    assert sorted(_tabellen_ueberlauf(client, breite)) == ["passt: dkim-body", "passt: routing-body"]


def test_gegenprobe_ohne_telefonregel_rollen_die_tabellen(client):
    assert all(s.startswith("rollt") for s in _tabellen_ueberlauf(client, 393, rollen_erlaubt_ab="ja"))


# ── Reiterleiste: Pfeile und Rollhinweis aus common.js ───────────────────────

def _leiste(client, breite: int, ohne_aufruf: bool = False) -> dict:
    sync_api = pytest.importorskip("playwright.sync_api")

    def weiter(route):
        anfrage = route.request
        r = client.request(anfrage.method, anfrage.url.replace("https://testserver", ""))
        koerper = r.content
        if ohne_aufruf:                          # Gegenprobe: die Seite ruft die Funktion nicht auf
            koerper = koerper.replace(b"reiterleistenEinrichten);", b"function () {});") \
                             .replace(b"else reiterleistenEinrichten();", b"")
        route.fulfill(status=r.status_code, body=koerper,
                      headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": breite, "height": 800})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen")
            seite.wait_for_timeout(300)
            erg = seite.evaluate("""() => { const ul = document.querySelector('#einst-reiter');
                return {rahmen: !!ul.closest('.nav-sub-rahmen'),
                        pfeile: ul.parentNode.querySelectorAll('.nav-sub-pfeil').length,
                        rollen: ul.dataset.rollen || ''}; }""")
            if not ohne_aufruf and erg["rollen"] in ("rechts", "beides"):
                seite.click('.nav-sub-pfeil[data-richtung="rechts"]')
                seite.wait_for_timeout(600)
                erg["nach_klick"] = seite.evaluate("document.querySelector('#einst-reiter').scrollLeft > 0")
            return erg
        finally:
            b.close()


def test_reiterleiste_bekommt_pfeile_und_rollhinweis_aus_common_js(client):
    erg = _leiste(client, 240)
    assert erg["rahmen"] and erg["pfeile"] == 2, erg
    assert erg["rollen"] == "rechts", f"die Leiste rollt auf 240 px, der Hinweis sagt es: {erg}"
    assert erg.get("nach_klick") is True, "der Pfeil rollt die Leiste"


def test_gegenprobe_ohne_aufruf_gibt_es_keine_pfeile(client):
    erg = _leiste(client, 240, ohne_aufruf=True)
    assert not erg["rahmen"] and erg["pfeile"] == 0, erg


def test_die_beiden_seitenvorlagen_haben_keine_kopie_der_funktion_mehr():
    base = (Path(__file__).resolve().parent.parent / "app/webui/templates/base.html").read_text(encoding="utf-8")
    assert "reiterleistenEinrichten" in base and "_leistenPfeile" not in base, "die Funktion steht nur in common.js"
    js = (Path(__file__).resolve().parent.parent / "app/webui/static/common.js").read_text(encoding="utf-8")
    assert "function reiterleistenEinrichten()" in js and "_leistenPfeile" in js
