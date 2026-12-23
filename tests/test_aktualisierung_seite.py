"""Aktualisierungsseite: Verfolgen eines Einspielens im Browser (0.2.60-beta).

Gesichert wird: Ein gescheiterter Abruf (kein Netz, 401, eine Anmeldeseite statt JSON, 5xx) darf
die Seite nicht endlos auf „Dienst startet neu …" stehen lassen, während der Tausch längst durch
ist. Der Betreiber soll sehen, was wirklich los ist, statt von Hand neu laden zu müssen.

Geprüft wird im echten Chromium (Playwright; fehlt es, übersprungen) gegen eine nachgestellte
/api/aktualisierung, deren Antworten der Test je Abruf vorgibt. Takt und Fristen setzt der Test
über window.AKT_TEST herunter.
"""
import json
import time

import pytest

from test_oberflaeche import client  # noqa: F401  (Fixture)

ALT, NEU = "0.2.58-beta", "0.2.60-beta"


def _zustand(aktuell=ALT, zustand="laeuft", text="Tausch läuft"):
    return {"ok": True, "aktuell": aktuell, "betriebsart": "windows", "bereit": True, "hinweis": "",
            "offline": False, "ruecknahme_offen": False, "paket": "exo-smtp-relay-<neu>-windows.zip",
            "schluessel": True, "kanal": "beta", "intervall": 0,
            "stand": {"neueste": NEU, "verfuegbar": True},
            "status": {"zustand": zustand, "text": text, "zeit": "2026-11-27T10:00:00Z"},
            "docker": {"image": "x", "befehl": "x"}, "zeit": 0}


ANMELDESEITE = (200, "text/html; charset=utf-8", "<!doctype html><title>Anmelden</title><form>")
NETZ_WEG = None


def _json(d, status=200):
    return (status, "application/json", json.dumps(d))


def _ablauf(monkeypatch, antworten, warte_auf, frist_s=8, ziel=None, zaehler_aus=None):
    """Seite laden (Zustand laeuft → Verfolgen startet), /api/aktualisierung je Abruf aus
    `antworten` (letzte wiederholt sich). Rückgabe: Ergebnis von `warte_auf` und die Zahl der
    Seitenaufrufe (2 = neu geladen)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    import aktualisierung
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    monkeypatch.setattr(aktualisierung, "zustand", lambda: _zustand())
    if ziel:                                       # Neustart wechselt die Adresse (neues Zertifikat)
        import startmenue
        monkeypatch.setattr(startmenue, "ziel_url", lambda: ziel)
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="https://testserver")
    zaehler = zaehler_aus if zaehler_aus is not None else {}
    zaehler.update({"api": 0, "seite": 0, "ziel": 0})

    def weiter(route):
        url = route.request.url.replace("https://testserver:8443", "")
        if url.split("?")[0] == "/api/aktualisierung":
            a = antworten[min(zaehler["api"], len(antworten) - 1)]
            zaehler["api"] += 1
            if a is NETZ_WEG:
                route.abort("connectionrefused")
            else:
                route.fulfill(status=a[0], body=a[2], headers={"content-type": a[1]})
            return
        if url.split("?")[0] == "/aktualisierung":
            zaehler["seite"] += 1
        r = c.get(url)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:                  # Chromium nicht installiert
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page(viewport={"width": 393, "height": 800})
            seite.add_init_script("window.AKT_TEST = {takt: 100, frist: 4000, laufFrist: 3000};")
            seite.route("https://testserver:8443/**", weiter)
            if ziel and not ziel.startswith("https://testserver"):
                def am_ziel(route):
                    if "/aktualisierung" in route.request.url:
                        zaehler["ziel"] += 1
                    route.fulfill(status=200, body="{}", headers={"content-type": "application/json"})
                seite.route(ziel.rstrip("/") + "/**", am_ziel)
            seite.goto("https://testserver:8443/aktualisierung")
            ende = time.time() + frist_s
            ergebnis = None
            while time.time() < ende:
                try:
                    ergebnis = seite.evaluate(warte_auf)
                except Exception:                      # Navigation (Neuladen) läuft gerade
                    ergebnis = None
                if ergebnis or zaehler["seite"] >= 2 or zaehler["ziel"]:
                    break
                seite.wait_for_timeout(100)
            status = ""
            try:
                status = seite.evaluate("document.getElementById('status').textContent")
            except Exception:
                pass
            b.close()
            return ergebnis, zaehler["seite"], status
    finally:
        app.dependency_overrides.clear()


_DIALOG = """() => { const d = document.getElementById('akt-dialog');
  return d && getComputedStyle(d).display !== 'none' ? d.textContent.replace(/\\s+/g, ' ') : null; }"""
_FEHLER = """() => { const s = document.getElementById('status');
  return s && s.classList.contains('error') ? s.textContent.replace(/\\s+/g, ' ') : null; }"""


def test_neue_fassung_meldet_sich_dialog_mit_versionen(monkeypatch):
    """Erst kein Netz, dann die NEUE Fassung — auch wenn deren Status noch „laeuft" sagt
    (Nachbereitung): Abschluss über den Versionsvergleich, Dialog „vALT → vNEU"."""
    dialog, seiten, _ = _ablauf(monkeypatch, [NETZ_WEG, NETZ_WEG, _json(_zustand(NEU, "laeuft", "Nachbereitung"))],
                                _DIALOG)
    assert dialog and "Update erfolgreich" in dialog and f"v{ALT} → v{NEU}" in dialog, dialog
    assert seiten == 1, "ohne Klick auf „Neu laden“ wird nicht neu geladen (wie Gateway)"


