"""Störungen per Mail: wann gemeldet wird, über welchen Weg, und dass eine Entwarnung nur kommt, wenn sie stimmt."""
import socket
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy

import pytest
from aiosmtpd.controller import Controller

import settings_store
import stoermeldung

T0 = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
STOER = {"titel": "Zustellung an Exchange gestört", "text": "Text", "ort": "Einstellungen"}


def nach(minuten):
    return T0 + timedelta(minutes=minuten)


@pytest.fixture
def werte(monkeypatch):
    w = {**settings_store.DEFAULTS, "SETUP_COMPLETE": True, "SMTP_RELAY_ENABLED": True, "STOERUNG_AN": True,
         "STOERUNG_EMPFAENGER": ["it@example.net"], "PUBLIC_HOSTNAME": "relay.example.com", "EXO_SMARTHOST": "contoso-com.mail.protection.outlook.com"}
    monkeypatch.setattr(settings_store, "get", lambda k, d=None: w.get(k, d))
    monkeypatch.setattr(settings_store, "update", w.update)
    return w


@pytest.fixture
def lage(monkeypatch, werte):
    """Störungen und Versand steuerbar; `post` sammelt (Betreff, Text)."""
    class Lage:
        offen, geht, post, zuletzt = {}, True, [], "relay_fehler"
    la = Lage()
    la.offen, la.post = {}, []

    def senden(betreff, text):
        if la.geht:
            la.post.append((betreff, text))
        return la.geht, "Probe"
    monkeypatch.setattr(stoermeldung, "aktuelle", lambda: {k: dict(v) for k, v in la.offen.items()})
    monkeypatch.setattr(stoermeldung, "senden", senden)
    import mail_audit
    monkeypatch.setattr(mail_audit, "letzte_uebergabe", lambda: {"action": la.zuletzt})
    return la


def test_kurzer_aussetzer_ist_keine_mail(lage):
    lage.offen = {"zustellung": STOER}
    assert stoermeldung.takt(T0) == "nichts"
    lage.offen = {}
    assert stoermeldung.takt(nach(5)) == "nichts" and lage.post == []
    # und die Wartezeit beginnt danach von vorn
    lage.offen = {"zustellung": STOER}
    assert stoermeldung.takt(nach(10)) == "nichts"


def test_meldung_einmal_dann_taeglich_dann_behoben(lage):
    lage.offen = {"zustellung": STOER}
    stoermeldung.takt(T0)
    assert stoermeldung.takt(nach(5)) == "gesendet"
    assert lage.post[0][0].startswith("Störung: Zustellung an Exchange gestört")
    assert stoermeldung.takt(nach(10)) == "nichts" and len(lage.post) == 1
    assert stoermeldung.takt(nach(5 + 24 * 60)) == "gesendet"
    assert lage.post[1][0].startswith("Störung besteht weiter")
    lage.offen, lage.zuletzt = {}, "relay"
    assert stoermeldung.takt(nach(6 + 24 * 60)) == "gesendet"
    assert lage.post[2][0].startswith("Behoben: Zustellung an Exchange gestört")
    assert stoermeldung.takt(nach(7 + 24 * 60)) == "nichts"


def test_keine_entwarnung_nur_weil_keine_post_mehr_kommt(lage):
    """Zustellfehler zählen nur 24 Stunden zurück. Danach ist die Zahl null, ohne dass etwas durchging."""
    lage.offen = {"zustellung": STOER}
    stoermeldung.takt(T0)
    stoermeldung.takt(nach(5))
    lage.offen, lage.zuletzt = {}, "relay_fehler"
    assert stoermeldung.takt(nach(26 * 60)) == "nichts" and len(lage.post) == 1
    lage.zuletzt = "relay"
    assert stoermeldung.takt(nach(27 * 60)) == "gesendet" and "Behoben" in lage.post[-1][0]


def test_gescheiterter_versand_gilt_nicht_als_gemeldet(lage, werte):
    lage.offen, lage.geht = {"speicher": {**STOER, "titel": "Speicher wird knapp"}}, False
    assert stoermeldung.takt(T0) == "gescheitert"
    assert stoermeldung.stand()["zustand"] == "fehler"
    lage.geht = True
    assert stoermeldung.takt(nach(5)) == "nichts"             # nicht alle fünf Minuten gegen einen toten Server
    assert stoermeldung.takt(nach(30)) == "gesendet" and lage.post[0][0].startswith("Störung: Speicher")


