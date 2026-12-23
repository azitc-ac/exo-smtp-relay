"""Ausgangsadresse des Direktversands erkennen (direktweg.ausgang_erkennen, Knopf „Erkennen“).

Rot, sobald
  * die Adresse aus einer EHLO-Antwort falsch gelesen wird (IPv4, IPv6, ohne Adresse, privat),
  * die Messung mehr als EHLO/QUIT schickt,
  * der Webdienst gefragt wird, obwohl ein MX auf Port 25 antwortet — oder nicht gefragt wird,
    wenn Port 25 gesperrt ist; oder der Hinweis „nicht über den Mailweg“ fehlt,
  * das Erkennen die gespeicherte Ausgangsadresse überschreibt,
  * eine Abweichung zwischen gespeicherter und erkannter Adresse nicht gewarnt wird (Direktversand,
    Mail-Routing, Seite) — oder ohne Abweichung doch,
  * die DNS-Prüfung (SPF/PTR) die erkannte statt der gespeicherten Adresse nimmt,
  * der Tageslauf nicht nachmisst.
"""
import socket
import sys
import threading
import types

import pytest

import direktversand
import direktweg
import nur_docker

GMAIL = ("250-mx.google.com at your service, [203.0.113.20]\n250-SIZE 157286400\n"
         "250-8BITMIME\n250 SMTPUTF8")


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    import config
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    einstellungen.update({"PUBLIC_HOSTNAME": "relay.firma.at", "DIREKT_ENABLED": True, "DIREKT_MODUS": "mx",
                          "DIREKT_AUSSEN_IP": "", "DIREKT_AUSSEN_IP_MESSUNG": {},
                          "LOG_TIMEZONE": "Europe/Vienna"})
    netz = {"mx": {"gmail.com": ["g1.example", "g2.example"], "outlook.com": ["o1.example"],
                   "web.de": ["w1.example"]},
            "ehlo": {}, "web": [], "web_antwort": "203.0.113.99", "gefragt": []}

    def mx(domain):
        return list(netz["mx"].get(domain, []))

    def ehlo(host, timeout=8.0):
        netz["gefragt"].append(host)
        antwort = netz["ehlo"].get(host, OSError("Connection refused"))
        if isinstance(antwort, Exception):
            raise antwort
        return antwort

    def web(url, timeout=8.0):
        netz["web"].append(url)
        return netz["web_antwort"]
    monkeypatch.setattr(direktversand, "_mx_hosts", mx)
    monkeypatch.setattr(direktweg, "_ehlo", ehlo)
    monkeypatch.setattr(direktweg, "_webdienst", web)
    einstellungen["__netz"] = netz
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


# ── Lesen der EHLO-Antwort ───────────────────────────────────────────────────

@pytest.mark.parametrize("antwort, ip", [
    (GMAIL, "203.0.113.20"),
    ("250-AM4PEPF0002.mail.protection.outlook.com Hello [203.0.113.21]\n250 SIZE 49283072", "203.0.113.21"),
    ("250-mx.google.com at your service, [2001:db8:4001:80b::200e]\n250 SIZE 1", "2001:db8:4001:80b::200e"),
    ("250-mx.example Hello relay [IPv6:2001:db8:4001:80b::200e]\n250 SIZE 1", "2001:db8:4001:80b::200e"),
    ("250-mx.example Hello relay.firma.at\n250-SIZE 1\n250 8BITMIME", None),      # ohne Adresse
    ("250-mx.example Hello [10.0.0.5]\n250 SIZE 1", None),                        # privat: etwas dazwischen
    ("250-mx.example Hello\n250-X-ADR [203.0.113.20]\n250 SIZE 1", None),         # nur die Begrüßungszeile zählt
    ("554 5.7.1 abgewiesen [203.0.113.20]", None),
    ("", None),
])
def test_ehlo_antwort_lesen(antwort, ip):
    assert direktweg.ehlo_ip(antwort) == ip


