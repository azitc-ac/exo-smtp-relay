"""Direktversand im Relay (direktweg.py): nur Docker, HELO = Hostname des Relays, ohne Hostname
gesperrt, externe Empfänger direkt und alle anderen über Exchange Online.

Rot, sobald
  * der Direktversand außerhalb von Docker erreichbar ist (Oberfläche, Schnittstelle, Versand,
    Weiche im Handler),
  * er ohne Hostname einschaltbar ist oder Postfix ohne Hostname etwas hinauslässt — auch nicht
    über ein von Hand gesetztes DIREKT_HELO,
  * der HELO-Name nicht der Hostname des Relays ist (Postfix-Konfiguration und Übergabe) oder
    einer Änderung des Hostnamens nicht folgt,
  * die Weiche Smarthost/direkt anders entscheidet als die Route für externe Empfänger
    (Domäne des Tenants → Exchange, unbekannte Postfachliste → Exchange),
  * der Handler nicht zuerst an Postfix und dann an Exchange übergibt, bei einem Teilausfall
    nicht 451 antwortet oder die Wiederholung den direkten Empfängern ein zweites Mal zustellt,
  * /api/einstellungen die Schlüssel des Mail-Routings annimmt (noch ohne Oberfläche).
"""
import asyncio
import json
import re
import socket

import pytest
from aiosmtpd.controller import Controller

import direktversand
import direktweg
import nur_docker

HOST = "relay.firma.at"


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    """Docker, Hostname gesetzt, Postfachliste bekannt, Konfiguration in tmp_path."""
    import config
    import exo_mailboxes
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(exo_mailboxes, "known_addresses",
                        lambda: {"chefin@firma.at", "@filiale.example.com"})
    einstellungen.update({"PUBLIC_HOSTNAME": HOST, "TENANT_DOMAIN": "firma.onmicrosoft.com",
                          "DIREKT_ENABLED": True, "DIREKT_MODUS": "mx", "DIREKT_HELO": "",
                          "DIREKT_SMARTHOST_PORT": 587})
    return einstellungen


def _postconf(tmp_path) -> str:
    return (tmp_path / "mta" / "postconf.cf").read_text(encoding="utf-8")


# ── Naht zum gespiegelten Modul ─────────────────────────────────────────────

def test_naht_ersetzt_den_helo_des_gateways():
    """Ohne die Naht holte direktversand._helo() `aussenadresse` (gibt es im Relay nicht) und
    fiele auf localhost.localdomain zurück."""
    assert direktversand._helo is direktweg.helo


# ── 1. Nur Docker ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("art", ["windows", "manuell"])
def test_ohne_docker_gesperrt(lage, monkeypatch, art):
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    assert direktweg.sperre() == nur_docker.MELDUNG
    assert direktweg.aufteilen(["kunde@example.net"]) == ([], ["kunde@example.net"]), \
        "eingeschaltet, aber ohne Docker darf nichts direkt gehen"
    for aufruf in (lambda: direktweg.speichern({"aktiv": False}),
                   lambda: direktweg.senden("a@firma.at", ["b@example.net"], b"x"),
                   direktweg.schreiben, direktweg.port25_test, direktweg.status,
                   lambda: direktweg.dns_pruefen("firma.at")):
        with pytest.raises(nur_docker.NurDocker):
            aufruf()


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


@pytest.mark.parametrize("art", ["windows", "manuell"])
def test_oberflaeche_und_schnittstelle_ohne_docker_gesperrt(client, lage, monkeypatch, art):
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    html = client.get("/einstellungen").text
    karte = html.split('id="direkt"', 1)[1].split("<!-- ──", 1)[0]
    assert nur_docker.MELDUNG in karte
    feld = karte.split('<fieldset id="direkt-felder"', 1)[1].split(">", 1)[0]
    assert "disabled" in feld, "Abschnitt muss außerhalb von Docker gesperrt sein"
    for weg, daten in (("/api/direkt/einstellungen", {"aktiv": True}), ("/api/direkt/port25-test", {})):
        r = client.post(weg, json=daten)
        assert r.status_code == 400 and "Docker-Variante" in r.json()["error"], weg
    assert client.get("/api/direkt/status").status_code == 400
    # Auch nicht am eigenen Abschnitt vorbei über die allgemeine Schnittstelle.
    r = client.post("/api/einstellungen", json={"DIREKT_ENABLED": True})
    assert r.status_code == 400


