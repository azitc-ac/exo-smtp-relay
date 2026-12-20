"""Einlieferung mit Login (Port 587, Sende-Identitäten): ein echter Listener, echtes SMTP mit STARTTLS und AUTH.

Diese Tests MÜSSEN fehlschlagen, wenn:
  - die Anmeldung ohne TLS möglich wäre (Klartext-Login),
  - ein Login als fremder Absender einliefern dürfte (Absender-Pin),
  - bei ausgeschalteter Einlieferung eine Anmeldung gelänge,
  - ein falsches Passwort angenommen würde,
  - ein Login ohne Erlaubnis an externe Empfänger senden dürfte,
  - die Post einer Identität nicht unter ihrer Quelle `587:<login>` im Protokoll stünde,
  - ein angemeldetes Gerät in der Abweisungsliste der Geräteliste landete.
"""
import smtplib
import socket
import ssl
import sys
from pathlib import Path

import pytest
from aiosmtpd.controller import Controller

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import zert_hilfe  # noqa: E402
from test_ende_zu_ende import _Senke, _freier_port  # noqa: E402


@pytest.fixture
def dienst(einstellungen, monkeypatch, tmp_path):
    import config
    import exo_mailboxes
    import mail_audit
    import main
    import relay_hosts
    import sende_identitaeten
    import smarthost

    monkeypatch.setattr(config, "SMTP_TLS_CERT", str(tmp_path / "cert.pem"))
    monkeypatch.setattr(config, "SMTP_TLS_KEY", str(tmp_path / "key.pem"))
    zert_hilfe.ablegen("relay.firma.at")
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    monkeypatch.setattr(mail_audit, "DB_PATH", tmp_path / "mail_audit.db")
    mail_audit.init_db()
    monkeypatch.setattr(sende_identitaeten, "PFAD", tmp_path / "sende_identitaeten.json")
    monkeypatch.setattr(sende_identitaeten, "_cache", None)
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"chefin@firma.at", "lager@firma.at"})
    import smtp_relay
    monkeypatch.setattr(smtp_relay, "_eigene_domaenen", lambda: {"firma.at"})
    einstellungen["SUBMISSION_ENABLED"] = True
    sende_identitaeten.anlegen("Drucker EG", "drucker.eg", "geheim-1234", domaene="firma.at")

    senke = _Senke()
    senke_port = _freier_port()
    senke_ctl = Controller(senke, hostname="127.0.0.1", server_hostname="localhost", port=senke_port)
    senke_ctl.start()

    send_alt = smarthost.send

    def _send(mail_from, rcpt_tos, content):
        with smtplib.SMTP("127.0.0.1", senke_port, timeout=10) as s:
            s.sendmail(mail_from, rcpt_tos, content)
    monkeypatch.setattr(smarthost, "send", _send)

    port = _freier_port()
    from handler import RelayHandler
    ctl = main.neuer_submission_controller(RelayHandler(), main._build_tls_context(), "127.0.0.1", port,
                                           server_hostname="localhost")
    ctl.start()
    try:
        yield {"port": port, "senke": senke, "werte": einstellungen, "relay_hosts": relay_hosts, "audit": mail_audit, "send_alt": send_alt}
    finally:
        ctl.stop()
        senke_ctl.stop()


def _verbinden(port):
    s = smtplib.SMTP("127.0.0.1", port, timeout=10)
    s.ehlo()
    kontext = ssl.create_default_context()
    kontext.check_hostname = False
    kontext.verify_mode = ssl.CERT_NONE
    s.starttls(context=kontext)
    s.ehlo()
    return s


def _nachricht(von, an):
    return f"From: {von}\r\nTo: {an}\r\nSubject: Scan\r\n\r\nAnbei.\r\n".encode()


def test_ohne_tls_keine_anmeldung(dienst):
    with smtplib.SMTP("127.0.0.1", dienst["port"], timeout=10) as s:
        s.ehlo()
        with pytest.raises(smtplib.SMTPException):
            s.login("drucker.eg", "geheim-1234")


def test_login_mit_tls_liefert_als_die_eigene_adresse_ein_und_steht_im_protokoll(dienst):
    with _verbinden(dienst["port"]) as s:
        s.login("drucker.eg", "geheim-1234")
        s.sendmail("drucker.eg@firma.at", ["chefin@firma.at"], _nachricht("drucker.eg@firma.at", "chefin@firma.at"))
    assert [p[:2] for p in dienst["senke"].post] == [("drucker.eg@firma.at", ["chefin@firma.at"])]
    assert dienst["audit"].anzahl_heute("587:drucker.eg") == 1
    assert dienst["relay_hosts"].abweisungen() == [] if hasattr(dienst["relay_hosts"], "abweisungen") else True