def test_messung_schickt_nur_ehlo_und_quit(lage):
    """Echte Verbindung zu einer Gegenstelle auf localhost: was kommt an?"""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    gehoert: list[str] = []

    def gegenstelle():
        verb, _ = server.accept()
        with verb:
            verb.sendall(b"220 mx.test ESMTP\r\n")
            datei = verb.makefile("rb")
            for zeile in datei:
                zeile = zeile.decode().rstrip("\r\n")
                gehoert.append(zeile)
                if zeile.upper().startswith("EHLO"):
                    verb.sendall(b"250-mx.test at your service, [203.0.113.20]\r\n250 SIZE 1\r\n")
                else:
                    verb.sendall(b"221 bye\r\n")
                    break
    t = threading.Thread(target=gegenstelle, daemon=True)
    t.start()
    antwort = _EHLO("127.0.0.1", port=port, timeout=5)
    t.join(5)
    server.close()
    assert direktweg.ehlo_ip(antwort) == "203.0.113.20"
    assert gehoert == ["EHLO relay.firma.at", "QUIT"], gehoert


_EHLO = direktweg._ehlo          # beim Import gesichert, bevor eine Fixture sie ersetzt


# ── Mailweg zuerst, Webdienst nur bei gesperrtem Port 25 ─────────────────────

def test_rueckfall_auf_den_naechsten_mx(lage):
    netz = lage["__netz"]
    netz["ehlo"]["g2.example"] = GMAIL
    r = direktweg.ausgang_erkennen()
    assert r["ok"] and r["ip"] == "203.0.113.20" and r["quelle"] == "mailweg" and r["ueber"] == "g2.example"
    assert netz["gefragt"] == ["g1.example", "g2.example"] and netz["web"] == []


def test_port25_gesperrt_fragt_den_webdienst_mit_hinweis(lage):
    netz = lage["__netz"]
    r = direktweg.ausgang_erkennen()
    assert r["ok"] and r["ip"] == "203.0.113.99" and r["quelle"] == "webdienst"
    assert "nicht über den Mailweg" in r["hinweis"]
    assert len(netz["gefragt"]) == 4 and netz["web"] == [direktweg.WEBDIENSTE[0]]


def test_port25_offen_ohne_adresse_fragt_keinen_webdienst(lage):
    """Gegenprobe zum Rückfall: Antwortet ein MX, ist Port 25 offen — dann kein Webdienst."""
    netz = lage["__netz"]
    netz["ehlo"]["o1.example"] = "250-mx Hello relay\n250 SIZE 1"
    r = direktweg.ausgang_erkennen()
    assert not r["ok"] and r["port25"] is True and netz["web"] == []
    assert lage["DIREKT_AUSSEN_IP_MESSUNG"] == {}


def test_webdienst_mit_privater_antwort_zaehlt_nicht(lage):
    lage["__netz"]["web_antwort"] = "100.64.0.5"
    r = direktweg.ausgang_erkennen()
    assert not r["ok"] and len(lage["__netz"]["web"]) == len(direktweg.WEBDIENSTE)


def test_port25_test_misst_mit(lage, monkeypatch):
    lage["__netz"]["ehlo"]["g1.example"] = GMAIL
    monkeypatch.setattr(direktversand, "port25_test", lambda: {"ok": True, "host": "g1.example", "antwort": "220 x"})
    r = direktweg.port25_test()
    assert r["ausgang"]["ip"] == "203.0.113.20" and lage["DIREKT_AUSSEN_IP_MESSUNG"]["ip"] == "203.0.113.20"
    monkeypatch.setattr(direktversand, "port25_test", lambda: {"ok": False, "error": "gesperrt"})
    assert "ausgang" not in direktweg.port25_test(), "gesperrt: keine Messung, schon gar kein Webdienst"
    assert lage["__netz"]["web"] == []


def test_ohne_docker_gesperrt(lage, monkeypatch):
    monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    with pytest.raises(nur_docker.NurDocker):
        direktweg.ausgang_erkennen()


# ── Nur Vorschlag: gespeichert wird die Messung, nie die Ausgangsadresse ────

def test_erkennen_ueberschreibt_die_gespeicherte_adresse_nicht(client, lage):
    lage["DIREKT_AUSSEN_IP"] = "203.0.113.1"
    lage["__netz"]["ehlo"]["g1.example"] = GMAIL
    r = client.post("/api/direkt/ausgang-erkennen", json={}).json()
    assert r["ok"] and r["ip"] == "203.0.113.20"
    assert lage["DIREKT_AUSSEN_IP"] == "203.0.113.1"
    m = lage["DIREKT_AUSSEN_IP_MESSUNG"]
    assert m["ip"] == "203.0.113.20" and m["quelle"] == "mailweg" and m["zeit"].endswith("Z")