def test_anmeldeseite_statt_json_heisst_dienst_ist_da_neu_laden(monkeypatch):
    _, seiten, status = _ablauf(monkeypatch, [NETZ_WEG, ANMELDESEITE], "() => null")
    assert seiten >= 2, f"nicht neu geladen, Status: {status!r}"


def test_401_heisst_dienst_ist_da_neu_laden(monkeypatch):
    _, seiten, status = _ablauf(monkeypatch, [NETZ_WEG, _json({"detail": "Nicht angemeldet"}, 401)], "() => null")
    assert seiten >= 2, f"nicht neu geladen, Status: {status!r}"


def test_dauerhaft_kein_netz_endet_mit_fehlermeldung_und_protokollpfad(monkeypatch):
    fehler, seiten, _ = _ablauf(monkeypatch, [NETZ_WEG], _FEHLER)
    assert fehler and "nicht erreichbar" in fehler and "app.log" in fehler and "neu laden" in fehler, fehler
    assert seiten == 1


def test_dauerhaft_http_500_zeigt_code_und_text(monkeypatch):
    fehler, _, _ = _ablauf(monkeypatch, [_json({"detail": "Status unlesbar"}, 500)], _FEHLER)
    assert fehler and "HTTP 500" in fehler and "Status unlesbar" in fehler, fehler


def test_zurueckgerollt_ist_ein_fehler_kein_erfolg(monkeypatch):
    fehler, _, _ = _ablauf(monkeypatch, [_json(_zustand(ALT, "zurueckgerollt", "neue Fassung kam nicht hoch"))],
                           _FEHLER)
    assert fehler and "kam nicht hoch" in fehler, fehler


_LAUFKASTEN = """() => { const t = document.getElementById('akt-lauf-titel');
  const log = document.getElementById('akt-lauf-log').textContent;
  if (!log) return null;
  const v = getComputedStyle(t, '::before');
  return {zustand: t.dataset.zustand, klasse: t.className, zeichen: v.content, bewegung: v.animationName,
          text: t.textContent.trim(), log: log}; }"""


def test_waehrend_des_laufs_dreht_die_zustandszeile_und_das_protokoll_verdoppelt_nichts(monkeypatch):
    """Laufender Tausch: Zeile des gemeinsamen Musters im Zustand „laedt“ (⟳ dreht), und die
    Protokollzeile sagt „läuft“ nur einmal, auch wenn die API als Ersatztext selbst „läuft“ liefert."""
    box, _, _ = _ablauf(monkeypatch, [_json(_zustand(ALT, "laeuft", "läuft"))], _LAUFKASTEN, frist_s=4)
    assert box, "Lauf-Kasten blieb leer"
    assert box["zustand"] == "laedt" and "statuszeile" in box["klasse"], box
    assert "⟳" in box["zeichen"] and box["bewegung"] == "spin", box
    assert "läuft — läuft" not in box["log"] and "] läuft" in box["log"], box["log"]