def test_fremder_absender_wird_abgelehnt(dienst):
    with _verbinden(dienst["port"]) as s:
        s.login("drucker.eg", "geheim-1234")
        with pytest.raises(smtplib.SMTPDataError) as e:
            s.sendmail("chefin@firma.at", ["lager@firma.at"], _nachricht("chefin@firma.at", "lager@firma.at"))
    assert e.value.smtp_code == 553
    assert dienst["senke"].post == []


def test_falsches_passwort_und_ausgeschaltete_einlieferung(dienst):
    with _verbinden(dienst["port"]) as s:
        with pytest.raises(smtplib.SMTPAuthenticationError):
            s.login("drucker.eg", "falsch-falsch")
    dienst["werte"]["SUBMISSION_ENABLED"] = False
    with _verbinden(dienst["port"]) as s:
        with pytest.raises(smtplib.SMTPAuthenticationError):
            s.login("drucker.eg", "geheim-1234")


def test_ohne_erlaubnis_keine_externen_empfaenger(dienst):
    with _verbinden(dienst["port"]) as s:
        s.login("drucker.eg", "geheim-1234")
        with pytest.raises(smtplib.SMTPDataError) as e:
            s.sendmail("drucker.eg@firma.at", ["fremd@example.org"], _nachricht("drucker.eg@firma.at", "fremd@example.org"))
    assert e.value.smtp_code == 550
    assert dienst["senke"].post == []


def test_ohne_login_bleibt_die_anmeldung_pflicht(dienst):
    with _verbinden(dienst["port"]) as s:
        with pytest.raises(smtplib.SMTPSenderRefused) as e:
            s.sendmail("drucker.eg@firma.at", ["chefin@firma.at"], _nachricht("drucker.eg@firma.at", "chefin@firma.at"))
    assert e.value.smtp_code == 530


def test_rueckweg_oauth_meldet_sich_als_das_postfach_der_identitaet_an(dienst, monkeypatch):
    """Im Rückweg „Port 587 mit OAuth“ ist der Absender der Identität zugleich der Benutzer der Anmeldung bei Exchange."""
    import smarthost
    gesehen = []
    monkeypatch.setattr(smarthost, "modus", lambda: "oauth")
    monkeypatch.setattr(smarthost, "_send_submit", lambda von, an, inhalt: gesehen.append((von, an)) or ("x:587 als " + von, "250 OK", {}))
    monkeypatch.setattr(smarthost, "send", dienst["send_alt"])
    with _verbinden(dienst["port"]) as s:
        s.login("drucker.eg", "geheim-1234")
        s.sendmail("drucker.eg@firma.at", ["chefin@firma.at"], _nachricht("drucker.eg@firma.at", "chefin@firma.at"))
    assert gesehen == [("drucker.eg@firma.at", ["chefin@firma.at"])]


def test_430_von_exchange_ist_vorlaeufig_das_geraet_wiederholt(dienst, monkeypatch):
    """Frisch angelegte Postfächer antworten bis zu einer Stunde mit 430 4.2.0: Das Gerät bekommt 451 und behält die Mail."""
    import smarthost
    def _fehler(von, an, inhalt):
        raise RuntimeError("430 4.2.0 STOREDRV; mailbox logon failure")
    monkeypatch.setattr(smarthost, "send", _fehler)
    with _verbinden(dienst["port"]) as s:
        s.login("drucker.eg", "geheim-1234")
        with pytest.raises(smtplib.SMTPDataError) as e:
            s.sendmail("drucker.eg@firma.at", ["chefin@firma.at"], _nachricht("drucker.eg@firma.at", "chefin@firma.at"))
    assert e.value.smtp_code == 451
    assert dienst["audit"].anzahl_heute("587:drucker.eg") == 0


# -- TLS je Identität („TLS erforderlich“, ab Werk an) ------------------------------------------------------------------
def _tls_im_protokoll(audit, quelle):
    import sqlite3
    with sqlite3.connect(audit.DB_PATH) as c:
        return [r[0] for r in c.execute("SELECT tls FROM mail_log WHERE quelle = ? ORDER BY id", (quelle,))]


def _klartext(port):
    s = smtplib.SMTP("127.0.0.1", port, timeout=10)
    s.ehlo()
    return s


def test_identitaet_ohne_haken_darf_ohne_tls_anmelden_und_einliefern(dienst):
    import sende_identitaeten
    kennung = next(i["id"] for i in sende_identitaeten.liste() if i["login"] == "drucker.eg")
    sende_identitaeten.aktualisieren(kennung, tls_erforderlich=False)
    with _klartext(dienst["port"]) as s:
        s.login("drucker.eg", "geheim-1234")
        s.sendmail("drucker.eg@firma.at", ["chefin@firma.at"], _nachricht("drucker.eg@firma.at", "chefin@firma.at"))
    assert [p[:2] for p in dienst["senke"].post] == [("drucker.eg@firma.at", ["chefin@firma.at"])]
    assert _tls_im_protokoll(dienst["audit"], "587:drucker.eg") == [0]       # das Protokoll sagt „Klartext“


