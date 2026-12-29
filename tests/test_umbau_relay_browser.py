"""Ordnung der Oberfläche im echten Browser: Gesamtzeile und Hinweiskasten der Übersicht, Vermerk an ungenutzten Geräten,
Schalter und Auswahl speichern sofort, Karten des Direktversands, Port 587 mit OAuth, Neustart nach dem Wiederherstellen."""
import json
import re
from urllib.parse import parse_qs, urlparse

import pytest

from test_backup import client, relay  # noqa: F401  (Fixtures: Anmeldung, eigenes Datenverzeichnis samt Einstellungsdatei)


@pytest.fixture
def seite(client, monkeypatch):  # noqa: F811
    """`oeffnen(pfad, antworten)`: echte App in Chromium; `antworten` ersetzt einzelne Schnittstellen {Pfad: dict oder Funktion}."""
    sync_api = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    gesendet = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                         # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")

        def oeffnen(pfad, antworten=None, vorab=""):
            def weiter(route):
                req = route.request
                weg = req.url.replace("https://testserver", "")
                if req.method == "POST":
                    gesendet.append((weg, req.post_data))
                eigen = (antworten or {}).get(weg.split("?")[0])
                if eigen is not None:
                    a = eigen(req) if callable(eigen) else eigen
                    if a == "abbruch":
                        return route.abort()
                    return route.fulfill(status=a.pop("_status", 200) if "_status" in a else 200, body=json.dumps(a),
                                         headers={"content-type": "application/json"})
                r = client.request(req.method, weg, content=req.post_data_buffer, follow_redirects=False,
                                   headers={"content-type": req.headers.get("content-type", ""), "origin": "https://testserver"})
                kopf = {"content-type": r.headers.get("content-type", "text/html")}
                if "location" in r.headers:
                    kopf["location"] = r.headers["location"]
                route.fulfill(status=r.status_code, body=r.content, headers=kopf)
            s = b.new_page(viewport={"width": 1280, "height": 900})
            s.gesendet = gesendet
            s.route("https://testserver/**", weiter)
            if vorab:
                s.add_init_script(vorab)
            s.goto("https://testserver" + pfad)
            return s
        yield oeffnen
        b.close()


# ── Übersicht ────────────────────────────────────────────────────────────────

def _stand(**anders):
    return {"ok": True, "gesamtstand": {"kennung": "gut", "zustand": "ok", "gut": True, "href": "", "link": "",
                                        "text": "Post wird angenommen und zugestellt, letzte Zustellung 09:12."},
            "gesamt": {"zugestellt": 3}, "geraete": [{}], "abgewiesen": [], "annahme": {"nimmt_an": True},
            "rueckweg": {"konfiguriert": True}, "tls": {"vorhanden": True}, "speicher": {"zustand": "ok", "text": "viel"},
            "bilanz": {}, "exo_annahme": {}, "exo": {}, **anders}


KNAPP = {"zustand": "warnung", "text": "1,0 GB frei von 100,0 GB (1 %)", "protokoll_bytes": 0}


@pytest.mark.parametrize("anders, alles", [
    ({}, True),
    ({"exo_annahme": {"aktiv": True, "angenommen": 1, "abgewiesen": 0}}, True),     # reine Information
    ({"zurueckgehalten": 2}, True),
    ({"abgewiesen": [{}]}, False),
    ({"tls": {"vorhanden": False}}, False),
    ({"speicher": KNAPP}, False),
])
def test_alles_in_ordnung_steht_nur_ohne_offene_hinweise_da(seite, anders, alles):
    s = seite("/", {"/api/dashboard": _stand(**anders)})
    s.wait_for_selector("#db-gesamt-stand[data-zustand=ok]")
    text = s.inner_text("#db-gesamt-stand")
    assert text.startswith("Alles in Ordnung: ") is alles and "letzte Zustellung 09:12" in text
    assert s.is_visible("#db-speicher") is ("speicher" in anders)