def test_in_docker_ist_der_abschnitt_offen(client, lage):
    html = client.get("/einstellungen").text
    karte = html.split('id="direkt"', 1)[1].split("<!-- ──", 1)[0]
    feld = karte.split('<fieldset id="direkt-felder"', 1)[1].split(">", 1)[0]
    assert "disabled" not in feld
    sperre = karte.split('id="direkt-sperre"', 1)[1].split(">", 1)[0]
    assert "hidden" in sperre
    assert f'id="direkt-helo">{HOST}</code>' in karte


def test_allgemeine_schnittstelle_nimmt_direkt_schluessel_nicht(client, lage):
    """Sonst ginge Einschalten an Hostname-Sperre, Port-25-Test und Postfix-Konfiguration vorbei."""
    lage["DIREKT_ENABLED"] = False
    r = client.post("/api/einstellungen", json={"DIREKT_ENABLED": True})
    assert r.status_code == 400 and lage["DIREKT_ENABLED"] is False


# ── 2. Ohne Hostname gesperrt ───────────────────────────────────────────────

def test_ohne_hostname_gesperrt(lage, tmp_path):
    lage["PUBLIC_HOSTNAME"] = "  "
    assert direktweg.helo() is None
    assert direktweg.sperre() == direktweg.HINWEIS_HOSTNAME
    assert direktweg.aufteilen(["kunde@example.net"]) == ([], ["kunde@example.net"])
    with pytest.raises(ValueError, match="Hostnamen"):
        direktweg.speichern({"aktiv": True, "modus": "smarthost", "smarthost": "smtp.example.net"})
    with pytest.raises(RuntimeError, match="Hostnamen"):
        direktweg.senden("a@firma.at", ["b@example.net"], b"x")
    # Ausschalten und Vorbereiten gehen — und Postfix lässt nichts hinaus.
    direktweg.speichern({"aktiv": False, "modus": "smarthost", "smarthost": "smtp.example.net"})
    lage["DIREKT_ENABLED"] = True                 # etwa: Hostname nach dem Einschalten geleert
    direktweg.schreiben()
    conf = _postconf(tmp_path)
    assert "default_transport = error:4.3.5 Direktversand gesperrt: kein HELO-Hostname" in conf
    assert "localhost.localdomain" not in conf.split("myhostname = ", 1)[0]


def test_von_hand_gesetztes_direkt_helo_umgeht_die_sperre_nicht(monkeypatch, tmp_path):
    """DIREKT_HELO steht fest auf leer (FIXED_KEYS) — auch gegen eine alte oder von Hand
    geänderte settings.json. Sonst sendete Postfix ohne Hostname mit einem frei gewählten Namen."""
    import settings_store
    datei = tmp_path / "settings.json"
    datei.write_text(json.dumps({"DIREKT_HELO": "frei.example.net", "PUBLIC_HOSTNAME": ""}))
    monkeypatch.setattr(settings_store, "SETTINGS_FILE", datei)
    monkeypatch.setattr(settings_store, "_data", {})
    settings_store.init()
    assert settings_store.get("DIREKT_HELO") == ""
    settings_store.update({"DIREKT_HELO": "frei.example.net"})
    assert settings_store.get("DIREKT_HELO") == ""
    assert direktweg.helo() is None


# ── 3. HELO = Hostname des Relays ───────────────────────────────────────────

def test_postfix_meldet_sich_mit_dem_hostnamen(lage, tmp_path):
    direktweg.schreiben()
    conf = _postconf(tmp_path)
    assert f"myhostname = {HOST}" in conf and "smtp_helo_name = $myhostname" in conf
    assert "default_transport = smtp" in conf


def test_hostname_aenderung_erreicht_postfix(client, lage, tmp_path):
    direktweg.schreiben()
    r = client.post("/api/einstellungen", json={"PUBLIC_HOSTNAME": "neu.firma.at"})
    assert r.status_code == 200, r.text
    assert "myhostname = neu.firma.at" in _postconf(tmp_path)


