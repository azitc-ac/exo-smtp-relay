"""Aussagen und Eingaben der Oberfläche: ob das Relay Post annimmt, offene Eingaben an Geräten, Zeitraum und
Aufbewahrung, Zertifikat einer öffentlichen CA, Wegbeschreibungen, Rückmeldung an Schaltern und beim Löschen."""
import ast
import asyncio
import datetime as dt
import html
import re
import sys
import time
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
APP = WURZEL / "app"
VORLAGEN = APP / "webui" / "templates"
sys.path.insert(0, str(APP))
from test_backup import client, relay  # noqa: F401,E402  (Fixtures: Anmeldung und Datenverzeichnis)
from test_ui_meldungen_browser import seite  # noqa: F401,E402  (echte App in Chromium)


# ── Nimmt das Relay Post an? ─────────────────────────────────────────────────

GERAET = "192.0.2.10"


@pytest.fixture
def eingang(einstellungen, monkeypatch, tmp_path):
    """Ein laufendes Relay mit einem Gerät; nur das Netz zu Exchange ist ersetzt."""
    import config
    import exo_mailboxes
    import mail_audit
    import relay_hosts
    import sende_identitaeten
    import smarthost
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    monkeypatch.setattr(mail_audit, "log_event", lambda **kw: None)
    monkeypatch.setattr(sende_identitaeten, "liste", lambda: [])
    einstellungen["_adressen"] = {"chefin@firma.at"}
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: einstellungen["_adressen"])

    class Verbindung:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): return 250, b"ok"
        def starttls(self, context=None): return 220, b"ok"
    monkeypatch.setattr(smarthost, "verbinden", lambda *a: Verbindung())
    monkeypatch.setattr(smarthost, "_uebergeben", lambda *a: ("250 ok", {}))
    relay_hosts.speichern(GERAET)
    einstellungen["SMTP_QUELL_NETZE"] = ["192.0.2.0/24"]
    return einstellungen


def _einliefern(ip=GERAET, empfaenger="chefin@firma.at", ident=None):
    """RCPT und DATA durch den echten Eingang, wie es der Listener täte. → letzte Antwort."""
    import handler

    class Sitzung:
        peer, ssl = (ip, 5000), None
        authenticated, auth_data = bool(ident), ident

    class Umschlag:
        mail_from, rcpt_options = "drucker@firma.at", []
        content = b"Subject: x\r\nMessage-ID: <%d@x>\r\n\r\ny" % time.monotonic_ns()
    Umschlag.rcpt_tos = []
    h = handler.RelayHandler()
    antwort = asyncio.run(h.handle_RCPT(None, Sitzung(), Umschlag, empfaenger, []))
    return antwort if not antwort.startswith("250") else asyncio.run(h.handle_DATA(None, Sitzung(), Umschlag))


def _geraet(**felder):
    import relay_hosts
    relay_hosts.speichern(GERAET, **felder)


LAGEN = {
    "läuft": (lambda e: None, "", "ok"),
    "ausgeschaltet": (lambda e: e.update(SMTP_RELAY_ENABLED=False), "aus", "warnung"),
    "keine Netze": (lambda e: e.update(SMTP_QUELL_NETZE=[]), "netze", "fehler"),
    "Gerät außerhalb der Netze": (lambda e: e.update(SMTP_QUELL_NETZE=["198.51.100.0/24"]), "geraete_netz", "fehler"),
    "einziges Gerät gesperrt": (lambda e: _geraet(gesperrt=True), "geraete", "warnung"),
    "keine Adressen": (lambda e: e.update(_adressen=set()), "adressen", "fehler"),
    "kein Smarthost": (lambda e: e.update(EXO_SMARTHOST=" "), "rueckweg", "fehler"),
    "Umstellung offen": (lambda e: e.update(EXO_SUBMIT_MODE="umstellung"), "rueckweg", "fehler"),
    "OAuth ohne App": (lambda e: e.update(EXO_SUBMIT_MODE="oauth"), "rueckweg", "fehler"),
}