def test_hinweise_in_einem_kasten_und_stoerung_mit_einem_verweis(seite):
    stand = {"kennung": "fehler", "zustand": "fehler", "gut": False, "text": "Post wird angenommen, aber nicht zugestellt.",
             "href": "/einstellungen#rueckweg", "link": "Zur Zustellung an Exchange"}
    s = seite("/", {"/api/dashboard": lambda _r: _stand(gesamtstand=stand, abgewiesen=[{}], tls={"vorhanden": False})})
    s.wait_for_selector("#db-hinweise:not([hidden])")
    assert s.inner_text("#db-hinweise-zahl") == "2 Hinweise" and s.is_hidden("#db-warnungen")
    s.click("#db-hinweise-zahl")
    assert s.locator("#db-warnungen .alert").count() == 2 and s.is_visible("#db-warnungen")
    s.evaluate("laden().then(laden)")
    s.wait_for_timeout(300)
    assert s.locator("#db-gesamt-stand a").count() == 1, "der Verweis steht nach jedem Takt noch genau einmal da"
    assert s.is_visible("#db-warnungen"), "der aufgeklappte Kasten bleibt beim Aktualisieren offen"


def test_zurueckgehaltene_und_schleifen_stehen_im_kasten_und_lesbar_in_der_tabelle(seite):
    ereignisse = [{"ts": "2020-01-01T09:00:00Z", "action": a, "recipients": []}
                  for a in ("relay_zurueckgehalten", "schleife_abgewiesen", "bilanz_verletzt", "empfaenger_abgewiesen")]
    s = seite("/", {"/api/dashboard": _stand(zurueckgehalten=1, bilanz={"schleife": 1}),
                    "/api/einlieferungen": {"ok": True, "zeilen": ereignisse, "weitere": False}})
    s.wait_for_selector("#db-hinweise:not([hidden])")
    s.click("#db-hinweise-zahl")
    text = s.inner_text("#db-warnungen")
    assert "1 Mail vorläufig zurückgehalten" in text and "1 Mailschleife erkannt" in text
    assert "_" not in s.inner_text("#ereignis-body"), "keine internen Kennungen"


def test_kasten_ist_offen_wenn_keine_post_angenommen_wird(seite):
    s = seite("/", {"/api/dashboard": _stand(rueckweg={"konfiguriert": False}, annahme={"nimmt_an": False, "kennung": "rueckweg"})})
    s.wait_for_selector("#db-warnungen .alert.error")
    assert s.is_visible("#db-warnungen") and "1 Hinweis" == s.inner_text("#db-hinweise-zahl")


def test_suche_filter_und_blaettern(seite):
    def zeile(n, betreff):
        return {"id": n, "ts": "2026-12-27T09:00:00Z", "action": "relay", "recipients": ["lager@example.com"], "subject": betreff}

    def antwort(req):
        q = parse_qs(urlparse(req.url).query)
        if q.get("q"):
            return {"ok": True, "zeilen": [zeile(5, "Treffer")] if q["q"] == ["4711 & Co"] else [], "weitere": False}
        if q.get("fehler"):
            return {"ok": True, "zeilen": [zeile(3, "Fehlerzeile")], "weitere": False}
        return {"ok": True, "zeilen": [zeile(2, "ganz alt")] if q.get("vor") == ["9"] else [zeile(9, "neu")], "weitere": "vor" not in q}
    s = seite("/", {"/api/dashboard": _stand(), "/api/einlieferungen": antwort})
    s.wait_for_selector("#ereignis-mehr:not([hidden])")
    s.click("#ereignis-mehr")
    s.wait_for_selector("text=ganz alt")
    assert s.locator("#ereignis-body tr").count() == 2 and s.is_hidden("#ereignis-mehr")
    s.evaluate("laden()")                                     # der 30-Sekunden-Takt klappt die Liste nicht wieder zu
    s.wait_for_timeout(300)
    assert s.locator("#ereignis-body tr").count() == 2
    s.fill("#ereignis-suche", "4711 & Co")
    s.wait_for_selector("text=Treffer")
    s.fill("#ereignis-suche", "gibtesnicht")
    s.wait_for_selector("text=Nichts gefunden im gewählten Zeitraum.")
    s.fill("#ereignis-suche", "")
    s.check("#ereignis-fehler", force=True)
    s.wait_for_selector("text=Fehlerzeile")


# ── Geräte ───────────────────────────────────────────────────────────────────