def test_protokollzeile_nennt_den_schritt_des_tauschers(monkeypatch):
    box, _, _ = _ablauf(monkeypatch, [_json(_zustand(ALT, "laeuft", "Paket wird geprüft"))], _LAUFKASTEN, frist_s=4)
    assert box and "läuft — Paket wird geprüft" in box["log"], box


def test_endet_der_lauf_mit_fehler_steht_die_zeile_auf_fehler(monkeypatch):
    box, _, _ = _ablauf(monkeypatch, [_json(_zustand(ALT, "zurueckgerollt", "neue Fassung kam nicht hoch"))],
                        """() => { const t = document.getElementById('akt-lauf-titel');
                          return t.dataset.zustand === 'fehler' ? {z: t.dataset.zustand, text: t.textContent} : null; }""")
    assert box and "nicht bestätigt" in box["text"], box


def test_nach_der_frist_ohne_fortschritt_steht_die_zeile_auf_fehler(monkeypatch):
    """Zeitüberschreitung (laufFrist 3 s im Test): nicht für immer „läuft“."""
    box, _, _ = _ablauf(monkeypatch, [_json(_zustand(ALT, "laeuft", "Paket wird geprüft"))],
                        """() => { const t = document.getElementById('akt-lauf-titel');
                          return t.dataset.zustand === 'fehler' ? t.dataset.zustand : null; }""", frist_s=8)
    assert box == "fehler"


def test_neue_fassung_setzt_die_zeile_auf_ok(monkeypatch):
    box, _, _ = _ablauf(monkeypatch, [_json(_zustand(NEU, "ok", "fertig"))],
                        """() => { const t = document.getElementById('akt-lauf-titel');
                          return t.dataset.zustand === 'ok' ? t.textContent : null; }""")
    assert box and "Update erfolgreich" in box, box


def _seite(client, monkeypatch, st):
    import aktualisierung
    from test_oberflaeche import _anmelden
    _anmelden(client)
    monkeypatch.setattr(aktualisierung, "status", lambda: st)
    return " ".join(client.get("/aktualisierung").text.split())


def test_letzter_vorgang_sagt_laeuft_nur_einmal(client, monkeypatch):
    """Nachkontrolle nach dem Tausch (neue Fassung läuft schon, Tauscher schreibt noch „läuft“): Die API
    liefert als Ersatztext selbst „läuft“ — die Zeile darf das Wort nicht verdoppeln."""
    import config
    st = {"zustand": "laeuft", "text": "läuft", "zeit": "2026-12-08T10:00:00Z", "von": ALT, "nach": config.VERSION}
    seite = _seite(client, monkeypatch, st)
    assert "läuft</strong>" in seite and "läuft</strong> — läuft" not in seite
    st["text"] = "Paket wird geprüft"
    assert "läuft</strong> — Paket wird geprüft" in _seite(client, monkeypatch, st)


def test_waehrend_des_laufs_ist_einspielen_gesperrt_und_es_gibt_keinen_zweiten_vorgang(client, monkeypatch):
    """Vom Server aus (nicht aus dem Speicher der Seite): Läuft ein Update, ist der Knopf nach dem
    Neuladen gesperrt, und „Letzter Vorgang“ zeigt nicht denselben Lauf ein zweites Mal."""
    import config
    import aktualisierung
    monkeypatch.setattr(aktualisierung, "tauscher_bereit", lambda art: (True, ""))
    lauf = {"zustand": "laeuft", "text": "Paket wird geprüft", "zeit": "2026-12-08T10:00:00Z", "von": ALT, "nach": NEU}
    seite = _seite(client, monkeypatch, lauf)
    assert 'id="einspielen-btn"' in seite
    knopf = seite[seite.index('id="einspielen-btn"'):].split(">", 1)[0]
    assert "disabled" in knopf, knopf
    assert "Letzter Vorgang" not in seite
    # Gegenprobe: ohne laufendes Update ist der Vorgang sichtbar (Knopf folgt dem Stand der Fassung)
    fertig = {"zustand": "ok", "text": "fertig", "zeit": "2026-12-08T10:00:00Z", "von": ALT, "nach": config.VERSION}
    assert "Letzter Vorgang" in _seite(client, monkeypatch, fertig)