def test_hostname_aus_dem_assistenten_erreicht_postfix(client, lage, tmp_path):
    direktweg.schreiben()
    r = client.post("/api/setup/hostname", json={"hostname": "assistent.firma.at"})
    assert r.status_code == 200, r.text
    assert "myhostname = assistent.firma.at" in _postconf(tmp_path)


class _Postfix:
    """Stellt den Postfix-Container nach: schreibt EHLO und Nachricht mit."""
    def __init__(self):
        self.helo, self.mails = [], []

    async def handle_EHLO(self, server, session, envelope, hostname, responses):
        self.helo.append(hostname)
        session.host_name = hostname
        return responses

    async def handle_DATA(self, server, session, envelope):
        self.mails.append((envelope.mail_from, list(envelope.rcpt_tos), envelope.content))
        return "250 2.0.0 Ok: queued as ABC123"


@pytest.fixture
def postfix(lage, monkeypatch):
    import dkim_signatur
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    m = _Postfix()
    ctl = Controller(m, hostname="127.0.0.1", server_hostname="localhost", port=port)
    ctl.start()
    monkeypatch.setattr(direktversand, "MTA_HOST", "127.0.0.1")
    monkeypatch.setattr(direktversand, "MTA_PORT", port)
    # dkimpy gibt es nur im Image; ohne Schlüssel gibt signieren() den Inhalt ohnehin unverändert.
    monkeypatch.setattr(dkim_signatur, "signieren", lambda c, **k: (c, "ohne_schluessel"))
    try:
        yield m
    finally:
        ctl.stop()


def test_uebergabe_an_postfix_mit_hostnamen_und_kopf(postfix):
    erg = direktweg.senden("scanner@firma.at", ["kunde@example.net"],
                           b"From: scanner@firma.at\r\nSubject: Scan\r\n\r\nAnbei.\r\n")
    assert postfix.helo == [HOST]
    assert erg["antwort"].startswith("250") and "ABC123" in erg["antwort"]
    _von, an, inhalt = postfix.mails[0]
    assert an == ["kunde@example.net"]
    kopf = inhalt.split(b"\r\n\r\n", 1)[0]
    assert b"\r\nDate: " in b"\r\n" + kopf and b"Message-ID: <" in kopf, \
        "Geräte schicken oft ohne Date/Message-ID — vor dem Weg hinaus ergänzen"


# ── 4. Weiche: Smarthost oder direkt ─────────────────────────────────────────

@pytest.mark.parametrize("adresse,extern", [
    ("chefin@firma.at", False),                 # bekannte Adresse
    ("tippfehler@firma.at", False),             # eigene Domäne, Adresse unbekannt → Exchange (NDR)
    ("wer@filiale.example.com", False),         # @domain von Hand
    ("wer@firma.onmicrosoft.com", False),       # Startdomäne (TENANT_DOMAIN)
    ("kunde@example.net", True),
    ("Kunde@Example.NET", True),
    ("ohne-domaene", False),
])
def test_wer_als_extern_gilt(lage, adresse, extern):
    assert direktweg.ist_extern(adresse) is extern


def test_aufteilen(lage):
    empf = ["chefin@firma.at", "kunde@example.net", "tippfehler@firma.at", "b@example.org"]
    assert direktweg.aufteilen(empf) == (["kunde@example.net", "b@example.org"],
                                        ["chefin@firma.at", "tippfehler@firma.at"])


def test_ausgeschaltet_geht_alles_ueber_exchange(lage):
    lage["DIREKT_ENABLED"] = False
    assert direktweg.aufteilen(["kunde@example.net"]) == ([], ["kunde@example.net"])


def test_ohne_postfachliste_ist_niemand_extern(lage, monkeypatch):
    import exo_mailboxes
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: set())
    assert direktweg.aufteilen(["kunde@example.net"]) == ([], ["kunde@example.net"])