def test_messung_nicht_ueber_die_allgemeine_schnittstelle_setzbar(client, lage):
    r = client.post("/api/einstellungen", json={"DIREKT_AUSSEN_IP_MESSUNG": {"ip": "1.1.1.1"}})
    assert r.status_code == 400 and lage["DIREKT_AUSSEN_IP_MESSUNG"] == {}


# ── Warnung bei Abweichung ───────────────────────────────────────────────────

def _gemessen(lage, ip="203.0.113.20", quelle="mailweg"):
    lage["DIREKT_AUSSEN_IP_MESSUNG"] = {"ip": ip, "quelle": quelle, "ueber": "g1.example",
                                        "zeit": "2026-12-06T10:00:00Z"}


def test_abweichung_wird_ueberall_gewarnt(client, lage, monkeypatch):
    monkeypatch.setattr(direktversand, "status", lambda: {"erreichbar": True, "bericht": None})
    lage["DIREKT_AUSSEN_IP"] = "203.0.113.1"
    _gemessen(lage)
    w = direktweg.ausgang_warnung()
    assert "203.0.113.1" in w and "203.0.113.20" in w and "SPF" in w and "PTR" in w and "Spam" in w
    assert "06.12.2026 11:00" in w and "T10:00" not in w, "Messzeit wie überall in Ortszeit, nicht roh"
    assert client.get("/api/direkt/status").json()["ausgang_warnung"] == w
    assert client.get("/api/routing").json()["ausgang_warnung"] == w
    html = client.get("/einstellungen").text
    for kennung in ("direkt-ausgang-warnung", "routing-ausgang-warnung"):
        tag = html.split(f'id="{kennung}"', 1)[1].split("</div>", 1)[0]
        assert "hidden" not in tag.split(">", 1)[0] and "203.0.113.20" in tag, kennung


@pytest.mark.parametrize("gespeichert, modus, messung", [
    ("203.0.113.20", "mx", "203.0.113.20"),      # gleich
    ("", "mx", "203.0.113.20"),                  # nichts gespeichert: Vorschlag, keine Warnung
    ("203.0.113.1", "smarthost", "203.0.113.20"),  # Smarthost: Empfänger sehen dessen Adresse
    ("203.0.113.1", "mx", None),                 # nie gemessen
])
def test_keine_warnung_ohne_abweichung(client, lage, gespeichert, modus, messung):
    lage.update({"DIREKT_AUSSEN_IP": gespeichert, "DIREKT_MODUS": modus})
    if messung:
        _gemessen(lage, messung)
    assert direktweg.ausgang_warnung() == ""
    html = client.get("/einstellungen").text
    tag = html.split('id="direkt-ausgang-warnung"', 1)[1].split(">", 1)[0]
    assert "hidden" in tag


def test_warnung_nennt_den_webdienst(lage):
    lage["DIREKT_AUSSEN_IP"] = "203.0.113.1"
    _gemessen(lage, quelle="webdienst")
    assert "nicht über den Mailweg" in direktweg.ausgang_warnung()


# ── DNS-Prüfung nimmt die GESPEICHERTE Adresse ───────────────────────────────

def test_dns_pruefung_nutzt_die_gespeicherte_adresse(lage, monkeypatch):
    import dkim_signatur
    lage["DIREKT_AUSSEN_IP"] = "203.0.113.1"
    _gemessen(lage)
    gefragt = {"spf": [], "ptr": []}
    monkeypatch.setattr(direktversand, "_txt", lambda name: ["v=spf1 -all"])
    monkeypatch.setattr(direktversand, "spf_auswerten",
                        lambda d, ip, helo: gefragt["spf"].append(ip) or {"erlaubt": False, "ergebnis": "fail"})
    monkeypatch.setattr(direktversand, "dmarc_pruefen", lambda d: {"ergebnis": "none"})
    monkeypatch.setattr(dkim_signatur, "dns_abgleich", lambda d: {"passt": False})
    dns = types.ModuleType("dns")
    dns.reversename = types.SimpleNamespace(from_address=lambda ip: gefragt["ptr"].append(ip) or ip)
    dns.resolver = types.SimpleNamespace(resolve=lambda *a, **k: (_ for _ in ()).throw(OSError("kein Netz")))
    monkeypatch.setitem(sys.modules, "dns", dns)
    monkeypatch.setitem(sys.modules, "dns.resolver", dns.resolver)
    monkeypatch.setitem(sys.modules, "dns.reversename", dns.reversename)
    r = direktweg.dns_pruefen("firma.at")
    assert gefragt == {"spf": ["203.0.113.1"], "ptr": ["203.0.113.1"]}
    assert r["spf"]["ip"] == r["ptr"]["ip"] == "203.0.113.1"
    assert "203.0.113.1" in r["spf"]["soll"] and "203.0.113.20" not in r["spf"]["soll"]