def test_kanalauswahl_zeigt_den_gespeicherten_kanal(client, monkeypatch):
    """Beschriftung „Neueste (…)“ und Auswahl stammen aus derselben Einstellung."""
    import settings_store
    settings_store.update({"UPDATE_KANAL": "beta"})
    try:
        seite = _seite(client, monkeypatch, {"zustand": "ruhe"})
        assert "Neueste (Beta)" in seite
        assert '<option value="beta" selected>' in seite and '<option value="stable" selected>' not in seite
    finally:
        settings_store.update({"UPDATE_KANAL": "stable"})
    assert '<option value="stable" selected>' in _seite(client, monkeypatch, {"zustand": "ruhe"})


def test_fehlergrund_steht_nur_einmal_auf_der_seite(monkeypatch):
    """Statuszeile bleibt knapp, das Protokoll nennt nur das Ende; der Grund steht in der Meldung."""
    text = "neue Fassung kam nicht hoch"
    n, _, _ = _ablauf(monkeypatch, [_json(_zustand(ALT, "zurueckgerollt", text))],
                      "() => document.getElementById('akt-lauf-titel').dataset.zustand === 'fehler' ? "
                      "document.body.innerText.split(%r).length - 1 : null" % text)
    assert n == 1, f"Grund steht {n}-mal auf der Seite"


def test_api_behaelt_die_felder_die_auch_aeltere_seiten_lesen():
    """Die Seite einer ÄLTEREN Fassung pollt nach dem Tausch gegen die NEUE API. Sie liest
    ok, aktuell, status.zustand, status.text — fällt eines weg, hängt sie wieder."""
    import inspect
    import aktualisierung
    quelle = inspect.getsource(aktualisierung.zustand)
    for feld in ('"ok": True', '"aktuell": config.VERSION', '"status": status()'):
        assert feld in quelle, feld


def test_sitzung_ueberlebt_einen_neustart(einstellungen):
    """Die Sitzung hängt NICHT am Prozess. Das Geheimnis steht in
    den Einstellungen (data/), das Merkmal ist signiert und zustandslos — ein Keks von vor dem
    Neustart gilt danach weiter (bis SESSION_TTL oder Kennwortwechsel)."""
    import importlib
    import sitzung
    keks = sitzung.create_session_cookie("admin")
    assert einstellungen.get("SESSION_SECRET"), "Geheimnis nicht in den Einstellungen abgelegt"
    sitzung = importlib.reload(sitzung)                  # neuer Prozess: nichts im Speicher
    assert (sitzung.verify_session_cookie(keks) or {}).get("u") == "admin"


def test_logseite_laedt_neu_wenn_das_stream_token_nach_neustart_ungueltig_ist():
    """Das Stream-Token lebt nur im Speicher des Prozesses. Nach einem Neustart lehnt /log/stream
    es ab, /health antwortet → die Log-Seite lädt neu (neues Token), statt auf „Verbinde…“ zu
    stehen."""
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    c = TestClient(app, base_url="https://testserver")
    zaehler = {"seite": 0, "stream": 0}

    def weiter(route):
        pfad = route.request.url.replace("https://testserver", "").split("?")[0]
        if pfad == "/log/stream":
            zaehler["stream"] += 1
            route.fulfill(status=401, body='{"detail":"Invalid or expired token"}',
                          headers={"content-type": "application/json"})
            return
        if pfad == "/log":
            zaehler["seite"] += 1
        r = c.get(route.request.url.replace("https://testserver", ""))
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            seite = b.new_page()
            seite.add_init_script("window.LOG_TEST = {takt: 100};")
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/log")
            ende = time.time() + 8
            while time.time() < ende and zaehler["seite"] < 2:
                seite.wait_for_timeout(100)
            b.close()
    finally:
        app.dependency_overrides.clear()
    assert zaehler["stream"] >= 2 and zaehler["seite"] >= 2, zaehler


