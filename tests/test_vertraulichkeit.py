"""Vertraulichkeit: Ein Bcc-Kopf verrät dem Direktversand-Empfänger die verdeckten Empfänger."""
import pytest

import direktversand
import direktweg

MAIL = (b"From: a@firma.at\r\nTo: x@example.net\r\nBcc: geheim@example.org,\r\n\tnoch@example.org\r\n"
        b"Subject: Hallo\r\nresent-BCC: auch@example.org\r\nDate: Fri, 11 Dec 2026 10:00:00 +0000\r\nMessage-ID: <1@firma.at>\r\n"
        b"\r\nBcc: im Rumpf bleibt\r\n")


def test_bcc_und_resent_bcc_samt_fortsetzung_entfernt_rest_byte_genau():
    aus = direktversand.kopf_bereinigen(MAIL)
    assert b"geheim" not in aus and b"noch@" not in aus and b"auch@" not in aus
    assert aus == (b"From: a@firma.at\r\nTo: x@example.net\r\nSubject: Hallo\r\n"
                   b"Date: Fri, 11 Dec 2026 10:00:00 +0000\r\nMessage-ID: <1@firma.at>\r\n\r\nBcc: im Rumpf bleibt\r\n")


_KOPF = b"Date: Fri, 11 Dec 2026 10:00:00 +0000\nMessage-ID: <1@firma.at>\n"


@pytest.mark.parametrize("mail", [b"Subject: x\r\nDate: Fri, 11 Dec 2026 10:00:00 +0000\r\nMessage-ID: <1@firma.at>\r\n\r\nhallo\r\n",
                                  b"Subject: x\n" + _KOPF + b"\nhallo\n", b"Subject: x\n" + _KOPF + b"\n"])
def test_ohne_bcc_unveraendert(mail):
    assert direktversand.kopf_bereinigen(mail) == mail


def test_lf_zeilenenden():
    assert (direktversand.kopf_bereinigen(b"To: a@x.de\nBcc: b@x.de\nSubject: s\n" + _KOPF + b"\nBcc: b\n")
            == b"To: a@x.de\nSubject: s\n" + _KOPF + b"\nBcc: b\n")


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
    monkeypatch.setattr(direktversand, "_VERBORGENE_KOEPFE", ())
    direktweg.senden("a@firma.at", ["x@example.net"], MAIL)
    assert b"geheim@example.org" in gesehen[1], "Gegenprobe: ohne Entfernung steht das Bcc im Kopf"
