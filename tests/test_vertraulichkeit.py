"""Vertraulichkeit: Ein Bcc-Kopf verrät dem Direktversand-Empfänger die verdeckten Empfänger."""
import pytest

import direktweg

MAIL = (b"From: a@firma.at\r\nTo: x@example.net\r\nBcc: geheim@example.org,\r\n\tnoch@example.org\r\n"
        b"Subject: Hallo\r\nresent-BCC: auch@example.org\r\nDate: Fri, 11 Dec 2026 10:00:00 +0000\r\n"
        b"\r\nBcc: im Rumpf bleibt\r\n")


def test_bcc_und_resent_bcc_samt_fortsetzung_entfernt_rest_byte_genau():
    aus = direktweg.bcc_entfernen(MAIL)
    assert b"geheim" not in aus and b"noch@" not in aus and b"auch@" not in aus
    assert aus == (b"From: a@firma.at\r\nTo: x@example.net\r\nSubject: Hallo\r\n"
                   b"Date: Fri, 11 Dec 2026 10:00:00 +0000\r\n\r\nBcc: im Rumpf bleibt\r\n")


@pytest.mark.parametrize("mail", [b"Subject: x\r\n\r\nhallo\r\n", b"Subject: x\n\nhallo\n", b"Subject: x\n\n"])
def test_ohne_bcc_unveraendert(mail):
    assert direktweg.bcc_entfernen(mail) == mail


def test_lf_zeilenenden():
    assert direktweg.bcc_entfernen(b"To: a@x.de\nBcc: b@x.de\nSubject: s\n\nBcc: b\n") == b"To: a@x.de\nSubject: s\n\nBcc: b\n"


def test_bcc_geht_nicht_an_den_postfix(monkeypatch):
    """Durch den echten Sendeweg: Was Postfix bekommt, enthält kein Bcc. Gegenprobe: ohne die Entfernung ja."""
    import direktversand
    import dkim_signatur
    import smarthost
    gesehen = []

    class _Smtp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): return 250, b"ok"
        def data(self, m): return 250, b"ok"
        def sendmail(self, von, empf, inhalt):
            gesehen.append(inhalt)
            return {}
    monkeypatch.setattr(smarthost, "verbinden", lambda *a: _Smtp())
    monkeypatch.setattr(direktweg, "helo", lambda: "relay.example.com")
    monkeypatch.setattr(direktweg.nur_docker, "pruefen", lambda: None)
    monkeypatch.setattr(dkim_signatur, "signieren", lambda c: (c, "ohne"))
    direktweg.senden("a@firma.at", ["x@example.net"], MAIL)
    assert b"geheim@example.org" not in gesehen[0] and b"Bcc:" not in gesehen[0].split(b"\r\n\r\n")[0]
    monkeypatch.setattr(direktweg, "bcc_entfernen", lambda c: c)
    direktweg.senden("a@firma.at", ["x@example.net"], MAIL)
    assert b"geheim@example.org" in gesehen[1], "Gegenprobe: ohne Entfernung steht das Bcc im Kopf"