def test_ungenutztes_geraet_traegt_einen_vermerk(seite, monkeypatch):
    import relay_hosts
    jahr = "2020-01-01T00:00:00Z"
    with relay_hosts._conn() as c:
        c.execute("UPDATE hosts SET letzte_mail=? WHERE ip='10.0.0.5'", (jahr,))
    s = seite("/relay")
    s.wait_for_selector('#geraete-body tr[data-relay-ip="10.0.0.5"] [data-ungenutzt]')
    assert "nicht genutzt seit 90 Tagen" in s.inner_text('#geraete-body tr[data-relay-ip="10.0.0.5"]')
    assert s.locator('#geraete-body tr[data-relay-ip="10.0.0.6"] [data-ungenutzt]').count() == 0, "eben erst eingetragen"
    kopf = [x.strip().lower() for x in s.locator("#geraete-body").locator("xpath=..").locator("th").all_inner_texts()]
    assert kopf[:7] == ["adresse", "name", "darf extern senden", "tls / klartext", "intern / extern", "abgelehnt", "letzte mail"]


# ── Einstellungen ────────────────────────────────────────────────────────────

ROUTING = {"ok": True, "extern": "exo", "routen": [], "bereit": True, "sperre": "", "aktiv": True, "ausgang_warnung": ""}


def _direkt(aktiv):
    return {"ok": True, "direkt": {"aktiv": aktiv, "sperre": "", "helo": "relay.firma.at"}}


def test_routing_und_dkim_erscheinen_mit_dem_direktversand(seite):
    an = {"wert": False}
    s = seite("/einstellungen#routing", {"/api/direkt/zustand": lambda _r: _direkt(an["wert"]), "/api/routing": ROUTING})
    s.wait_for_selector("#direkt-abhaengig")
    assert s.is_visible("#direkt-abhaengig") and s.is_hidden("#routing") and s.is_hidden("#dkim"), "alter Anker landet bei der Zeile"
    assert "sobald der Direktversand läuft" in s.inner_text("#direkt-abhaengig")
    an["wert"] = True
    s.evaluate("zustandGeaendert()")
    s.wait_for_selector("#routing")
    assert s.is_hidden("#direkt-abhaengig") and s.is_visible("#dkim") and s.is_hidden("#routing-felder"), "zugeklappt"
    s.evaluate("location.hash = '#dkim'")
    s.wait_for_selector("#dkim-felder")
    assert s.is_visible("#dkim-felder")


def test_externe_empfaenger_speichert_beim_auswaehlen_und_nimmt_einen_fehler_zurueck(seite):
    import settings_store
    settings_store.update({"DIREKT_ENABLED": True})
    ok, stand = {"wert": True}, {"extern": "exo"}

    def setzen(_r):
        if not ok["wert"]:
            return {"ok": False, "error": "Platte voll"}
        stand["extern"] = "direkt"
        return {**ROUTING, **stand}
    s = seite("/einstellungen#routing", {
        "/api/direkt/zustand": _direkt(True), "/api/routing": lambda _r: {**ROUTING, **stand},
        "/api/routing/extern": setzen})
    s.wait_for_function("document.getElementById('routing-extern').dataset.gespeichert === 'exo'")
    s.select_option("#routing-extern", "direkt")
    s.wait_for_selector("#routing-extern-result[data-state=ok]")
    assert ("/api/routing/extern", '{"ziel":"direkt"}') in s.gesendet
    ok["wert"] = False
    s.select_option("#routing-extern", "exo")
    s.wait_for_selector("#routing-extern-result[data-state=err]")
    assert "Platte voll" in s.inner_text("#routing-extern-result") and s.input_value("#routing-extern") == "direkt"


def test_annahme_von_exchange_speichert_sofort_und_nimmt_einen_fehler_zurueck(seite):
    z = {"ok": True, "aktiv": False, "docker": True, "mandant": True, "sperre": "", "direkt_bereit": True, "mta_erreichbar": True}
    antwort = {"wert": {"ok": False, "error": "geht nicht"}}
    s = seite("/einstellungen#exo-annahme", {"/api/exo-annahme/zustand": lambda _r: dict(z), "/api/exo-annahme": lambda _r: dict(antwort["wert"])})
    s.wait_for_selector("#exo-annahme-aktiv:enabled")
    s.click("#exo-annahme-aktiv")
    s.wait_for_selector("#exo-annahme-result[data-state=err]")
    assert not s.is_checked("#exo-annahme-aktiv") and "geht nicht" in s.inner_text("#exo-annahme-result")
    antwort["wert"], z["aktiv"] = {"ok": True, "aktiv": True}, True
    s.click("#exo-annahme-aktiv")
    s.wait_for_selector("#exo-annahme-result[data-state=ok]")
    s.wait_for_function("document.getElementById('exo-annahme-kurz').textContent === 'eingeschaltet'")
    assert s.is_checked("#exo-annahme-aktiv")


