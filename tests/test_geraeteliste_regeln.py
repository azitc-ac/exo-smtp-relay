"""Geräteliste, Lernmodus und Abweisungen: was gespeichert wird, was gezeigt wird, was das Gerät als Antwort bekommt."""
import asyncio
import datetime as dt

import pytest

from test_backup import client, relay  # noqa: F401
from test_umbau_relay_browser import seite  # noqa: F401

IP = "10.1.1.20"


def _post(c, weg, **d):
    return c.post("/api/relay/" + weg, json=d)


def test_aelteres_fenster_schreibt_nichts_zurueck(client, seite):  # noqa: F811
    import relay_hosts
    for ip, name in ((IP, "Warenwirtschaft"), ("10.1.1.21", "Scanner")):
        assert _post(client, "geraet", ip=ip, kommentar=name, extern=True).json()["ok"]
    pg = seite("/relay")
    pg.wait_for_selector(f"tr[data-relay-ip='{IP}']")
    assert _post(client, "geraet", ip=IP, kommentar="Neu benannt", extern=False).json()["ok"]        # zweites Fenster
    pg.fill("tr[data-relay-ip='10.1.1.21'] input[type=text]", "Scanner 2. Stock")
    pg.click("#geraete-btn")
    pg.wait_for_function("() => document.querySelector(\"tr[data-relay-ip='10.1.1.20'] input[type=text]\").value === 'Neu benannt'")
    assert (relay_hosts.host(IP)["extern"], relay_hosts.host(IP)["kommentar"]) == (0, "Neu benannt")
    assert relay_hosts.host("10.1.1.21")["kommentar"] == "Scanner 2. Stock" and relay_hosts.host("10.1.1.21")["extern"] == 1


def test_doppelt_eintragen_und_geloeschtes_sperren(client):  # noqa: F811
    import relay_hosts
    assert _post(client, "geraet", ip=IP, kommentar="Alarmanlage", neu=True).json()["ok"]
    r = _post(client, "geraet", ip=IP, kommentar="Doppelt", neu=True)
    assert r.status_code == 409 and "Alarmanlage" in r.json()["error"] and relay_hosts.host(IP)["kommentar"] == "Alarmanlage"
    relay_hosts.entfernen(IP)
    assert _post(client, "geraet", ip=IP, gesperrt=True, bestehend=True).status_code == 409 and relay_hosts.host(IP) is None


@pytest.mark.parametrize("bereiche, minuten, geht", [
    (["10.1.0.0/16"], 15, True), (["10.0.0.0/8", "192.0.2.10-192.0.2.20"], "120", True), (["fd00::/48"], 1, True),
    (["blabla"], 15, False), (["10.1.0.0/16", "quatsch"], 15, False), (["0.0.0.0/0"], 15, False), (["::/0"], 15, False),
    (["0.0.0.0-255.255.255.255"], 15, False), (["10.1.0.0/16"], 500, False), (["10.1.0.0/16"], 0, False), (["10.1.0.0/16"], "", False)])
def test_lernmodus_nimmt_nur_brauchbares(client, bereiche, minuten, geht):  # noqa: F811
    import settings_store
    vorher = list(settings_store.get("SMTP_QUELL_NETZE") or [])
    r = _post(client, "lernmodus", start=True, bereiche=bereiche, minuten=minuten)
    assert (r.status_code == 200) is geht, r.text
    if not geht:
        assert r.json()["error"] and not settings_store.get("SMTP_RELAY_LERN_BIS")
        assert (settings_store.get("SMTP_QUELL_NETZE") or []) == vorher


class _Sitzung:
    ssl = None

    def __init__(self, ip):
        self.peer = (ip, 5000)


class _Umschlag:
    mail_from = "scan@firma.at"

    def __init__(self):
        self.rcpt_tos, self.rcpt_options = [], []


def _rcpt(ip):
    import handler
    return asyncio.run(handler.RelayHandler().handle_RCPT(None, _Sitzung(ip), _Umschlag(), "chef@firma.at", []))