def test_schlimmer_geworden_ist_keine_entwarnung(lage):
    lage.offen = {"speicher": {**STOER, "titel": "Speicher wird knapp"}}
    stoermeldung.takt(T0)
    lage.offen = {"speicher-voll": {**STOER, "titel": "Speicher fast voll"}}
    assert stoermeldung.takt(nach(5)) == "gesendet"
    betreff, text = lage.post[-1]
    assert betreff.startswith("Störung: Speicher fast voll") and "Behoben" not in text
    lage.offen = {}
    stoermeldung.takt(nach(10))
    assert lage.post[-1][0].startswith("Behoben: Speicher fast voll –")


def test_ausgeschaltet_oder_ohne_empfaenger_geschieht_nichts(lage, werte):
    lage.offen = {"speicher": STOER}
    werte["STOERUNG_AN"] = False
    assert stoermeldung.takt(T0) == "aus"
    werte["STOERUNG_AN"], werte["STOERUNG_EMPFAENGER"] = True, []
    assert stoermeldung.takt(T0) == "aus" and lage.post == []


# ── Zustände ─────────────────────────────────────────────────────────────────

@pytest.fixture
def ruhig(monkeypatch, werte):
    import exo_mailboxes
    import mail_audit
    import speicher
    import tls_cert
    monkeypatch.setattr(mail_audit, "zustellfehler_offen", lambda: 0)
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"a@example.com"})
    monkeypatch.setattr(speicher, "stand", lambda: {"zustand": "ok", "text": ""})
    monkeypatch.setattr(tls_cert, "info", lambda: {"vorhanden": False})
    return monkeypatch


def test_zustaende(ruhig, werte):
    import exo_mailboxes
    import mail_audit
    import speicher
    assert stoermeldung.aktuelle() == {}
    ruhig.setattr(mail_audit, "zustellfehler_offen", lambda: 3)
    ruhig.setattr(exo_mailboxes, "known_addresses", lambda: set())
    ruhig.setattr(speicher, "stand", lambda: {"zustand": "fehler", "text": "0,3 GB frei"})
    werte["SMTP_RELAY_ENABLED"] = False
    assert set(stoermeldung.aktuelle()) == {"zustellung", "adressen", "speicher-voll", "relay-aus"}


def test_eine_kaputte_pruefung_verdeckt_die_anderen_nicht(ruhig):
    import mail_audit
    import speicher

    def kaputt():
        raise OSError("weg")
    ruhig.setattr(mail_audit, "zustellfehler_offen", kaputt)
    ruhig.setattr(speicher, "stand", lambda: {"zustand": "warnung", "text": "1 GB frei"})
    assert set(stoermeldung.aktuelle()) == {"speicher"}


@pytest.mark.parametrize("tage,automatisch,kennung", [
    (20, False, None), (14, False, "tls"), (14, True, None), (7, True, "tls"), (-1, True, "tls-abgelaufen")])
def test_zertifikat_bei_automatik_erst_wenn_sie_offenbar_scheitert(ruhig, tage, automatisch, kennung):
    import erneuerung
    import tls_cert
    ruhig.setattr(tls_cert, "info", lambda: {"vorhanden": True, "tage_rest": tage})
    ruhig.setattr(erneuerung, "zustand", lambda st=None: {"automatisch": automatisch})
    assert set(stoermeldung.aktuelle()) == ({kennung} if kennung else set())


# ── Versand über echte SMTP-Server ───────────────────────────────────────────

class _Server:
    def __init__(self, antwort="250 OK"):
        self.post, self.antwort = [], antwort

    async def handle_DATA(self, server, session, envelope):
        self.post.append(envelope)
        return self.antwort


@pytest.fixture
def server():
    laufend = []

    def start(**kw):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        c = Controller(_Server(**kw), hostname="127.0.0.1", port=port, server_hostname="localhost")
        c.start()
        laufend.append(c)
        return c.handler, port
    yield start
    for c in laufend:
        c.stop()


def test_zweiter_weg_zuerst_exchange_bleibt_unberuehrt(werte, server, monkeypatch):
    import smarthost
    zweiter, port = server()
    werte.update(STOERUNG_HOST="127.0.0.1", STOERUNG_PORT=port, STOERUNG_ABSENDER="relay@example.net")
    monkeypatch.setattr(smarthost, "send", lambda *a: pytest.fail("Exchange darf hier nicht gefragt werden"))
    ok, was = stoermeldung.senden("Störung: Ümlaut", "Größe\nzwei")
    assert ok and was == "gesendet über den zweiten Weg"
    e = zweiter.post[0]
    m = message_from_bytes(e.content, policy=policy.default)
    assert e.mail_from == "relay@example.net" and e.rcpt_tos == ["it@example.net"]
    assert m["Subject"] == "Störung: Ümlaut" and "Größe" in m.get_content() and m["Auto-Submitted"] == "auto-generated"
    assert b"\n" not in e.content.replace(b"\r\n", b"")       # Exchange lehnt einzelne LF ab