@pytest.fixture
def handler_lage(lage, monkeypatch, tmp_path):
    import handler
    import mail_audit
    import relay_hosts
    import smarthost
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    relay_hosts.speichern("192.0.2.30", kommentar="Kopierer", extern=True)
    lage["SMTP_QUELL_NETZE"] = ["10.1.5.0/24"]
    wege = {"exo": [], "direkt": []}
    monkeypatch.setattr(smarthost, "send",
                        lambda f, r, c: wege["exo"].append(r) or {"ziel": "exo", "antwort": "250 a"})
    monkeypatch.setattr(direktweg, "senden",
                        lambda f, r, c: wege["direkt"].append(r) or {"ziel": "mta", "antwort": "250 b"})
    monkeypatch.setattr(mail_audit, "log_event", lambda **kw: None)

    class _S:
        peer, ssl = ("192.0.2.30", 5000), None

    class _U:
        def __init__(self, empf):
            self.mail_from, self.rcpt_tos = "scanner@firma.at", list(empf)
            self.content = b"Subject: Scan\r\nMessage-ID: <1@kopierer>\r\n\r\nAnbei.\r\n"

    def lauf(empf):
        return asyncio.run(handler.RelayHandler().handle_DATA(None, _S(), _U(empf)))
    return wege, lauf


def test_handler_teilt_auf(handler_lage):
    wege, lauf = handler_lage
    assert lauf(["chefin@firma.at", "kunde@example.net"]).startswith("250")
    assert wege == {"exo": [["chefin@firma.at"]], "direkt": [["kunde@example.net"]]}


def test_handler_ohne_externe_bleibt_beim_smarthost(handler_lage):
    wege, lauf = handler_lage
    assert lauf(["chefin@firma.at"]).startswith("250")
    assert wege == {"exo": [["chefin@firma.at"]], "direkt": []}


def test_handler_direktversand_fehlschlag_wird_wiederversuch(handler_lage, monkeypatch):
    _wege, lauf = handler_lage

    def _kaputt(*a):
        raise ConnectionRefusedError("mta nicht erreichbar")
    monkeypatch.setattr(direktweg, "senden", _kaputt)
    antwort = lauf(["kunde@example.net"])
    assert antwort.startswith("451") and "Direktversand" in antwort


# ── Reihenfolge und Teilausfall: zuerst Postfix, dann Exchange Online ────────

@pytest.fixture
def reihenfolge(handler_lage, monkeypatch):
    """Wie handler_lage, schreibt zusätzlich die Reihenfolge der Wege mit; `kaputt` lässt einen
    Weg beim nächsten Aufruf scheitern."""
    import smarthost
    wege, lauf = handler_lage
    folge, kaputt = [], set()

    def _weg(name, liste, antwort):
        def senden(f, r, c):
            folge.append(name)
            if name in kaputt:
                kaputt.discard(name)
                raise ConnectionError(f"{name} nicht erreichbar")
            liste.append(r)
            return {"ziel": name, "antwort": antwort}
        return senden
    monkeypatch.setattr(smarthost, "send", _weg("exo", wege["exo"], "250 a"))
    monkeypatch.setattr(direktweg, "senden", _weg("direkt", wege["direkt"], "250 b"))
    return wege, lauf, folge, kaputt


GEMISCHT = ["chefin@firma.at", "kunde@example.net"]


def test_postfix_vor_exchange(reihenfolge):
    wege, lauf, folge, _ = reihenfolge
    assert lauf(GEMISCHT).startswith("250")
    assert folge == ["direkt", "exo"]
    assert wege == {"exo": [["chefin@firma.at"]], "direkt": [["kunde@example.net"]]}


def test_postfix_scheitert_nichts_zugestellt_wiederholung_vollstaendig(reihenfolge):
    """Scheitert Postfix (zuerst), ist noch niemand beliefert: 451, Exchange wird gar nicht erst
    gefragt, die Wiederholung stellt jedem genau einmal zu."""
    wege, lauf, folge, kaputt = reihenfolge
    kaputt.add("direkt")
    antwort = lauf(GEMISCHT)
    assert antwort.startswith("451") and "Direktversand" in antwort
    assert folge == ["direkt"] and wege == {"exo": [], "direkt": []}
    assert lauf(GEMISCHT).startswith("250")
    assert wege == {"exo": [["chefin@firma.at"]], "direkt": [["kunde@example.net"]]}