def test_geraet_in_nicht_erlaubtem_netz_ist_sichtbar_und_uebernehmbar(client):  # noqa: F811
    import relay_hosts
    import settings_store
    settings_store.update({"SMTP_QUELL_NETZE": ["10.99.0.0/24"], "SMTP_ACL_VORBELEGT": True})
    assert _rcpt("10.77.0.5").startswith("554") and _rcpt("8.8.8.8").startswith("554")
    assert [(a["ip"], "Erlaubte Netze" in a["grund"]) for a in relay_hosts.abgewiesene()] == [("10.77.0.5", True)]
    assert _post(client, "geraet", ip="10.77.0.5", kommentar="").json()["netze_ergaenzt"] == ["10.77.0.5/32"]
    assert _rcpt("10.77.0.5") == "250 OK"


def test_antwort_nennt_den_grund(relay):  # noqa: F811
    import handler
    import relay_hosts
    import settings_store
    relay_hosts.speichern(IP, gesperrt=True)
    assert "gesperrt" in handler.abweisung_geraet(IP) and "nicht freigegeben" in handler.abweisung_geraet("10.1.1.99")
    settings_store.update({"SMTP_RELAY_ENABLED": False})
    assert "ausgeschaltet" in handler.abweisung_geraet(IP)


def _pfx(tage):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import pkcs12
    k = ec.generate_private_key(ec.SECP256R1())
    jetzt = dt.datetime.now(dt.timezone.utc)
    n = lambda t: x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, t)])           # noqa: E731
    z = (x509.CertificateBuilder().subject_name(n("relay.firma.at")).issuer_name(n("Test CA")).public_key(k.public_key())
         .serial_number(7).not_valid_before(jetzt - dt.timedelta(days=90)).not_valid_after(jetzt + dt.timedelta(days=tage))
         .add_extension(x509.SubjectAlternativeName([x509.DNSName("relay.firma.at")]), False).sign(k, hashes.SHA256()))
    return pkcs12.serialize_key_and_certificates(b"x", k, z, None, serialization.NoEncryption())


def test_abgelaufenes_zertifikat_ersetzt_das_gueltige_nicht(relay):  # noqa: F811
    from pathlib import Path
    import config
    import tls_cert
    tls_cert.install_pfx(_pfx(30), "", "relay.firma.at")
    da = Path(config.SMTP_TLS_CERT).read_bytes()
    with pytest.raises(ValueError, match="abgelaufen"):
        tls_cert.install_pfx(_pfx(-10), "", "relay.firma.at")
    assert Path(config.SMTP_TLS_CERT).read_bytes() == da


@pytest.mark.parametrize("bekannt", [True, False])
def test_zu_grosse_mail_steht_im_protokoll(relay, monkeypatch, bekannt):  # noqa: F811
    import mail_audit
    import main
    import relay_hosts
    if bekannt:
        relay_hosts.speichern(IP)
    da = []
    monkeypatch.setattr(mail_audit, "log_event", lambda **k: da.append(k))
    s = object.__new__(main._LenientSMTP)
    s.session, s.data_size_limit = _Sitzung(IP), 32 * 1024 * 1024
    s._zu_gross_merken("scan@firma.at", 45 * 1024 * 1024)
    assert [(d["quelle"], d["error"]) for d in da] == ([(IP, "Mail zu groß: 45 MB, höchstens 32 MB")] if bekannt else [])


@pytest.mark.parametrize("inhalt, antwort, grund", [
    (b"x" * 70 + b"\r\n", 552, "Mail zu groß"), (b"x" * 5000 + b"\r\n", 500, "länger als")])
def test_ablehnung_waehrend_der_daten_steht_im_protokoll(relay, monkeypatch, inhalt, antwort, grund):  # noqa: F811
    """Ohne SIZE merkt der Server die Größe erst beim Lesen und antwortet am Handler vorbei. Über echtes SMTP."""
    import smtplib
    import socket

    import mail_audit
    import main
    import relay_hosts
    from aiosmtpd.controller import Controller
    relay_hosts.speichern("127.0.0.1")
    da = []
    monkeypatch.setattr(mail_audit, "log_event", lambda **k: da.append(k))
    with socket.socket() as frei:
        frei.bind(("127.0.0.1", 0))
        port = frei.getsockname()[1]

    class _C(Controller):
        def factory(self):
            return main._LenientSMTP(self.handler, data_size_limit=20000, hostname="relay")

    class _H:
        async def handle_DATA(self, server, session, envelope):
            return "250 OK"
    c = _C(_H(), hostname="127.0.0.1", port=port)
    c.start()
    try:
        with smtplib.SMTP("127.0.0.1", port, timeout=10) as s:
            s.ehlo()
            s.docmd("MAIL FROM:<scan@firma.at>")
            s.docmd("RCPT TO:<anna@firma.at>")
            assert s.data(b"Subject: x\r\n\r\n" + inhalt * (400 if antwort == 552 else 1))[0] == antwort
            assert not s.docmd("NOOP")[0] == 500
    finally:
        c.stop()
    assert len(da) == 1 and grund in da[0]["error"] and da[0]["recipients"] == ["anna@firma.at"] and da[0]["action"] == "relay_abgelehnt"


