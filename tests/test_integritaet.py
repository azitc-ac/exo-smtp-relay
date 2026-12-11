"""Integrität: Inhalt und Anhänge kommen unverändert an, die DKIM-Signatur passt zum gesendeten Inhalt."""
import email
import os

import pytest

import direktweg

BIN = bytes(range(256)) * 40                         # Binäranhang mit allen Bytewerten
GRENZE = b"=_grenze_1"


def _mail(eol: bytes, rumpf_extra: bytes = b"") -> bytes:
    z = [b"From: Buchhaltung <buchhaltung@example.com>", b"To: kunde@contoso.com", b"Subject: Rechnung",
         b"Date: Sat, 05 Dec 2026 10:00:00 +0000", b"Message-ID: <1@example.com>", b"MIME-Version: 1.0",
         b'Content-Type: multipart/mixed; boundary="' + GRENZE + b'"', b"", b"--" + GRENZE,
         b"Content-Type: text/plain; charset=utf-8", b"Content-Transfer-Encoding: 8bit", b"",
         "Grüße — äöü ß ".encode() + b"x" * 3000 + rumpf_extra,                       # lange Zeile, 8bit
         b"--" + GRENZE, b"Content-Type: application/octet-stream", b"Content-Transfer-Encoding: binary",
         b'Content-Disposition: attachment; filename="a.bin"', b"", BIN, b"--" + GRENZE + b"--", b""]
    return eol.join(z)


@pytest.fixture
def postfix(monkeypatch):
    """Ersatz-Postfix: schreibt mit, was er bekommt."""
    import direktversand
    import smarthost
    empfangen = []

    class _Smtp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): return 250, b"ok"
        def starttls(self, context=None): return 220, b"ok"
        def data(self, m): return 250, b"ok"
        def sendmail(self, von, empf, inhalt):
            empfangen.append(inhalt)
            return {}
    monkeypatch.setattr(smarthost, "verbinden", lambda *a: _Smtp())
    monkeypatch.setattr(direktweg, "helo", lambda: "relay.example.com")
    monkeypatch.setattr(direktweg.nur_docker, "pruefen", lambda: None)
    monkeypatch.setattr(smarthost, "_client_tls_context", lambda: None)
    return empfangen


def _rumpf(inhalt: bytes) -> bytes:
    for t in (b"\r\n\r\n", b"\n\n"):
        i = inhalt.find(t)
        if i >= 0:
            return inhalt[i + len(t):]
    return b""


@pytest.mark.parametrize("eol", [b"\r\n", b"\n"], ids=["crlf", "lf"])
def test_direktweg_laesst_rumpf_und_anhang_byte_gleich(postfix, monkeypatch, eol):
    import dkim_signatur
    monkeypatch.setattr(dkim_signatur, "signieren", lambda c: (c, "ohne"))
    mail = _mail(eol)
    direktweg.senden("buchhaltung@example.com", ["kunde@contoso.com"], mail)
    assert _rumpf(postfix[0]) == _rumpf(mail), "Rumpf (Text, Anhang, Grenzen) verändert"
    anhang = [p for p in email.message_from_bytes(postfix[0]).walk() if p.get_filename() == "a.bin"][0]
    assert anhang.get_payload(decode=True).rstrip(b"\r\n") == BIN.rstrip(b"\r\n")


def test_rueckweg_zu_exchange_reicht_den_inhalt_unveraendert_weiter(postfix, einstellungen):
    import smarthost
    einstellungen.update({"EXO_SMARTHOST": "exo.invalid", "EXO_PORT": 25, "EXO_SUBMIT_MODE": "smarthost"})
    mail = _mail(b"\r\n")
    smarthost.send("buchhaltung@example.com", ["chefin@firma.at"], mail)
    assert postfix[0] == mail


def test_dkim_signatur_passt_zum_gesendeten_inhalt(postfix, einstellungen, monkeypatch, tmp_path):
    dkim = pytest.importorskip("dkim", reason="dkimpy gibt es nur im Docker-Image")
    import config
    import dkim_signatur
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    einstellungen.update({"DKIM_DOMAINS": {}, "DKIM_WECHSEL": {}, "DKIM_ALT": {}})
    eintrag = dkim_signatur.schluessel_erzeugen("example.com", "s1")
    dns = {(eintrag["name"] + ".").encode(): eintrag["wert"].encode()}
    mail = _mail(b"\r\n") .replace(b"Subject: Rechnung", b"Subject: Rechnung\r\nBcc: geheim@example.org")
    direktweg.senden("buchhaltung@example.com", ["kunde@contoso.com"], mail)
    gesendet = postfix[0]
    assert gesendet.startswith(b"DKIM-Signature:") and b"geheim@example.org" not in gesendet
    assert dkim.verify(gesendet, dnsfunc=lambda name, timeout=5: dns.get(name, b""))
    # Gegenprobe: Ein Byte im Rumpf geändert → Signatur ungültig (sonst prüfte der Test nichts)
    kaputt = gesendet.replace(b"Gr\xc3\xbc\xc3\x9fe", b"Gr\xc3\xbc\xc3\x9fx")
    assert kaputt != gesendet
    assert not dkim.verify(kaputt, dnsfunc=lambda name, timeout=5: dns.get(name, b""))