# ── Tageslauf ────────────────────────────────────────────────────────────────

def test_tageslauf_misst_nach(lage, monkeypatch):
    import mail_audit
    import relay_hosts
    import scheduler
    monkeypatch.setattr(mail_audit, "prune_old_events", lambda tage: None)
    monkeypatch.setattr(relay_hosts, "aufraeumen", lambda: None)
    lage["__netz"]["ehlo"]["g1.example"] = GMAIL
    scheduler._taeglich()
    assert lage["DIREKT_AUSSEN_IP_MESSUNG"]["ip"] == "203.0.113.20"
    # Gegenprobe: ausgeschaltet wird nicht gemessen.
    lage.update({"DIREKT_ENABLED": False, "DIREKT_AUSSEN_IP_MESSUNG": {}})
    lage["__netz"]["gefragt"].clear()
    scheduler._taeglich()
    assert lage["__netz"]["gefragt"] == [] and lage["DIREKT_AUSSEN_IP_MESSUNG"] == {}


# ── Im Browser ───────────────────────────────────────────────────────────────

def test_erkennen_im_browser(client, lage, monkeypatch):
    """„Erkennen“ trägt den Vorschlag ein (nicht gespeichert, Speichern wird aktiv), die Warnung
    erscheint in Direktversand und Mail-Routing; nach „Speichern“ verschwindet sie."""
    sync_api = pytest.importorskip("playwright.sync_api")
    monkeypatch.setattr(direktversand, "status", lambda: {"erreichbar": True, "bericht": None})
    monkeypatch.setattr(direktversand, "port25_test", lambda: {"ok": True, "host": "g1.example", "antwort": "220"})
    monkeypatch.setattr(direktversand, "schreiben", lambda: None)
    lage["DIREKT_AUSSEN_IP"] = "203.0.113.1"
    lage["__netz"]["ehlo"]["g1.example"] = GMAIL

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
        except Exception as exc:                          # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        try:
            seite = b.new_page(viewport={"width": 1280, "height": 900})
            seite.route("https://testserver/**", weiter)
            seite.goto("https://testserver/einstellungen#direkt")
            seite.wait_for_function("!document.querySelector('#direkt-status').textContent.includes('Wird geladen')")
            assert seite.is_hidden("#direkt-ausgang-warnung") and seite.is_hidden("#routing-ausgang-warnung")
            assert seite.is_disabled("#direkt-btn"), "vor dem Erkennen nichts zu speichern"

            seite.click("#direkt-ip-erkennen")
            seite.wait_for_function("document.querySelector('#direkt-ip').value === '203.0.113.20'")
            assert lage["DIREKT_AUSSEN_IP"] == "203.0.113.1", "nur Vorschlag — nicht gespeichert"
            assert "Speichern" in seite.inner_text("#direkt-result")
            assert "203.0.113.20" in seite.inner_text("#direkt-ip-messung")
            seite.wait_for_selector("#direkt-ausgang-warnung:not([hidden])")
            seite.evaluate("document.querySelector('#routing details').open = true")
            for kennung in ("#direkt-ausgang-warnung", "#routing-ausgang-warnung"):
                text = seite.inner_text(kennung)
                assert "203.0.113.1" in text and "203.0.113.20" in text, kennung
            assert seite.is_enabled("#direkt-btn"), "der Vorschlag muss als Änderung zählen"

            seite.click("#direkt-btn")
            seite.wait_for_selector("#direkt-ausgang-warnung[hidden]", state="attached")
            assert lage["DIREKT_AUSSEN_IP"] == "203.0.113.20"
            assert seite.is_hidden("#routing-ausgang-warnung")
        finally:
            b.close()