def test_scheitert_der_zweite_weg_geht_es_ueber_exchange(werte, server, monkeypatch):
    import smarthost
    _, port = server(antwort="554 nein")
    werte.update(STOERUNG_HOST="127.0.0.1", STOERUNG_PORT=port)
    gesendet = []
    monkeypatch.setattr(smarthost, "send", lambda von, an, inhalt: gesendet.append(an) or {"abgelehnt": {}})
    ok, was = stoermeldung.senden("B", "T")
    assert ok and gesendet == [["it@example.net"]] and "vorher gescheitert" in was
    # Der Test meldet den kaputten zweiten Weg trotzdem als Fehler.
    p = stoermeldung.probe()
    assert not p["ok"] and "zweiten Weg gescheitert" in p["text"] and "Über Exchange gesendet" in p["text"]


def test_lehnt_exchange_alle_ab_ist_das_kein_erfolg(werte, monkeypatch):
    import smarthost
    monkeypatch.setattr(smarthost, "send", lambda von, an, inhalt: {"abgelehnt": {"it@example.net": (550, "unbekannt")}})
    ok, was = stoermeldung.senden("B", "T")
    assert not ok and "550" in was


def test_kennwort_geht_nie_unverschluesselt_hinaus(werte, server):
    import smtplib
    zweiter, port = server()
    werte.update(STOERUNG_HOST="127.0.0.1", STOERUNG_PORT=port, STOERUNG_USER="u@example.net", STOERUNG_PW="geheim")
    versucht = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(smtplib.SMTP, "login", lambda *a, **k: versucht.append(a))
        with pytest.raises(RuntimeError, match="STARTTLS"):
            stoermeldung._ueber_zweiten_weg(stoermeldung._nachricht("B", "T", ["it@example.net"]), ["it@example.net"])
    assert versucht == [] and zweiter.post == []


# ── Speichern ────────────────────────────────────────────────────────────────

GUT = {"an": True, "empfaenger": "it@example.net, hans@example.org", "host": "smtp.example.net", "port": 587,
       "benutzer": "u@example.net", "kennwort": "geheim"}


@pytest.mark.parametrize("aenderung,satz", [
    ({"empfaenger": ""}, "mindestens eine Adresse"), ({"empfaenger": "quatsch"}, "Keine Mailadresse"),
    ({"host": "http://x y"}, "nur der Name"), ({"host": "smtp.office365.com"}, "derselbe Weg"),
    ({"host": "Contoso-com.mail.protection.outlook.com."}, "derselbe Weg|nur der Name"),
    ({"port": 99999}, "Port"), ({"kennwort": ""}, "fehlt das Passwort"), ({"absender": "x"}, "Absender")])
def test_unbrauchbare_angaben_werden_abgelehnt(werte, aenderung, satz):
    vorher = dict(werte)
    with pytest.raises(ValueError, match=satz):
        stoermeldung.speichern({**GUT, **aenderung})
    assert werte == vorher


def test_kennwort_bleibt_und_verschwindet_mit_dem_server(werte):
    stoermeldung.speichern(GUT)
    assert werte["STOERUNG_EMPFAENGER"] == ["it@example.net", "hans@example.org"]
    stoermeldung.speichern({**GUT, "kennwort": ""})
    assert werte["STOERUNG_PW"] == "geheim"
    # Anderer Server: Das alte Kennwort darf nicht dorthin gehen.
    with pytest.raises(ValueError, match="fehlt das Passwort"):
        stoermeldung.speichern({**GUT, "kennwort": "", "host": "smtp.example.org"})
    stoermeldung.speichern({**GUT, "kennwort": "", "host": "", "benutzer": ""})
    assert werte["STOERUNG_PW"] == ""


def test_stand_sagt_dass_der_zweite_weg_fehlt(werte):
    assert stoermeldung.stand()["zustand"] == "warnung" and "ohne zweiten Weg" in stoermeldung.stand()["text"]
    werte["STOERUNG_HOST"] = "smtp.example.net"
    assert stoermeldung.stand()["zustand"] == "ok"


def test_zeitplaner_ruft_den_takt():
    import inspect
    import scheduler
    assert "stoermeldung.takt()" in inspect.getsource(scheduler._lauf)