@pytest.mark.parametrize("lage", LAGEN)
def test_statuszeile_sagt_dasselbe_wie_der_eingang(eingang, lage):
    import annahme
    aendern, kennung, zustand = LAGEN[lage]
    aendern(eingang)
    a = annahme.stand()
    antwort = _einliefern()
    assert a["nimmt_an"] is antwort.startswith("250"), (a, antwort)
    assert (a["kennung"], a["zustand"]) == (kennung, zustand)
    assert (a["text"] == "Relay nimmt Post an") is (zustand == "ok")


def test_kein_falsches_rot_solange_ein_anderer_weg_offen_ist(eingang, monkeypatch):
    """Lernmodus, Login auf Port 587 und Direktversand nehmen Post an, auch wenn ein Gerät bzw. der Rückweg fehlt."""
    import annahme
    import relay_hosts
    import sende_identitaeten
    import tls_cert
    relay_hosts.entfernen(GERAET)
    assert annahme.stand()["kennung"] == "geraete"
    bis = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)
    eingang.update(SMTP_RELAY_LERN_NETZE=["192.0.2.0/24"], SMTP_RELAY_LERN_BIS=bis.isoformat())
    assert annahme.stand()["zustand"] == "ok" and relay_hosts.liste() == [], "die Anzeige lernt selbst kein Gerät"
    assert _einliefern().startswith("250")

    eingang.update(SMTP_RELAY_LERN_BIS="", SMTP_RELAY_ENABLED=False, SUBMISSION_ENABLED=True)
    ident = {"id": "1", "login": "drucker", "absender": "drucker@firma.at", "aktiv": True}
    monkeypatch.setattr(sende_identitaeten, "liste", lambda: [ident])
    monkeypatch.setattr(tls_cert, "info", lambda: {"vorhanden": False})
    assert not annahme.stand()["nimmt_an"], "ohne Zertifikat bleibt Port 587 zu"
    monkeypatch.setattr(tls_cert, "info", lambda: {"vorhanden": True})
    a = annahme.stand()
    assert a["nimmt_an"] and a["zustand"] == "warnung" and "mit Login (Port 587)" in a["text"]
    assert _einliefern(ident=ident).startswith("250") and _einliefern().startswith("554")


def test_ohne_rueckweg_mit_direktversand_nur_teilweise(eingang, monkeypatch):
    import annahme
    import direktweg
    _geraet(extern=True)
    eingang.update(EXO_SMARTHOST="", EXTERN_ROUTE="direkt")
    monkeypatch.setattr(direktweg, "bereit", lambda: True)
    monkeypatch.setattr(direktweg, "senden", lambda *a, **k: {})
    a = annahme.stand()
    assert a["nimmt_an"] and a["zustand"] == "warnung" and "selbst zustellt" in a["text"]
    assert _einliefern(empfaenger="kunde@example.net").startswith("250") and _einliefern().startswith("451")
    eingang["EXTERN_ROUTE"] = "exo"
    assert not annahme.stand()["nimmt_an"]


def test_einstellungen_und_dashboard_widersprechen_sich_nicht(client, seite):  # noqa: F811
    import settings_store
    settings_store.update({"SMTP_QUELL_NETZE": ["10.0.0.0/24"], "ADRESSEN_ZUSAETZLICH": ["chefin@firma.at"],
                           "EXO_SMARTHOST": "firma-at.mail.protection.outlook.com"})
    assert 'data-zustand="ok"' in re.search(r'<div id="relay-stand"[^>]*>', client.get("/einstellungen").text).group(0)
    settings_store.update({"EXO_SMARTHOST": ""})
    s = seite("/einstellungen")
    s.wait_for_selector('#relay-stand[data-zustand=fehler] a[href="/einstellungen#rueckweg"]')
    assert s.inner_text("#relay-stand").startswith("Relay nimmt keine Post an")
    d = seite("/")
    d.wait_for_selector("#db-warnungen .alert.error")
    text = d.inner_text("#db-warnungen .alert.error")
    assert "nimmt keine Post an, weil die Zustellung an Exchange nicht" in text and "Angenommene Post" not in d.inner_text("#db-warnungen")
    settings_store.update({"EXO_SMARTHOST": "firma-at.mail.protection.outlook.com", "SMTP_QUELL_NETZE": []})
    d = seite("/")
    d.wait_for_selector("#db-warnungen .alert.error")
    assert "Erlaubte Netze" in d.inner_text("#db-warnungen .alert.error")