@pytest.mark.parametrize("werte, geht", [
    ({"EXO_SMARTHOST": " contoso-com.mail.protection.outlook.com "}, True), ({"EXO_SMARTHOST": ""}, True), ({"EXO_SMARTHOST": "10.0.0.5"}, True),
    ({"EXO_SMARTHOST": "http://bla bla"}, False), ({"EXO_PORT": 25}, True), ({"EXO_PORT": "99999"}, False), ({"EXO_PORT": ""}, False),
    ({"ADRESSEN_ZUSAETZLICH": ["anna@firma.at", "@firma.at", ""]}, True), ({"ADRESSEN_ZUSAETZLICH": ["das ist keine adresse"]}, False)])
def test_einstellungen_lehnen_unsinn_ab(client, werte, geht):  # noqa: F811
    r = client.post("/api/einstellungen", json=werte)
    assert (r.status_code == 200) is geht, r.text
    assert geht or r.json()["error"]


def test_smarthost_test_sagt_was_los_ist(relay, monkeypatch):  # noqa: F811
    import socket
    import settings_store
    import smarthost
    settings_store.update({"EXO_SMARTHOST": "gibt-es-nicht.example", "TRANSPORT_MODUS": "smarthost"})
    monkeypatch.setattr(smarthost, "modus", lambda: "smarthost")

    def verbinden(*a, **k):
        raise socket.gaierror(8, "nodename nor servname provided")
    monkeypatch.setattr(smarthost, "verbinden", verbinden)
    d = smarthost.verbindungstest()
    assert d["ok"] is False and "Der Server gibt-es-nicht.example wurde nicht gefunden" in d["text"] and "nodename" in d["text"]


@pytest.mark.parametrize("mit_login", [False, True])
def test_anmeldung_nur_dort_angeboten_wo_es_sie_gibt(relay, monkeypatch, mit_login):  # noqa: F811
    """Port 25 kennt keine Anmeldung. Gerät mit gespeichertem Kennwort: kein „535“, sondern Klartext und eine Zeile im Protokoll."""
    import smtplib
    import socket

    import mail_audit
    import main
    import relay_hosts
    from aiosmtpd.controller import Controller
    from aiosmtpd.smtp import AuthResult
    relay_hosts.speichern("127.0.0.1")
    da = []
    monkeypatch.setattr(mail_audit, "log_event", lambda **k: da.append(k))
    with socket.socket() as frei:
        frei.bind(("127.0.0.1", 0))
        port = frei.getsockname()[1]
    zusatz = dict(auth_required=True, authenticator=lambda *a: AuthResult(success=True)) if mit_login else {}

    class _C(Controller):
        def factory(self):
            return main._LenientSMTP(self.handler, hostname="relay", auth_require_tls=False, **zusatz)

    class _H:
        async def handle_DATA(self, server, session, envelope):
            return "250 OK"
    c = _C(_H(), hostname="127.0.0.1", port=port)
    c.start()
    try:
        with smtplib.SMTP("127.0.0.1", port, timeout=10) as s:
            s.ehlo()
            assert s.has_extn("auth") is mit_login and s.has_extn("size")
            code, text = s.docmd("AUTH", "PLAIN AGEAYg==")
            assert (code == 235) is mit_login
            if not mit_login:
                assert code == 503 and b"ausschalten" in text
                assert s.sendmail("scan@firma.at", ["anna@firma.at"], "Subject: x\r\n\r\nx") == {}, "danach geht es ohne Anmeldung weiter"
    finally:
        c.stop()
    assert len(da) == (0 if mit_login else 1) and all("Kennwort" in d["error"] for d in da)