def test_exchange_scheitert_wiederholung_nicht_doppelt_an_postfix(reihenfolge, monkeypatch):
    """Scheitert Exchange nach Postfix: 451 (sonst ginge der Exchange-Teil verloren). Die
    Wiederholung des Geräts geht nur noch an Exchange — der direkte Empfänger bekommt die Mail
    nicht ein zweites Mal."""
    wege, lauf, folge, kaputt = reihenfolge
    kaputt.add("exo")
    antwort = lauf(GEMISCHT)
    assert antwort.startswith("451") and "Exchange Online" in antwort
    assert folge == ["direkt", "exo"] and wege["direkt"] == [["kunde@example.net"]]
    assert lauf(GEMISCHT).startswith("250")
    assert folge == ["direkt", "exo", "exo"]
    assert wege == {"exo": [["chefin@firma.at"]], "direkt": [["kunde@example.net"]]}
    # Nach der Zustellung bleibt der Vermerk noch kurz: Eine späte Wiederholung des Geräts wird nicht noch einmal
    # übergeben ...
    assert lauf(GEMISCHT).startswith("250")
    assert wege["direkt"] == [["kunde@example.net"]]
    # ... danach ist dieselbe Nachricht wieder eine neue Einlieferung.
    echt = direktweg.time.time
    monkeypatch.setattr(direktweg.time, "time", lambda: echt() + direktweg.ABGESCHLOSSEN_HALTEN_S + 60)
    assert lauf(GEMISCHT).startswith("250")
    assert wege["direkt"] == [["kunde@example.net"], ["kunde@example.net"]]


def test_gedaechtnis_uebersteht_einen_neustart(reihenfolge):
    """Startet das Relay zwischen Teilausfall und Wiederholung neu, gilt das Gedächtnis weiter:
    es liegt in data/ (600). Der direkte Empfänger bekommt die Mail nicht doppelt."""
    import os
    wege, lauf, folge, kaputt = reihenfolge
    kaputt.add("exo")
    assert lauf(GEMISCHT).startswith("451")
    datei = direktweg._uebergeben_pfad()
    assert datei.exists() and (os.name == "nt" or (datei.stat().st_mode & 0o777) == 0o600)
    direktweg._uebergeben = None                # Neustart: Speicher leer, nur die Datei bleibt
    assert lauf(GEMISCHT).startswith("250")
    assert wege == {"exo": [["chefin@firma.at"]], "direkt": [["kunde@example.net"]]}


def test_gedaechtnis_vergisst_nach_24_stunden(reihenfolge, monkeypatch):
    """Ältere Einträge gelten nicht mehr: Nach 24 h ist dieselbe Nachricht eine neue Einlieferung."""
    import time as _time
    wege, lauf, folge, kaputt = reihenfolge
    kaputt.add("exo")
    assert lauf(GEMISCHT).startswith("451")
    jetzt = _time.time()
    monkeypatch.setattr(direktweg.time, "time", lambda: jetzt + direktweg.UEBERGEBEN_HALTEN_S + 1)
    direktweg._uebergeben = None
    assert lauf(GEMISCHT).startswith("250")
    assert wege["direkt"] == [["kunde@example.net"], ["kunde@example.net"]]


def test_gedaechtnis_unlesbar_beginnt_leer(reihenfolge):
    direktweg._uebergeben_pfad().write_text("kein json", encoding="utf-8")
    direktweg._uebergeben = None
    assert direktweg.schon_uebergeben("x") == frozenset()


def test_anderer_inhalt_ist_keine_wiederholung(reihenfolge):
    import handler
    wege, lauf, _folge, kaputt = reihenfolge
    kaputt.add("exo")
    assert lauf(GEMISCHT).startswith("451")

    class _S:
        peer, ssl = ("192.0.2.30", 5000), None

    class _U:
        mail_from, rcpt_tos = "scanner@firma.at", list(GEMISCHT)
        content = b"Subject: Scan 2\r\n\r\nAnderes.\r\n"
    assert asyncio.run(handler.RelayHandler().handle_DATA(None, _S(), _U())).startswith("250")
    assert wege["direkt"] == [["kunde@example.net"], ["kunde@example.net"]]