# ── Offene Eingaben an Geräten ───────────────────────────────────────────────

ZEILE = '#geraete-body tr[data-relay-ip="10.0.0.5"]'


@pytest.mark.parametrize("aktion", ["hinzufuegen", "sperren", "uebernehmen", "namen"])
def test_getippte_aenderungen_bleiben_beim_neuzeichnen(client, seite, monkeypatch, aktion):  # noqa: F811
    import relay_hosts
    monkeypatch.setattr(relay_hosts, "namen_nachtragen", lambda *a, **k: 0)
    relay_hosts.merke_abweisung("10.0.0.9", "x@firma.at", ["y@firma.at"], "nicht in der Geräteliste")
    s = seite("/relay")
    s.wait_for_selector(ZEILE)
    s.fill(ZEILE + " input[type=text]", "Drucker Lager")
    s.check(ZEILE + " input[type=checkbox]")
    s.evaluate("document.querySelector('#geraete-body').dataset.alt = '1'; document.querySelector('%s').dataset.alt = '1'" % ZEILE)
    if aktion == "hinzufuegen":
        s.fill("#neu-ip", "10.0.0.7")
        s.click('button:text("Gerät eintragen")')
    elif aktion == "sperren":
        s.click('#geraete-body tr[data-relay-ip="10.0.0.6"] button:text("Sperren")')
    elif aktion == "uebernehmen":
        s.click("#abgewiesen-body button")
    else:
        s.click("text=Namen auflösen")
    s.wait_for_selector(ZEILE + ":not([data-alt])")          # die Tabelle ist neu gezeichnet
    assert s.input_value(ZEILE + " input[type=text]") == "Drucker Lager" and s.is_checked(ZEILE + " input[type=checkbox]")
    assert s.is_enabled("#geraete-btn") and "noch nicht gespeichert" in s.inner_text("#geraete-result")
    g = relay_hosts.host("10.0.0.5")
    assert g["kommentar"] == "Drucker 2. OG" and not g["extern"], "„Darf extern senden“ gilt erst nach „Speichern“"
    s.click("#geraete-btn")
    s.wait_for_function("document.querySelector('#geraete-result').textContent.includes('✓')")
    s.wait_for_timeout(300)
    g = relay_hosts.host("10.0.0.5")
    assert g["kommentar"] == "Drucker Lager" and g["extern"] and s.is_disabled("#geraete-btn")


# ── Rückmeldung an Schaltern und beim Löschen ────────────────────────────────

def _identitaeten(monkeypatch, tmp_path):
    import sende_identitaeten
    monkeypatch.setattr(sende_identitaeten, "PFAD", tmp_path / "sende_identitaeten.json")
    monkeypatch.setattr(sende_identitaeten, "_cache", None)
    return [sende_identitaeten.anlegen(name=n, login=lg, passwort="nur-im-test-1", domaene="firma.at")
            for n, lg in (("Kopierer alt", "kopierer"), ("Scanner neu", "scanner"))]


def _zeile(i):
    return f'#identitaeten-body tr[data-ident-id="{i["id"]}"]'