# ── Gleichlauf mit dem Gateway: derselbe Ablauf beim Einspielen in beiden Produkten ─────────────

def _seite_text() -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parent.parent / "app" / "webui" / "templates" / "aktualisierung.html"
            ).read_text(encoding="utf-8")


# Bestandteile des Gateway-Ablaufs (EXO-Signature-Gateway, Vorlage der Aktualisierung) und ihr Gegenstück hier.
GATEWAY_GEGENSTUECKE = {
    "upd-status (Kasten „Update läuft…“ mit Protokoll)": 'id="akt-lauf-log"',
    "upd-modal-title": 'id="akt-dialog-titel"',
    "upd-modal-version": 'id="akt-dialog-version"',
    "upd-modal-fazit": 'id="akt-dialog-text"',
    "upd-modal-details (Protokoll eingeklappt)": 'id="akt-dialog-details"',
    "upd-modal-log": 'id="akt-dialog-log"',
    "upd-modal-copy": 'id="akt-dialog-kopieren"',
    "upd-modal-later": 'id="akt-dialog-spaeter"',
    "upd-modal-reload": 'id="akt-dialog-neu"',
    "_updVorher (vorher nach F5)": "function _aktVorher(",
    "_updClear (Dialog bestätigt)": "/api/aktualisierung/quittieren",
}


def test_ablauf_wie_im_gateway():
    seite = _seite_text()
    fehlt = [g for g, hier in GATEWAY_GEGENSTUECKE.items() if hier not in seite]
    assert not fehlt, f"Gegenstück zum Gateway fehlt: {fehlt}"
    from conftest import gateway_app
    gw = gateway_app()
    if gw:                                            # die Vorlage gibt es dort wirklich (noch)
        # ab Gateway 1.17.115 eine Teilvorlage der Seite „Betrieb“, davor backup.html
        vorlage = next(p for n in ("_betrieb_aktualisierung.html", "backup.html")
                       if (p := gw / "webui" / "templates" / n).is_file())
        backup = vorlage.read_text(encoding="utf-8")
        for g in GATEWAY_GEGENSTUECKE:
            name = g.split(" ", 1)[0]
            assert name in backup, f"Gateway hat {name} nicht mehr — Abgleich anpassen"


def test_netzwerkfehler_steht_sofort_im_protokoll():
    """Ein Netzfehler steht sofort im Protokoll — nicht minutenlang „Dienst startet neu …“ ohne den
    Fehlertext des Browsers."""
    teil = _seite_text().split("if (z.abrufFehler && !z.http) {", 1)[1].split("_aktLetzterKontakt = jetzt;", 1)[0]
    sonst = teil.split("} else {", 1)[1]
    assert "_aktProtokoll(" in sonst and "z.error" in sonst


def test_neue_adresse_nach_dem_neustart_wird_gefunden():
    teil = _seite_text().split("async function _aktZielErreichbar", 1)[1].split("async function _aktPoll", 1)[0]
    assert "mode: 'no-cors'" in teil and "ziel.origin === location.origin" in teil
    poll = _seite_text().split("async function _aktPoll", 1)[1]
    assert poll.index("_aktZielErreichbar()") < poll.index("location.href = neu")


def test_dialog_nach_f5_bis_er_bestaetigt_ist(client, monkeypatch):
    import aktualisierung
    from test_oberflaeche import _anmelden
    _anmelden(client)
    st = {"zustand": "ok", "text": "0.2.67-beta läuft (vorher 0.2.66-beta)", "zeit": "2026-12-01T18:00:00Z",
          "von": "0.2.66-beta", "nach": "0.2.67-beta"}
    monkeypatch.setattr(aktualisierung, "status", lambda: st)
    import config
    monkeypatch.setattr(config, "VERSION", st["nach"])     # der Dialog gehört zur LAUFENDEN Fassung
    assert "_aktErfolg(_aktVorher(" in client.get("/aktualisierung").text
    assert client.post("/api/aktualisierung/quittieren", json={"fassung": st["nach"]}).json()["ok"]
    assert aktualisierung.quittiert() == st["nach"]
    assert "_aktErfolg(_aktVorher(" not in client.get("/aktualisierung").text, "bestätigt: nicht wieder"


