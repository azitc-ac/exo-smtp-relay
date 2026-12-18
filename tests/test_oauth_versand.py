"""„587 mit OAuth“: Versand und Verbindungstest über XOAUTH2, je Flow der richtige Benutzer, Klartext bei Ablehnung."""
import base64
import smtplib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_oauth_rueckweg import speicher  # noqa: F401,E402


class _Kanal(smtplib.SMTP):
    """Echtes `smtplib.SMTP.auth`, aber ohne Netz: `docmd` zeichnet auf und antwortet wie der Server."""
    aufgezeichnet: list = []
    erlaubt = ("user=app@example.com\x01auth=Bearer TOK\x01\x01",)

    def __init__(self, *a, **k):
        super().__init__()
        self.esmtp_features = {"auth": "xoauth2"}
        self.ehlo_resp = b"ok"
        self.does_esmtp = True

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def ehlo(self, name=""): return (250, b"ok")
    def starttls(self, **k): return (220, b"ok")

    def docmd(self, cmd, args=""):
        _Kanal.aufgezeichnet.append((cmd, args))
        if cmd == "AUTH":
            mech, _, roh = args.partition(" ")
            klar = base64.b64decode(roh).decode() if roh else ""
            if klar in _Kanal.erlaubt:
                return 235, b"2.7.0 Authentication successful"
            return 535, b"5.7.3 Authentication unsuccessful"
        return 250, b"ok"


@pytest.fixture
def kanal(monkeypatch):
    import smarthost
    _Kanal.aufgezeichnet = []
    _Kanal.erlaubt = ("user=app@example.com\x01auth=Bearer TOK\x01\x01",)
    monkeypatch.setattr(smarthost, "verbinden", lambda *a, **k: _Kanal())
    return _Kanal


def _delegiert(speicher, monkeypatch, **mehr):
    import oauth_rueckweg
    s = speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "authcode", "OAUTH_CLIENT_ID": "app-1",
                  "OAUTH_USER": "admin@example.com", **mehr})
    monkeypatch.setattr(oauth_rueckweg, "token_delegiert",
                        lambda c, t: oauth_rueckweg.Token("TOK", 1e12, "admin@example.com"))
    return s


def test_xoauth2_wird_im_richtigen_format_gesendet(speicher, monkeypatch, kanal):
    import smarthost
    _delegiert(speicher, monkeypatch)
    kanal.erlaubt = ("user=admin@example.com\x01auth=Bearer TOK\x01\x01",)
    r = smarthost.verbindungstest()
    assert r["ok"] is True and "OAuth erfolgreich (als admin@example.com)" in r["text"]
    assert [c for c in kanal.aufgezeichnet if c[0] == "AUTH"][0][1].startswith("XOAUTH2 ")


def test_falscher_benutzer_gibt_klartext_statt_rohantwort(speicher, monkeypatch, kanal):
    import smarthost
    _delegiert(speicher, monkeypatch)
    kanal.erlaubt = ("user=jemand-anderes@example.com\x01auth=Bearer TOK\x01\x01",)
    r = smarthost.verbindungstest()
    assert r["ok"] is False and "Benutzer in der Anmeldung" in r["text"] and "5.7.3" not in r["text"]


def test_clientcredentials_nimmt_den_absender_als_benutzer(speicher, monkeypatch, kanal):
    import oauth_app
    import oauth_rueckweg
    import smarthost
    speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "clientcredentials", "OAUTH_CLIENT_ID": "app-1",
              "OAUTH_TENANT": "t-1", "OAUTH_APP_AUTH": "secret"})
    oauth_app.secret_setzen("das-secret")
    aufrufe = []
    monkeypatch.setattr(oauth_rueckweg, "token_app",
                        lambda c, t, cred: aufrufe.append((c, t, cred)) or oauth_rueckweg.Token("TOK", 1e12))
    r = smarthost.verbindungstest("app@example.com")
    assert r["ok"] is True and "(als app@example.com)" in r["text"]
    assert aufrufe == [("app-1", "t-1", "das-secret")]


def test_clientcredentials_mit_zertifikat_reicht_schluessel_und_fingerabdruck_weiter(speicher, monkeypatch, kanal):
    import oauth_app
    import oauth_rueckweg
    import smarthost
    speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "clientcredentials", "OAUTH_CLIENT_ID": "app-1",
              "OAUTH_TENANT": "t-1"})
    info = oauth_app.zertifikat_erzeugen()
    aufrufe = []
    monkeypatch.setattr(oauth_rueckweg, "token_app",
                        lambda c, t, cred: aufrufe.append(cred) or oauth_rueckweg.Token("TOK", 1e12))
    assert smarthost.verbindungstest("app@example.com")["ok"] is True
    assert aufrufe[0]["thumbprint"].upper() == info["thumbprint"] and aufrufe[0]["private_key"].startswith("-----BEGIN")


def test_clientcredentials_ohne_absender_sagt_was_fehlt(speicher, kanal):
    import oauth_app
    import smarthost
    speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "clientcredentials", "OAUTH_CLIENT_ID": "app-1",
              "OAUTH_TENANT": "t-1"})
    oauth_app.zertifikat_erzeugen()
    r = smarthost.verbindungstest()
    assert r["ok"] is False and "Absenderadresse" in r["text"]


def test_clientcredentials_ohne_zertifikat_und_secret_sagt_was_fehlt(speicher, kanal):
    import smarthost
    speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "clientcredentials", "OAUTH_CLIENT_ID": "app-1",
              "OAUTH_TENANT": "t-1"})
    r = smarthost.verbindungstest("app@example.com")
    assert r["ok"] is False and "Zertifikat der App fehlt" in r["text"]
    assert smarthost.oauth_bereit() is False


def test_versand_meldet_fehler_im_klartext_und_ohne_token(speicher, monkeypatch, kanal):
    import smarthost
    _delegiert(speicher, monkeypatch)
    kanal.erlaubt = ()
    with pytest.raises(RuntimeError) as e:
        smarthost._send_submit("a@example.com", ["b@example.com"], b"x")
    assert "TOK" not in str(e.value) and "Exchange" in str(e.value)


def test_bereit_je_flow(speicher, monkeypatch, tmp_path):
    import geheimspeicher
    import oauth_app
    import oauth_rueckweg
    import smarthost
    import config
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    alt = geheimspeicher.backend_setzen(geheimspeicher.SchluesseldateiBackend())
    try:
        speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "authcode", "OAUTH_CLIENT_ID": "app-1"})
        assert smarthost.oauth_bereit() is False, "ohne gespeicherte Anmeldung nicht bereit"
        geheimspeicher.schreiben(oauth_rueckweg.REFRESH_NAME, "R")
        assert smarthost.oauth_bereit() is True
        speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "clientcredentials", "OAUTH_CLIENT_ID": "app-1"})
        assert smarthost.oauth_bereit() is False, "ohne Mandant, Zertifikat und Secret nicht bereit"
        speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "clientcredentials", "OAUTH_CLIENT_ID": "app-1",
                  "OAUTH_TENANT": "t-1"})
        assert smarthost.oauth_bereit() is False, "ohne Zertifikat und Secret nicht bereit"
        oauth_app.zertifikat_erzeugen()
        assert smarthost.oauth_bereit() is True
    finally:
        geheimspeicher.backend_setzen(alt)
