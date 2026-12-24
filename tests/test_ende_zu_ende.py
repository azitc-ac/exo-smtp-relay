"""Ende zu Ende: ein echter Listener, ein echter Smarthost-Ersatz, echtes SMTP.

Die Einheitentests prüfen die Entscheidung; dieser Test prüft, dass sie im
laufenden Dienst auch getroffen wird — mit aiosmtpd, STARTTLS-Pflicht und
smtplib, so wie ein Drucker es täte. Ports werden vom Betriebssystem vergeben.
"""
import smtplib
import socket
import sys
from pathlib import Path

import pytest
from aiosmtpd.controller import Controller

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import zert_hilfe  # noqa: E402


def _freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Senke:
    """Der Smarthost-Ersatz: nimmt alles an und merkt es sich."""
    def __init__(self):
        self.post = []

    async def handle_DATA(self, server, session, envelope):
        self.post.append((envelope.mail_from, list(envelope.rcpt_tos), envelope.content))
        return "250 OK"


@pytest.fixture
def dienst(einstellungen, monkeypatch, tmp_path):
    import config
    import exo_mailboxes
    import relay_hosts
    import tls_cert
    import mail_audit
    import main
    import smarthost

    monkeypatch.setattr(config, "SMTP_TLS_CERT", str(tmp_path / "cert.pem"))
    monkeypatch.setattr(config, "SMTP_TLS_KEY", str(tmp_path / "key.pem"))
    zert_hilfe.ablegen("relay.firma.at")
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    monkeypatch.setattr(mail_audit, "DB_PATH", tmp_path / "mail_audit.db")
    mail_audit.init_db()
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"chefin@firma.at", "lager@firma.at"})

    senke = _Senke()
    senke_port = _freier_port()
    senke_ctl = Controller(senke, hostname="127.0.0.1", server_hostname="localhost", port=senke_port)
    senke_ctl.start()
    # Der Smarthost-Ersatz spricht kein STARTTLS — direkt einliefern.
    def _send(mail_from, rcpt_tos, content):
        with smtplib.SMTP("127.0.0.1", senke_port, timeout=10) as s:
            s.sendmail(mail_from, rcpt_tos, content)
    monkeypatch.setattr(smarthost, "send", _send)

    relay_port = _freier_port()
    tls_ctx = main._build_tls_context()
    from handler import RelayHandler
    relay_ctl = main._LenientController(RelayHandler(), hostname="127.0.0.1", server_hostname="localhost", port=relay_port,
                                        tls_context=tls_ctx, require_starttls=True)
    relay_ctl.start()
    try:
        yield {"port": relay_port, "senke": senke, "werte": einstellungen, "relay_hosts": relay_hosts}
    finally:
        relay_ctl.stop()
        senke_ctl.stop()


NACHRICHT = b"From: drucker@firma.at\r\nTo: chefin@firma.at\r\nSubject: Scan\r\n\r\nAnbei.\r\n"


def test_eingetragenes_geraet_liefert_ohne_starttls_ein(dienst):
    dienst["relay_hosts"].speichern("127.0.0.1", kommentar="Testdrucker")
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        s.ehlo()
        assert s.has_extn("starttls"), "STARTTLS wird weiterhin ANGEBOTEN"
        s.sendmail("drucker@firma.at", ["chefin@firma.at"], NACHRICHT)
    assert len(dienst["senke"].post) == 1
    von, an, inhalt = dienst["senke"].post[0]
    assert von == "drucker@firma.at" and an == ["chefin@firma.at"]
    assert inhalt.startswith(b"Received: from [127.0.0.1]")
    assert b"Subject: Scan" in inhalt


def test_unbekanntes_geraet_wird_bei_rcpt_mit_grund_abgewiesen(dienst, monkeypatch):
    """Nicht „530 Must issue a STARTTLS command first“ und danach „554 5.7.1 Access denied“ —
    wer das liest, sucht den Fehler am Zertifikat. Abgewiesen wird schon bei RCPT, ohne STARTTLS, mit Adresse und Weg zur Freigabe; nichts kommt durch.
    Als „fremde“ Adresse dient 127.0.0.1, indem die eigenen Adressen umgebogen werden."""
    import testmail
    monkeypatch.setattr(testmail, "eigene_quellen", lambda: {"10.99.0.250"})
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        s.ehlo()
        with pytest.raises(smtplib.SMTPRecipientsRefused) as e:
            s.sendmail("drucker@firma.at", ["chefin@firma.at", "lager@firma.at"], NACHRICHT)
    assert set(e.value.recipients) == {"chefin@firma.at", "lager@firma.at"}
    code, text = e.value.recipients["chefin@firma.at"]
    assert code == 554, (code, text)
    assert b"127.0.0.1 nicht freigegeben" in text and b"unter Geraete" in text, text
    assert dienst["senke"].post == []
    abgewiesen = dienst["relay_hosts"].abgewiesene()
    assert [(a["ip"], a["absender"], a["anzahl"]) for a in abgewiesen] == [("127.0.0.1", "drucker@firma.at", 1)]