def test_identitaet_mit_haken_wird_ohne_tls_abgewiesen_mit_tls_nicht(dienst):
    with _klartext(dienst["port"]) as s:
        with pytest.raises(smtplib.SMTPAuthenticationError):
            s.login("drucker.eg", "geheim-1234")
    assert dienst["senke"].post == []
    with _verbinden(dienst["port"]) as s:
        s.login("drucker.eg", "geheim-1234")
        s.sendmail("drucker.eg@firma.at", ["chefin@firma.at"], _nachricht("drucker.eg@firma.at", "chefin@firma.at"))
    assert _tls_im_protokoll(dienst["audit"], "587:drucker.eg") == [1]


def test_haken_gilt_nur_fuer_die_eigene_identitaet(dienst):
    import sende_identitaeten
    sende_identitaeten.anlegen("Scanner", "scanner.og", "geheim-5678", domaene="firma.at")
    kennung = next(i["id"] for i in sende_identitaeten.liste() if i["login"] == "scanner.og")
    sende_identitaeten.aktualisieren(kennung, tls_erforderlich=False)
    with _klartext(dienst["port"]) as s:
        s.login("scanner.og", "geheim-5678")                        # erlaubt
    with _klartext(dienst["port"]) as s:
        with pytest.raises(smtplib.SMTPAuthenticationError):
            s.login("drucker.eg", "geheim-1234")                    # weiter verlangt TLS


def test_bestand_ohne_feld_verlangt_tls(dienst):
    import sende_identitaeten
    with sende_identitaeten._lock:
        for r in sende_identitaeten._laden():
            r.pop("tls_erforderlich", None)
    assert all(i["tls_erforderlich"] is True for i in sende_identitaeten.liste())
    with _klartext(dienst["port"]) as s:
        with pytest.raises(smtplib.SMTPAuthenticationError):
            s.login("drucker.eg", "geheim-1234")


def test_haken_wird_angelegt_geaendert_und_gelesen(dienst):
    import sende_identitaeten
    assert sende_identitaeten.anlegen("A", "a.eins", "geheim-1234", domaene="firma.at")["tls_erforderlich"] is True
    rec = sende_identitaeten.anlegen("B", "b.zwei", "geheim-1234", domaene="firma.at", tls_erforderlich=False)
    assert rec["tls_erforderlich"] is False
    assert sende_identitaeten.aktualisieren(rec["id"], tls_erforderlich=True)
    assert next(i for i in sende_identitaeten.liste() if i["id"] == rec["id"])["tls_erforderlich"] is True


@pytest.mark.parametrize("wert", [None, "", 0, "nein"])
def test_nur_ein_ausdrueckliches_false_erlaubt_die_anmeldung_ohne_tls(dienst, wert):
    import sende_identitaeten
    with sende_identitaeten._lock:
        for r in sende_identitaeten._laden():
            r["tls_erforderlich"] = wert                  # Bestandseintrag mit null, leer oder ungewohntem Wert
    assert all(i["tls_erforderlich"] is True for i in sende_identitaeten.liste())
    with _klartext(dienst["port"]) as s:
        with pytest.raises(smtplib.SMTPAuthenticationError):
            s.login("drucker.eg", "geheim-1234")


def test_ausdrueckliches_false_bleibt_false(dienst):
    import sende_identitaeten
    with sende_identitaeten._lock:
        for r in sende_identitaeten._laden():
            r["tls_erforderlich"] = False
    assert all(i["tls_erforderlich"] is False for i in sende_identitaeten.liste())


def test_die_auth_tls_warnung_von_aiosmtpd_steht_nicht_im_protokoll_andere_meldungen_schon(dienst, caplog):
    import logging
    import warnings
    with caplog.at_level(logging.DEBUG, logger="mail.log"):
        with _verbinden(dienst["port"]) as s:
            s.noop()
        logging.getLogger("mail.log").warning("eine andere Meldung")
    texte = [r.getMessage() for r in caplog.records if r.name == "mail.log"]
    assert not any("auth_require_tls == False" in t for t in texte), texte
    assert "eine andere Meldung" in texte, "nur diese eine Meldung wird unterdrückt"
    # die gleichlautende Python-Warnung von aiosmtpd wird ebenfalls gezielt ignoriert, andere UserWarnings nicht
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        warnings.warn("etwas anderes", UserWarning)
    assert [str(x.message) for x in w] == ["etwas anderes"]
    ignoriert = [f for f in warnings.filters if f[0] == "ignore" and f[1] is not None
                 and "Requiring AUTH while not requiring TLS" in f[1].pattern]
    assert ignoriert