def test_schalter_und_kontingent_melden_in_ihrer_zeile(client, seite, monkeypatch, tmp_path):  # noqa: F811
    import sende_identitaeten
    alt, neu = _identitaeten(monkeypatch, tmp_path)
    s = seite("/relay")
    s.on("dialog", lambda d: d.accept())
    s.wait_for_selector(_zeile(alt))
    extern, tls, aktiv = (f"{_zeile(alt)} >> input[type=checkbox] >> nth={n}" for n in range(3))
    s.click(extern)
    s.wait_for_selector(f'{_zeile(alt)} .field-msg[data-state=ok]:has-text("gespeichert")')
    s.click(aktiv)
    s.wait_for_function("z => document.querySelectorAll(z + ' .field-msg[data-state=ok]').length === 2", arg=_zeile(alt))
    assert s.locator(_zeile(neu) + " .field-msg").count() == 0
    s.fill(_zeile(neu) + " input[type=number]", "20")
    s.press(_zeile(neu) + " input[type=number]", "Tab")
    s.wait_for_selector(_zeile(neu) + " .field-msg[data-state=ok]")
    s.click(tls)
    s.wait_for_selector("#identitaeten-meldung[data-state=err]")
    assert s.inner_text("#identitaeten-meldung").startswith("Kopierer alt: Ohne TLS")
    stand = {i["id"]: i for i in sende_identitaeten.liste()}
    assert stand[alt["id"]]["extern"] and not stand[alt["id"]]["aktiv"] and stand[neu["id"]]["kontingent"] == 20


def test_gescheitertes_schalten_und_loeschen_steht_am_knopf(client, seite, monkeypatch, tmp_path):  # noqa: F811
    import relay_hosts
    import sende_identitaeten
    alt, _neu = _identitaeten(monkeypatch, tmp_path)
    s = seite("/relay")
    s.on("dialog", lambda d: d.accept())
    s.wait_for_selector(_zeile(alt))
    s.wait_for_selector(ZEILE)
    monkeypatch.setattr(sende_identitaeten, "entfernen", lambda i: False)
    monkeypatch.setattr(sende_identitaeten, "aktualisieren", lambda *a, **k: False)
    monkeypatch.setattr(relay_hosts, "entfernen", lambda i: False)
    monkeypatch.setattr(relay_hosts, "speichern", lambda *a, **k: False)
    s.click(_zeile(alt) + " button.danger")
    s.wait_for_selector(f'{_zeile(alt)} .field-msg[data-state=err]:has-text("Nicht gelöscht")')
    s.click(_zeile(alt) + " >> input[type=checkbox] >> nth=0")
    s.wait_for_selector(f'{_zeile(alt)} .field-msg[data-state=err]:has-text("Nicht gespeichert")')
    assert not s.is_checked(_zeile(alt) + " >> input[type=checkbox] >> nth=0")
    s.click(ZEILE + " button.danger")
    s.wait_for_selector(f'{ZEILE} .field-msg[data-state=err]:has-text("Nicht gelöscht")')
    s.click(ZEILE + ' button:text("Sperren")')
    s.wait_for_selector(f'{ZEILE} .field-msg[data-state=err]:has-text("Nicht gespeichert")')
    assert s.inner_text(ZEILE + " button.secondary") == "Sperren", "der Knopf behält seine Beschriftung"


# ── Zeitraum und Aufbewahrung ────────────────────────────────────────────────

@pytest.mark.parametrize("tage, texte", [
    (30, ["letzte 24 Stunden", "7 Tage", "30 Tage", "90 Tage (nur 30 aufbewahrt)"]),
    (90, ["letzte 24 Stunden", "7 Tage", "30 Tage", "90 Tage"]),
    (5, ["letzte 24 Stunden", "7 Tage (nur 5 aufbewahrt)", "30 Tage (nur 5 aufbewahrt)", "90 Tage (nur 5 aufbewahrt)"])])
def test_zeitraum_nennt_die_aufbewahrung(client, tage, texte):  # noqa: F811
    import settings_store
    settings_store.update({"LOG_RETENTION_DAYS": tage})
    auswahl = re.search(r'<select id="db-tage".*?</select>', client.get("/").text, re.S).group(0)
    assert re.findall(r"<option[^>]*>([^<]+)</option>", auswahl) == texte
    assert re.search(r'value="30" selected', auswahl)


# ── Zertifikat einer öffentlichen CA ─────────────────────────────────────────