def test_teilausfall_mit_postfix_stub(postfix, handler_lage, monkeypatch):
    """Wie oben, aber über die echte SMTP-Übergabe an einen nachgestellten Postfix."""
    import smarthost
    _wege, lauf = handler_lage
    monkeypatch.setattr(direktweg, "senden", _ECHT_SENDEN)
    exo = {"fehler": True, "an": []}

    def _exo(f, r, c):
        if exo["fehler"]:
            raise ConnectionError("Exchange nicht erreichbar")
        exo["an"].append(r)
        return {"ziel": "exo", "antwort": "250 a"}
    monkeypatch.setattr(smarthost, "send", _exo)
    assert lauf(GEMISCHT).startswith("451")
    exo["fehler"] = False
    assert lauf(GEMISCHT).startswith("250")
    assert [an for _v, an, _i in postfix.mails] == [["kunde@example.net"]]
    assert exo["an"] == [["chefin@firma.at"]]


_ECHT_SENDEN = direktweg.senden


def test_allgemeine_schnittstelle_nimmt_routing_schluessel_nicht(client, lage):
    """Mail-Routing hat noch keinen Abschnitt in der Oberfläche — kein Schalter ohne Gegenstück."""
    for daten in ({"EXTERN_ROUTE": ""}, {"DOMAIN_ROUTES": {"example.net": "exo"}},
                  {"EXTERN_ROUTE": "", "LOG_LEVEL": "INFO"}):
        r = client.post("/api/einstellungen", json=daten)
        assert r.status_code == 400 and "Mail-Routing" in r.json()["error"], daten
    assert lage["EXTERN_ROUTE"] == "direkt" and lage["DOMAIN_ROUTES"] == {}


# ── Jede Einstellung ist in der Oberfläche setzbar und wird gespeichert ─────

def _felder_in_speichern() -> dict:
    """{Feld aus der Oberfläche: Schlüssel} aus direktversand.speichern (gelesen, nicht abgeschrieben)."""
    import ast
    import inspect
    import re
    quelle = inspect.getsource(direktversand.speichern)
    felder = dict(re.findall(r'(\w+) = .*daten\.get\("(\w+)"\)', quelle))   # variable → feld
    zuordnung = {}
    for n in ast.walk(ast.parse(quelle)):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(k, ast.Constant) and isinstance(v, ast.Name) and v.id in felder:
                    zuordnung[felder[v.id]] = k.value
    zuordnung["smarthost_passwort"] = "DIREKT_SMARTHOST_PW"
    return zuordnung


def test_jede_direkt_einstellung_hat_oberflaeche_und_vorgabe():
    import pathlib
    import settings_store
    zuordnung = _felder_in_speichern()
    vorgaben = {k for k in settings_store.DEFAULTS if k.startswith("DIREKT_")}
    fest = vorgaben & settings_store.FIXED_KEYS
    assert fest == {"DIREKT_HELO"}
    assert direktweg.NUR_ANZEIGE <= vorgaben
    assert set(zuordnung.values()) - fest == vorgaben - fest - direktweg.NUR_ANZEIGE, \
        "Schlüssel ohne Oberfläche oder ohne Vorgabe"
    html = (pathlib.Path(direktweg.__file__).parent / "webui" / "templates" / "einstellungen.html").read_text("utf-8")
    karte = html.split('id="direkt"', 1)[1].split("<!-- ──", 1)[0]
    angezeigt = set(re.findall(r'data-einstellung="(DIREKT_\w+)"', karte))
    assert angezeigt == set(direktweg.NUR_ANZEIGE), "Messwerte ohne Anzeige in der Karte"
    skript = html.split("async function direktSpeichern()", 1)[1].split("\n}\n", 1)[0]
    fehlen = sorted(f for f, k in zuordnung.items() if k not in fest and f"{f}:" not in skript)
    assert not fehlen, f"direktSpeichern schickt diese Felder nicht: {fehlen}"