def test_nach_dem_dialog_keine_zweite_anzeige_wenn_der_tauscher_nachzieht(client, monkeypatch):
    """Der Dialog kommt, sobald sich die neue Fassung meldet — der Tauscher steht dann evtl. noch auf
    „läuft“. Nach „Neu laden“ darf die Anzeige nicht erneut laufen und der Dialog nicht ein zweites
    Mal kommen (es war nur ein Tausch). Bestätigt wird die Fassung, und ein „läuft“ mit schon
    laufender Zielfassung wird nicht verfolgt."""
    import aktualisierung
    import config
    from test_oberflaeche import _anmelden
    _anmelden(client)
    monkeypatch.setattr(config, "VERSION", "0.2.71-beta")
    st = {"zustand": "laeuft", "text": "Nachkontrolle", "zeit": "2026-12-02T21:43:10Z",
          "von": "0.2.70-beta", "nach": "0.2.71-beta"}
    monkeypatch.setattr(aktualisierung, "status", lambda: st)
    assert client.post("/api/aktualisierung/quittieren", json={"fassung": "0.2.71-beta"}).json()["ok"]
    seite = client.get("/aktualisierung").text
    # Im Code steht der Aufruf genau einmal (einspielen); ein zweiter käme aus der Vorlage (Verfolgen).
    assert seite.count("statusVerfolgen();") == 1, "„läuft“ mit schon laufender Zielfassung wird verfolgt"
    st.update({"zustand": "ok", "text": "0.2.71-beta läuft", "zeit": "2026-12-02T21:43:23Z"})
    assert "_aktErfolg(_aktVorher(" not in client.get("/aktualisierung").text, "Dialog kommt ein zweites Mal"


# ── Stand-Tabelle: Beschriftung und Wert auf einer Höhe ─────────────────────────────────────────

def test_jede_wertzeile_hat_den_versatz_der_beschriftung():
    """Eine Zeile „Beschriftung | Text“ braucht class="wert" (6px wie die Beschriftung neben einem
    Eingabefeld). Gilt für ALLE Vorlagen — die nächste Wertzeile soll nicht wieder springen."""
    import re
    from pathlib import Path
    vorlagen = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
    ohne = []
    for f in vorlagen.glob("*.html"):
        s = f.read_text(encoding="utf-8")
        for m in re.finditer(r'<div class="settings-row"[^>]*>\s*<label[^>]*>.*?</label>\s*<(span|strong|code)([^>]*)>', s, re.S):
            if 'class="wert"' not in m.group(2):
                ohne.append(f"{f.name}:{s[:m.start()].count(chr(10)) + 1}")
    assert not ohne, ohne
    assert ".settings-row > label:first-child + .wert { padding-top: 6px" in _seite_text()


def test_neustart_mit_neuer_adresse_wechselt_dorthin(monkeypatch):
    """Bringt der Neustart ein neues Zertifikat und damit eine neue Adresse, bekäme die alte Seite nur
    noch „Failed to fetch“. Sie muss den Dienst unter der neuen Adresse finden."""
    z = {}
    _ablauf(monkeypatch, [NETZ_WEG], "() => null", ziel="https://relay.azitc.org:8443/", zaehler_aus=z)
    assert z["ziel"] >= 1, z


def test_ohne_neue_adresse_kein_wechsel(monkeypatch):
    """Gegenstück: Ziel = eigene Adresse → kein Sprung, sondern Warten bis zur Fehlermeldung."""
    z = {}
    fehler, _, _ = _ablauf(monkeypatch, [NETZ_WEG], _FEHLER, ziel="https://testserver:8443/", zaehler_aus=z)
    assert z["ziel"] == 0 and fehler and "nicht erreichbar" in fehler