def _ca(name, aussteller=None):
    """(Zertifikat, Schlüssel, Name) — ohne `aussteller` eine Wurzel."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    subjekt = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    von, mit = (aussteller[0].subject, aussteller[1]) if aussteller else (subjekt, key)
    jetzt = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subjekt).issuer_name(von).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(jetzt - dt.timedelta(days=1))
            .not_valid_after(jetzt + dt.timedelta(days=90))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False).sign(mit, hashes.SHA256()))
    return cert, key


@pytest.fixture
def cas(monkeypatch):
    import tls_cert
    oeff, intern = _ca("Kauf-CA Root"), _ca("Firmen-CA")
    zwischen = _ca("Kauf-CA TLS 1", oeff)
    monkeypatch.setattr(tls_cert, "_OEFFENTLICHE_WURZELN", [oeff[0]])
    return {"wurzel": oeff, "zwischen": zwischen, "intern": intern, "gekauft": _ca("relay.firma.at", zwischen),
            "eigen": _ca("relay.firma.at", intern), "namensgleich": _ca("relay.firma.at", _ca("Kauf-CA Root"))}


@pytest.mark.parametrize("datei, stand", [
    (("gekauft", "zwischen"), "oeffentlich"), (("gekauft", "wurzel", "zwischen"), "oeffentlich"),
    (("gekauft",), "offen"),                       # Zwischenzertifikat fehlt: gekauft oder intern, nicht zu erkennen
    (("eigen",), "offen"), (("eigen", "intern"), "intern"),
    (("eigen", "intern", "zwischen"), "intern"),   # ein fremdes öffentliches Zertifikat in der Datei zählt nicht
    (("namensgleich",), "offen")])                 # Name der öffentlichen Wurzel, aber nicht ihre Unterschrift
def test_kette_wird_an_der_unterschrift_verfolgt(cas, datei, stand):
    import tls_cert
    assert tls_cert.kette_pruefen([cas[n][0] for n in datei]) == stand


@pytest.mark.parametrize("angelegt", [False, True])
@pytest.mark.parametrize("datei, host, klasse, text", [
    (("gekauft", "zwischen"), "relay.firma.at", "success", "Zertifikat einer öffentlichen CA vorhanden (Kauf-CA TLS 1)"),
    (("gekauft",), "relay.firma.at", "warn", "fehlen die Zwischenzertifikate"),
    (("eigen", "intern"), "relay.firma.at", "warn", "Noch kein Zertifikat einer öffentlichen CA"),
    (("gekauft", "zwischen"), "anders.firma.at", "warn", "Noch kein Zertifikat einer öffentlichen CA")])
def test_schritt_4_erkennt_ein_gekauftes_zertifikat(client, cas, datei, host, klasse, text, angelegt):  # noqa: F811
    import settings_store
    import tls_cert
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
    tls_cert._schreiben(b"".join(cas[n][0].public_bytes(Encoding.PEM) for n in datei),
                        cas["gekauft"][1].private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    settings_store.update({"PUBLIC_HOSTNAME": host, "AZURE_APP_CREATED": True, "EXO_CONNECTOR_CREATED": angelegt})
    funde = re.findall(r'<div class="alert (\w+)" id="conn-variante"[^>]*>(.*?)</div>', client.get("/einrichtung").text, re.S)
    assert len(funde) == 1 and funde[0][0] == klasse and text in funde[0][1], funde


# ── Wegbeschreibungen ────────────────────────────────────────────────────────

def _text(roh: str) -> str:
    return " ".join(html.unescape(re.sub(r"\{\{.*?\}\}|\{%.*?%\}|<[^>]+>", "", roh, flags=re.S)).split())


def aufbau() -> dict:
    """{Reiter: {Karte: Quelltext der Karte}} der Einstellungsseite."""
    quelle = (VORLAGEN / "einstellungen.html").read_text(encoding="utf-8")
    namen = dict(re.findall(r'data-reiter="(\w+)" aria-controls="[^"]*">([^<]+)</a>', quelle))
    aus = {}
    for stueck in re.split(r'(?=<div class="reiter-fenster")', quelle)[1:]:
        karten = re.split(r'(?=<div class="settings-card")', stueck.split("<script>", 1)[0])[1:]
        aus[namen[re.search(r'data-reiter="(\w+)"', stueck).group(1)]] = {
            _text(re.search(r"<h2[^>]*>(.*?)</h2>", k, re.S).group(1)): k for k in karten}
    return aus


def sichtbare_texte() -> list[tuple[str, str]]:
    """(Datei, Text) für alles, was ein Betreiber liest: Vorlagen und Skripte ohne Kommentare, Zeichenketten im Code
    ohne Docstrings."""
    aus = []
    for f in sorted(VORLAGEN.glob("*.html")) + sorted((APP / "webui" / "static").glob("*.js")):
        t = re.sub(r"\{#.*?#\}|<!--.*?-->|/\*.*?\*/", "", f.read_text(encoding="utf-8"), flags=re.S)
        aus += [(f.name, z) for z in re.sub(r"(^|\s)//.*$", "", t, flags=re.M).splitlines()]
    for f in sorted(APP.rglob("*.py")):
        baum = ast.parse(f.read_text(encoding="utf-8"))
        doku = {id(k.value) for k in ast.walk(baum) if isinstance(k, ast.Expr)}
        aus += [(f.name, k.value) for k in ast.walk(baum)
                if isinstance(k, ast.Constant) and isinstance(k.value, str) and id(k) not in doku]
    return aus


_WEG = re.compile(r"(?<![\w„])Einstellungen → ([^<>'\n]+)")
_REITER_KARTE = re.compile(r"Reiter „([^“]+)“, Karte „([^“]+)“")


def falsche_wege(texte, seite_aufbau) -> list[str]:
    """Wege „Einstellungen → Reiter → Karte (→ Feld)“, die es so nicht gibt."""
    fehler = []
    for datei, text in texte:
        for m in _WEG.finditer(text):
            schritte = [s.strip() for s in m.group(1).split("→")]
            karten = seite_aufbau.get(schritte[0], {})
            rest = schritte[1] if len(schritte) > 1 else ""
            karte = max((k for k in karten if re.match(re.escape(k) + r"(?!\w)", rest)), key=len, default="")
            if not karte and len(schritte) > 1:            # Abschnitt oder Klappe innerhalb einer Karte
                titel = {_text(x): k for k, q in karten.items()
                         for x in re.findall(r"<(?:h3|summary)[^>]*>(.*?)(?=<span|</h3>|</summary>)", q, re.S)}
                karte = next((k for x, k in titel.items() if x and rest.startswith(x)), "")
            if not karte:
                fehler.append(f"{datei}: Einstellungen → {m.group(1)}")
        for reiter, karte in _REITER_KARTE.findall(text):
            if karte not in seite_aufbau.get(reiter, {}):
                fehler.append(f"{datei}: Reiter „{reiter}“, Karte „{karte}“")
    return fehler


def test_genannte_reiter_und_karten_gibt_es():
    texte, a = sichtbare_texte(), aufbau()
    assert set(a) == {"Allgemein", "EXO-Anbindung", "Erweitert"} and "TLS-Zertifikat" in a["Allgemein"]
    assert sum(len(_WEG.findall(t)) for _d, t in texte) >= 12
    assert falsche_wege(texte, a) == []


@pytest.mark.parametrize("weg", ["Einstellungen → Exchange Online).", "Einstellungen → TLS ein", "Einstellungen → Relay",
                                 "Einstellungen → Erweitert → Relay", "Reiter „Erweitert“, Karte „Relay“"])
def test_gegenprobe_falscher_weg_faellt_auf(weg):
    assert falsche_wege([("x", weg)], aufbau())


def test_hinweis_am_connector_nennt_die_karte_des_zertifikats():
    hinweis = re.search(r"Leer lassen nur mit[^<]+", (VORLAGEN / "einstellungen.html").read_text(encoding="utf-8")).group(0)
    assert "Reiter „Allgemein“, Karte „TLS-Zertifikat“" in hinweis