def test_alter_anker_des_postfix_protokolls_fuehrt_zur_seite(seite):
    s = seite("/einstellungen#postfix-protokoll-details")
    s.wait_for_url(re.compile(r"/log/postfix$"))


def test_oauth_in_drei_schritten_seltenes_zugeklappt(seite):
    s = seite("/einstellungen#rueckweg")
    assert s.is_visible("#smarthost-test-btn")
    s.check("#modus-oauth")
    assert s.is_hidden("#smarthost-test-btn"), "dort prüft „Anmeldung prüfen“"
    assert s.locator("#teil-oauth h3").all_inner_texts() == ["1. App", "2. Absender der Geräte", "3. Prüfen"]
    folge = s.evaluate("""() => [...document.querySelectorAll('#teil-oauth input[id], #teil-oauth textarea, #teil-oauth button')]
        .filter(e => e.checkVisibility()).map(e => e.id)""")
    assert folge == ["OAUTH_CLIENT_ID", "OAUTH_TENANT", "oauth-zert-btn", "OAUTH_ABSENDER", "OAUTH_USER", "oauth-pruefen-btn", "oauth-absender-btn"]
    s.click("#oauth-erweitert > summary")
    assert all(s.is_visible(k) for k in ("#SUBMIT_HOST", "#SUBMIT_PORT", "#OAUTH_SP_ID"))
    assert "Vorschau" in s.locator("label", has=s.locator("#modus-oauth")).inner_text()


# ── Neustart nach dem Wiederherstellen ───────────────────────────────────────

def _wiederherstellen(s, tmp_path):
    f = tmp_path / "sicherung.zip"
    f.write_bytes(b"x")
    s.on("dialog", lambda d: d.accept())
    s.set_input_files("#backup-file-input", str(f))
    s.wait_for_selector("#backup-restore-btn:enabled")
    s.click("#backup-restore-btn")
    s.wait_for_selector("#backup-neustart-text")


INHALT = {"ok": True, "gruppen": [{"eintraege": [{"titel": "Einstellungen", "dateien": ["data/settings.json"], "bytes": 5}]}]}
FERTIG = {"ok": True, "restored_files": 1, "warnings": [], "umschalten": None}


def test_neustart_per_knopf_wartet_und_oeffnet_die_anmeldung(seite, tmp_path):
    tot = {"wert": False}

    def neustart(_r):
        tot["wert"] = True
        return {"ok": True, "ziel": "http://localhost:8080/", "adresse_neu": False}
    s = seite("/backup", {"/api/backup/inspect": INHALT, "/api/backup/restore": FERTIG, "/api/tls/neustart": neustart,
                          "/auth/logout": {"ok": True},
                          "/health": lambda _r: "abbruch" if tot["wert"] else {"ok": True}},
              vorab="window.TLS_TEST = {erst: 100, takt: 100, danach: 400};")
    _wiederherstellen(s, tmp_path)
    assert "docker compose" not in s.inner_text("#backup-restore-result"), "kein Befehl, solange der Knopf es kann"
    s.click("#backup-neustart-btn")
    s.wait_for_selector("#tls-wechsel-hinweis")
    hinweis = s.inner_text("#tls-wechsel-hinweis")
    assert hinweis.startswith("Neustart") and "HTTPS" not in hinweis and "Passwort aus dem Backup" in hinweis
    s.wait_for_url(re.compile(r"^https://testserver/auth/logout$"))     # unter der eigenen Adresse, dort neu anmelden


def test_scheitert_der_neustart_steht_der_befehl_da(seite, tmp_path):
    s = seite("/backup", {"/api/backup/inspect": INHALT, "/api/backup/restore": FERTIG,
                          "/api/tls/neustart": {"ok": False, "error": "geht gerade nicht"}})
    _wiederherstellen(s, tmp_path)
    s.click("#backup-neustart-btn")
    s.wait_for_function("document.getElementById('backup-neustart-text').textContent.includes('docker compose restart')")
    assert "geht gerade nicht" in s.inner_text("#backup-neustart-text") and s.is_enabled("#backup-neustart-btn")