def test_eigene_adresse_ohne_kennung_bleibt_bei_starttls_und_wird_abgewiesen(dienst):
    """Die eigene Adresse des Servers (Testmail-Weg) behält die STARTTLS-Pflicht und wird
    ohne gültige Einmal-Kennung bei DATA abgewiesen — der Server ist kein Gerät."""
    import ssl
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        s.ehlo()
        with pytest.raises(smtplib.SMTPResponseException) as e:
            s.sendmail("drucker@firma.at", ["chefin@firma.at"], NACHRICHT)
        assert e.value.smtp_code == 530
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        s.ehlo()
        s.starttls(context=ctx)
        s.ehlo()
        with pytest.raises(smtplib.SMTPDataError) as e:
            s.sendmail("drucker@firma.at", ["chefin@firma.at"], NACHRICHT)
        assert e.value.smtp_code == 554 and b"nicht freigegeben" in e.value.smtp_error
    assert dienst["senke"].post == []


def test_fremder_absender_wird_mit_550_abgelehnt(dienst):
    dienst["relay_hosts"].speichern("127.0.0.1")
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        with pytest.raises(smtplib.SMTPDataError) as e:
            s.sendmail("rechnung@bank.example", ["chefin@firma.at"], NACHRICHT)
        assert e.value.smtp_code == 550
    assert dienst["senke"].post == []


def test_mail_from_mit_fremden_parametern_wird_angenommen(dienst):
    """Manche Geräte hängen `AUTH=<>` an MAIL FROM — das darf kein 555 geben."""
    dienst["relay_hosts"].speichern("127.0.0.1")
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        s.ehlo()
        code, _ = s.docmd("MAIL FROM:<drucker@firma.at> AUTH=<> XFOO=1")
        assert code == 250
        code, _ = s.docmd("RCPT TO:<chefin@firma.at>")
        assert code == 250
        s.rset()


def test_smtp_ascii():
    import main
    assert main.smtp_ascii("550 5.7.1 Absenderdomäne für das Relay — „nicht“ zulässig…") == \
        '550 5.7.1 Absenderdomaene fuer das Relay - "nicht" zulaessig...'
    assert main.smtp_ascii("451 Zeichen € bleibt erkennbar") == "451 Zeichen ? bleibt erkennbar"


def test_jede_smtp_antwort_im_code_wird_lesbar_ascii():
    """Die Abweisung nicht freigegebener Geräte darf nicht „Relay ? Geraete eintragen“ zeigen (ein
    Zeichen ohne Eintrag in main._ASCII_ERSATZ wird zu „?“). Deshalb: Jedes Zeichen außerhalb
    ASCII in einer SMTP-Antwort im Code (Literal bzw. f-String, der mit „NNN N.N.N“ beginnt)
    muss eine Umschreibung haben — ein neues Sonderzeichen macht diesen Test rot."""
    import ast
    import re
    from pathlib import Path
    import main
    app = Path(main.__file__).resolve().parent
    antwort = re.compile(r"^[245]\d\d[ -][245]\.\d")
    fehlend, gefunden = {}, 0
    for datei in app.rglob("*.py"):
        for knoten in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
            if isinstance(knoten, ast.JoinedStr):
                teile = [v.value for v in knoten.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
            elif isinstance(knoten, ast.Constant) and isinstance(knoten.value, str):
                teile = [knoten.value]
            else:
                continue
            if not teile or not antwort.match(teile[0]):
                continue
            gefunden += 1
            for z in "".join(teile):
                if ord(z) > 127 and ord(z) not in main._ASCII_ERSATZ:
                    fehlend.setdefault(z, set()).add(datei.name)
    assert gefunden >= 5, f"nur {gefunden} SMTP-Antworten gefunden — Muster prüfen"
    assert not fehlend, f"ohne Umschreibung (würde zu „?“): {fehlend}"
    from handler import abweisung_geraet
    assert "?" not in main.smtp_ascii(abweisung_geraet("10.1.5.7")), main.smtp_ascii(abweisung_geraet("10.1.5.7"))


def test_ablehnung_mit_umlaut_kommt_als_ascii_an(dienst):
    """Wie im Gateway: Die Texte in smtp_relay.py (gespiegelt) tragen
    Umlaute. Ohne Umschreibung würfe aiosmtpd (SMTPUTF8 aus) beim Senden, und
    das Gerät bekäme „500 Error: (UnicodeEncodeError)“ statt der 550."""
    dienst["relay_hosts"].speichern("127.0.0.1")
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        with pytest.raises(smtplib.SMTPDataError) as e:
            s.sendmail("rechnung@bank.example", ["chefin@firma.at"], NACHRICHT)
    assert e.value.smtp_code == 550, e.value
    assert e.value.smtp_error.decode("ascii") == "5.7.1 Absenderdomaene fuer das Relay nicht zulaessig"
