"""Obergrenzen am SMTP-Listener und Steuerzeichen in Adressen — am echten Listener auf 127.0.0.1."""
import socket
import ssl
import time

import pytest

import main
import settings_store
import smtp_grenzen as g
import smtp_proxy
import smtp_relay


def _zertifikat(ordner):
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    jetzt = dt.datetime.now(dt.timezone.utc)
    z = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
         .serial_number(1).not_valid_before(jetzt - dt.timedelta(days=1)).not_valid_after(jetzt + dt.timedelta(days=1))
         .sign(k, hashes.SHA256()))
    (ordner / "z.pem").write_bytes(z.public_bytes(serialization.Encoding.PEM) + k.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(ordner / "z.pem")
    return ctx


@pytest.fixture
def lauscher(monkeypatch, tmp_path):
    werte = {g.EMPFAENGER: 100, g.VERBINDUNGEN: 20, g.JE_ADRESSE: 0}
    echt = settings_store.get
    monkeypatch.setattr(settings_store, "get", lambda k, *a, **kw: werte.get(k) if k in werte else echt(k, *a, **kw))
    monkeypatch.setattr(smtp_relay, "ist_relay_quelle", lambda ip: True)
    monkeypatch.setattr(smtp_relay, "ist_vorgelagertes_gateway", lambda ip: False)
    monkeypatch.setattr(smtp_proxy, "ist_proxy", lambda ip: False)
    monkeypatch.setattr(g, "_offen", {})
    monkeypatch.setattr(g, "_gemeldet", {})
    gezaehlt = []
    monkeypatch.setattr(main._LenientSMTP, "grenze_erreicht", lambda self, art: gezaehlt.append(art))
    mails = []

    class Annahme:
        async def handle_DATA(self, server, session, envelope):
            mails.append(list(envelope.rcpt_tos))
            return "250 OK"

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    c = main._LenientController(Annahme(), hostname="127.0.0.1", port=port, tls_context=_zertifikat(tmp_path))
    c.start()
    offen = []

    def verbinden():
        s = socket.create_connection(("127.0.0.1", port), 5)
        s.settimeout(5)
        offen.append(s)
        return s, s.recv(400).decode()

    yield {"werte": werte, "verbinden": verbinden, "mails": mails, "gezaehlt": gezaehlt}
    for s in offen:
        s.close()
    c.stop()


def _sag(s, text):
    s.sendall(text.encode("utf-8") + b"\r\n")
    aus = b""
    while not aus.endswith(b"\r\n") or aus.splitlines()[-1][3:4] == b"-":
        neu = s.recv(8192)
        if not neu:
            break
        aus += neu
    return aus.decode().splitlines()[-1]


def _warten(bedingung):
    ende = time.monotonic() + 5
    while not bedingung() and time.monotonic() < ende:
        time.sleep(0.02)
    assert bedingung()


def test_zu_viele_verbindungen_vorlaeufig_abgelehnt_und_wieder_frei(lauscher, caplog):
    offen = [lauscher["verbinden"]() for _ in range(20)]
    assert all(b.startswith("220") for _s, b in offen)
    for _ in range(3):
        s, gruss = lauscher["verbinden"]()
        assert gruss.startswith("421 ") and s.recv(10) == b""
    assert lauscher["gezaehlt"] == ["verbindung"] * 3 and g._offen == {"127.0.0.1": 20}
    offen[0][0].close()
    _warten(lambda: g._offen["127.0.0.1"] == 19)
    s, gruss = lauscher["verbinden"]()
    assert gruss.startswith("220") and _sag(s, "EHLO x").startswith("250")
    assert not [r for r in caplog.records if r.name == "asyncio"], "Fehler beim Aufräumen abgelehnter Verbindungen"


def test_grenze_je_adresse(lauscher, monkeypatch):
    lauscher["werte"].update({g.VERBINDUNGEN: 0, g.JE_ADRESSE: 5})
    assert [lauscher["verbinden"]()[1][:3] for _ in range(6)] == ["220"] * 5 + ["421"]
    # Hinter Firewall oder vorgelagertem Gateway teilen sich viele Absender eine Adresse.
    monkeypatch.setattr(smtp_relay, "ist_vorgelagertes_gateway", lambda ip: True)
    assert lauscher["verbinden"]()[1].startswith("220")


def test_starttls_zaehlt_die_verbindung_nur_einmal(lauscher):
    s, _ = lauscher["verbinden"]()
    _sag(s, "EHLO x")
    assert _sag(s, "STARTTLS").startswith("220")
    ctx = ssl._create_unverified_context()
    t = ctx.wrap_socket(s)
    t.settimeout(5)
    assert _sag(t, "EHLO x").startswith("250") and g._offen == {"127.0.0.1": 1}
    t.close()
    _warten(lambda: g._offen == {})


def test_empfaenger_ueber_der_grenze_werden_zurueckgestellt_die_uebrigen_zugestellt(lauscher):
    s, _ = lauscher["verbinden"]()
    _sag(s, "EHLO x")
    _sag(s, "MAIL FROM:<a@firma.example>")
    antworten = [_sag(s, f"RCPT TO:<n{i}@firma.example>")[:3] for i in range(103)]
    assert antworten == ["250"] * 100 + ["452"] * 3 and lauscher["gezaehlt"] == ["empfaenger"] * 3
    _sag(s, "DATA")
    assert _sag(s, "Subject: x\r\n\r\nx\r\n.").startswith("250")
    assert [len(m) for m in lauscher["mails"]] == [100]
    _sag(s, "MAIL FROM:<a@firma.example>")
    assert _sag(s, "RCPT TO:<rest@firma.example>").startswith("250"), "der nächste Durchgang beginnt bei null"


@pytest.mark.parametrize("zeichen", ["\r", "\n", "\t", "\x00", "\x1b", "\x7f", "\x85", " "])
def test_steuerzeichen_in_adressen_abgewiesen(lauscher, zeichen):
    if zeichen == "\n":
        assert g.hat_steuerzeichen("a\nb")                    # am Listener endet die Zeile dort
        return
    s, _ = lauscher["verbinden"]()
    _sag(s, "EHLO x")
    assert _sag(s, f'MAIL FROM:<"a{zeichen}b"@firma.example>').startswith("553")
    assert _sag(s, "MAIL FROM:<a@firma.example>").startswith("250")
    assert _sag(s, f'RCPT TO:<"a{zeichen}b"@firma.example>').startswith("553")
    assert _sag(s, "RCPT TO:<jörg@firma.example>").startswith("250")


def test_null_ist_keine_grenze(lauscher):
    lauscher["werte"].update(dict.fromkeys(g.WERTE, 0))
    assert all(lauscher["verbinden"]()[1].startswith("220") for _ in range(30))


@pytest.mark.parametrize("wert, ok", [("1000", 1000), (0, 0), (100, 100), (99, None), (-1, None), ("viele", None), ("", None),
                                      (50001, None), (True, None)])
def test_eingabe_geprueft(wert, ok):
    d = {g.EMPFAENGER: wert}
    if ok is None:
        with pytest.raises(ValueError, match="Empfänger je Mail"):
            g.pruefen(d)
    else:
        g.pruefen(d)
        assert d == {g.EMPFAENGER: ok}


def test_kaputter_wert_in_der_datei_faellt_auf_die_vorgabe(monkeypatch):
    for w in (None, "x", -5, True):
        monkeypatch.setattr(settings_store, "get", lambda k, *a, w=w, **kw: w)
        assert g.grenze(g.EMPFAENGER) == 1000

