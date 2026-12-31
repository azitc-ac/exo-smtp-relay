"""Empfänger-Bilanz: Jeder Empfänger aus RCPT TO hat genau ein Ergebnis — zugestellt, abgewiesen
(5xx, Bericht oder Antwort im Dialog) oder zurückgehalten (4xx, 451 an das Gerät). Nie keines, nie zwei.

Die Prüfung steht UNABHÄNGIG vom Code: Ein Ersatz-SMTP-Server schreibt mit, wen er angenommen hat; aus
dieser Mitschrift und den Antworten des Handlers wird die Bilanz neu gerechnet (`_probleme`)."""
import ast
import asyncio
import email
import re
import smtplib
from pathlib import Path

import pytest

import direktversand
import direktweg

WURZEL = Path(__file__).resolve().parent.parent
ABSENDER = "scanner@firma.at"

EXO_A, EXO_B = "chefin@firma.at", "chef2@filiale.example.com"
EXT_A, EXT_B = "kunde@example.net", "kunde2@example.org"

MENGEN = {
    "nur-exo": [EXO_A],
    "nur-direkt": [EXT_A],
    "exo+direkt": [EXO_A, EXT_A],
    "2exo+1direkt": [EXO_A, EXO_B, EXT_A],
    "1exo+2direkt": [EXO_A, EXT_A, EXT_B],
}
F5, V4 = (550, "5.1.1 User unknown"), (450, "4.2.0 Try again later")


def _regel(*paare):
    return dict(paare)


AUSGAENGE = {
    "alle-ok": {},
    "direkt-5xx": {EXT_A: F5},
    "exo-5xx": {EXO_A: F5},
    "alle-5xx": {EXO_A: F5, EXO_B: F5, EXT_A: F5, EXT_B: F5},
    "direkt-4xx": {EXT_A: V4},
    "exo-4xx": {EXO_A: V4},
    "5xx+4xx": {EXT_A: F5, EXO_A: V4},
    "alle-4xx": {EXO_A: V4, EXO_B: V4, EXT_A: V4, EXT_B: V4},
}


class _Weg:
    """Mitschrift des Ersatz-Servers (Postfix und Exchange)."""
    def __init__(self):
        self.regeln, self.angenommen, self.berichte, self.inhalte = {}, [], [], []


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    import config
    import exo_mailboxes
    import mail_audit
    import relay_hosts
    import smarthost
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(exo_mailboxes, "known_addresses",
                        lambda: {"chefin@firma.at", "@filiale.example.com"})
    einstellungen.update({"PUBLIC_HOSTNAME": "relay.example.com", "TENANT_DOMAIN": "firma.onmicrosoft.com",
                          "DIREKT_ENABLED": True, "DIREKT_MODUS": "mx", "DIREKT_HELO": "",
                          "DIREKT_SMARTHOST_PORT": 587, "EXO_SMARTHOST": "exo.invalid", "EXO_PORT": 25,
                          "EXO_SUBMIT_MODE": "smarthost", "SMTP_QUELL_NETZE": ["10.1.5.0/24"]})
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    relay_hosts.speichern("192.0.2.30", kommentar="Kopierer", extern=True)
    weg = _Weg()
    weg.audit = []
    monkeypatch.setattr(mail_audit, "log_event", lambda **kw: weg.audit.append(kw))

    class _Smtp:
        def __init__(self, host):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def ehlo(self):
            return 250, b"ok"

        def starttls(self, context=None):
            return 220, b"ok"

        def data(self, msg):
            return 250, b"2.6.0 Queued"

        def sendmail(self, von, empf, inhalt):
            abgelehnt = {r: weg.regeln[r] for r in empf if r in weg.regeln and von != ""}
            if len(abgelehnt) == len(empf):
                raise smtplib.SMTPRecipientsRefused(abgelehnt)
            self.data(inhalt)
            weg.inhalte.append((self.host, list(empf), inhalt))
            for r in empf:
                if r not in abgelehnt:
                    (weg.berichte if von == "" else weg.angenommen).append((r, inhalt if von == "" else b""))
            return {r: (c, t.encode()) for r, (c, t) in abgelehnt.items()}

    monkeypatch.setattr(smarthost, "verbinden", lambda host, port, timeout: _Smtp(host))
    monkeypatch.setattr(smarthost, "_client_tls_context", lambda: None)
    import dkim_signatur
    monkeypatch.setattr(dkim_signatur, "signieren", lambda c, **k: (c, "ohne Signatur"))

    class _S:
        peer, ssl = ("192.0.2.30", 5000), None

    class _U:
        def __init__(self, empf, absender, inhalt=None):
            self.mail_from, self.rcpt_tos = absender, list(empf)
            self.content = inhalt or b"From: scanner@firma.at\r\nSubject: Scan\r\nMessage-ID: <1@x>\r\n\r\nAnbei.\r\n"

    def lauf(empf, absender=ABSENDER, inhalt=None):
        import handler
        return asyncio.run(handler.RelayHandler().handle_DATA(None, _S(), _U(empf, absender, inhalt)))
    weg.lauf = lauf
    return weg


def _probleme(weg, empfaenger, antworten):
    """Bilanz aus der Mitschrift neu rechnen. → Liste der Verstöße (leer = in Ordnung)."""
    p = []
    angenommen = [r for r, _ in weg.angenommen]
    fest = {r for r in empfaenger if r in weg.regeln and 500 <= weg.regeln[r][0] < 600}
    vorl = {r for r in empfaenger if r in weg.regeln and weg.regeln[r][0] < 500}
    if len(angenommen) != len(set(angenommen)):
        p.append(f"doppelt zugestellt: {angenommen}")
    for r in empfaenger:
        if r in weg.regeln and r in angenommen:
            p.append(f"abgelehnter Empfänger trotzdem zugestellt: {r}")
    letzte = antworten[-1]
    zugestellt = set(angenommen)
    if letzte.startswith("250"):
        # angenommen: jeder Empfänger ist zugestellt oder (5xx) im Bericht genannt — nie still weg
        berichtet = {r for _, b in weg.berichte for r in fest if r.encode() in b}
        verloren = [r for r in empfaenger if r not in zugestellt and r not in berichtet]
        if verloren:
            p.append(f"still verloren (250 ohne Zustellung/Bericht): {verloren}")
    elif letzte.startswith("550"):
        if zugestellt:
            p.append("550 trotz Zustellung an andere Empfänger")
    elif letzte.startswith("451"):
        if not vorl and not all(r in zugestellt for r in empfaenger):
            p.append("451 ohne zurückgehaltenen Empfänger")
    else:
        p.append(f"unerwartete Antwort {letzte}")
    return p


@pytest.mark.parametrize("ausgang", list(AUSGAENGE))
@pytest.mark.parametrize("menge", list(MENGEN))
def test_jeder_empfaenger_genau_ein_ergebnis(lage, menge, ausgang):
    empf = MENGEN[menge]
    lage.regeln = {r: v for r, v in AUSGAENGE[ausgang].items() if r in empf}
    antworten = []
    antworten.append(lage.lauf(empf))
    # 4xx: Das Gerät wiederholt, bis die Antwort nicht mehr 451 ist (der Server hat sich "erholt")
    for _ in range(3):
        if not antworten[-1].startswith("451"):
            break
        lage.regeln = {r: v for r, v in lage.regeln.items() if v[0] >= 500}
        antworten.append(lage.lauf(empf))
    # Nach der Erholung gelten nur noch die endgültigen Ablehnungen (die vorläufigen sind weg)
    assert _probleme(lage, empf, antworten) == []
    assert len(lage.berichte) <= 1, "höchstens ein Bericht je Mail"


def test_bericht_nur_einmal_auch_bei_wiederholung(lage):
    lage.regeln = {EXT_A: F5, EXO_A: V4}
    assert lage.lauf([EXO_A, EXT_A]).startswith("451")
    lage.regeln = {EXT_A: F5}                       # Exchange erholt sich; EXT_A bleibt abgelehnt
    assert lage.lauf([EXO_A, EXT_A]).startswith("250")
    assert [r for r, _ in lage.angenommen] == [EXO_A]
    assert len(lage.berichte) == 1 and EXT_A.encode() in lage.berichte[0][1]


def test_bericht_ist_multipart_report_mit_originalkopf(lage):
    lage.regeln = {EXT_A: F5}
    assert lage.lauf([EXO_A, EXT_A]).startswith("250")
    an, inhalt = lage.berichte[0]
    assert an == ABSENDER
    m = email.message_from_bytes(inhalt)
    assert m.get_content_type() == "multipart/report" and m.get_param("report-type") == "delivery-status"
    typen = [p.get_content_type() for p in m.walk()]
    assert "message/delivery-status" in typen and "text/rfc822-headers" in typen
    assert "Subject: Scan" in inhalt.decode() and EXT_A in inhalt.decode()
    assert m["Auto-Submitted"] == "auto-replied"


def test_bericht_nennt_den_statuscode_des_servers(lage):
    lage.regeln = {EXT_A: F5}
    lage.lauf([EXO_A, EXT_A])
    assert "Status: 5.1.1" in lage.berichte[0][1].decode(), "der erweiterte Code des Servers (5.1.1), nicht 5.0.0"
    import ablehnung
    assert ablehnung._status(550, "kein erweiterter Code") == "5.0.0"
    assert ablehnung._status(0, "") == "5.0.0"


@pytest.mark.parametrize("kopf", [
    b"Subject: Rechnung\r\n", "Subject: Prüfung\r\n".encode(), "Subject: Prüfung\r\n".encode("latin-1"),
    b"X-Lang: " + b"a" * 5000 + b"\r\n", b"Subject: ohne CR\nX-A: 1\n"], ids=["ASCII", "UTF-8", "Latin-1", "lang", "nur LF"])
def test_bericht_kommt_bei_einem_strengen_server_an(kopf):
    """Mit bloßem LF ist der Bericht eine überlange Zeile (500), mit rohen Umlauten ließ er sich gar nicht bauen."""
    import smtplib
    from aiosmtpd.controller import Controller
    import ablehnung
    da = []

    class Strenge:
        async def handle_DATA(self, server, session, envelope):
            da.append(envelope.content)
            return "250 OK"
    c = Controller(Strenge(), hostname="127.0.0.1", port=0, server_hostname="mx.firma.example")
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        c.port = s.getsockname()[1]
    c.start()
    try:
        bericht = ablehnung.ndr_bauen(ABSENDER, {EXT_A: (550, "5.1.1 not found")}, b"From: " + ABSENDER.encode() + b"\r\n" + kopf + b"\r\nText")
        with smtplib.SMTP("127.0.0.1", c.port, timeout=10) as smtp:
            smtp.sendmail("", [ABSENDER], bericht)
    finally:
        c.stop()
    assert len(da) == 1 and b"\n" not in da[0].replace(b"\r\n", b"")
    import email
    m = email.message_from_bytes(da[0])
    assert m.get_content_type() == "multipart/report" and [t.get_content_type() for t in m.get_payload()] == [
        "text/plain", "message/delivery-status", "text/rfc822-headers"]
    assert EXT_A in m.get_payload()[1].as_string() and "NICHT angekommen" in m.get_payload()[0].get_payload(decode=True).decode()


@pytest.mark.parametrize("kopf, betreff", [
    (b"Subject: Rechnung 7", "Rechnung 7"), (b"Subject: =?utf-8?B?UHLDvGZ1bmc=?=", "Prüfung"), (b"X: y", "ohne Betreff"),
    ("Subject: Prüfung".encode("latin-1"), "Prüfung"), (b"Subject: lang\r\n  gefaltet", "lang gefaltet"), (b"Subject: =?kaputt?B?@@?=", "")])
def test_bericht_ist_fuer_mitarbeiter_lesbar(kopf, betreff):
    import ablehnung
    import email
    import email.policy
    bericht = ablehnung.ndr_bauen(ABSENDER, {EXT_A: (550, "5.1.1 User unknown"), "b@x.example": (552, "5.2.2 full")}, kopf + b"\r\n\r\nText")
    kopfteil = bericht.split(b"\r\n\r\n", 1)[0]
    assert kopfteil.isascii()
    m = email.message_from_bytes(bericht, policy=email.policy.default)
    text = m.get_payload()[0].get_content()
    assert m["Subject"].startswith("Nicht angekommen: ") and betreff in (m["Subject"] + text)
    oben, unten = text.split("Für die IT:")
    assert "Diese Adresse gibt es dort nicht." in oben and "Das Postfach ist voll." in oben and "5.1.1" not in oben and "5.1.1" in unten
    assert "übrigen" not in text, "über die anderen Empfänger weiß der Bericht nichts"


@pytest.mark.parametrize("antwort", ["5.1.1 a\rb", "5.1.1 a\r\nX-Fremd: 1", "5.1.1 a\n\tb", "5.1.1 a\x00b\x0bc"])
def test_mehrzeilige_antwort_des_servers_bleibt_eine_zeile(antwort):
    import ablehnung
    import email
    m = email.message_from_bytes(ablehnung.ndr_bauen(ABSENDER, {EXT_A: (550, antwort)}, b"Subject: x\r\n\r\n"))
    je_empfaenger = m.get_payload()[1].get_payload()[1]
    assert je_empfaenger["Diagnostic-Code"].startswith("smtp; 550 5.1.1 a") and je_empfaenger["X-Fremd"] is None
    assert je_empfaenger["Status"] == "5.1.1" and m["X-Fremd"] is None


def test_gescheiterter_bericht_zaehlt_eigens(lage):
    import ablehnung
    import bilanz

    def senden(*_a):
        raise RuntimeError("500 Line too long")
    assert ablehnung.behandeln(ABSENDER, {EXT_A: (550, "5.1.1")}, b"Subject: x\r\n\r\n", senden) == "fehler"
    st = bilanz.stand()
    assert st["ndr_gescheitert"] == 1 and st["ndr_unterdrueckt"] == 0 and st["ndr"] == 0


def test_kein_bericht_bei_leerem_absender_und_fremder_domaene(lage):
    lage.regeln = {EXT_A: F5}
    import ablehnung
    assert ablehnung.ndr_zulaessig("", b"Subject: x\r\n\r\n")[0] is False
    assert ablehnung.ndr_zulaessig("<>", b"Subject: x\r\n\r\n")[0] is False
    assert ablehnung.ndr_zulaessig("x@fremd.example", b"Subject: x\r\n\r\n")[0] is False
    assert ablehnung.ndr_zulaessig(ABSENDER, b"Auto-Submitted: auto-generated\r\n\r\n")[0] is False
    assert ablehnung.ndr_zulaessig(ABSENDER, b"Subject: x\r\n\r\n")[0] is True


def test_alle_endgueltig_abgelehnt_antwortet_im_dialog_ohne_bericht(lage):
    lage.regeln = {EXT_A: F5, EXT_B: F5}
    antwort = lage.lauf([EXT_A, EXT_B])
    assert antwort.startswith("550") and not lage.berichte and not lage.angenommen
    assert {e["recipients"][0] for e in lage.audit if e["action"] == "empfaenger_abgewiesen"} == {EXT_A, EXT_B}


def test_audit_je_abgewiesenem_empfaenger_und_zaehler(lage):
    import bilanz
    lage.regeln = {EXT_A: F5}
    lage.lauf([EXO_A, EXT_A])
    assert [e["recipients"] for e in lage.audit if e["action"] == "empfaenger_abgewiesen"] == [[EXT_A]]
    st = bilanz.stand()
    assert st["abgewiesen"] == 1 and st["ndr"] == 1 and st["luecke"] == 0


# ── Laufzeitprüfung: Lücke → ERROR, Zähler, Mail nicht verworfen ─────────────

def test_luecke_wird_erkannt_gezaehlt_und_die_mail_nicht_verworfen(lage, monkeypatch, caplog):
    import bilanz
    echt = bilanz.Bilanz.buche

    def vergisst_einen(self, empfaenger, art, grund=""):
        if empfaenger == EXT_A:
            return                                    # absichtlich fallen gelassen
        return echt(self, empfaenger, art, grund)
    monkeypatch.setattr(bilanz.Bilanz, "buche", vergisst_einen)
    with caplog.at_level("ERROR"):
        antwort = lage.lauf([EXO_A, EXT_A])
    assert antwort.startswith("451"), "nicht 250: das Gerät wiederholt, nichts geht still verloren"
    assert "EMPFÄNGER-BILANZ" in caplog.text
    assert bilanz.stand()["luecke"] == 1
    assert any(e["action"] == "bilanz_verletzt" for e in lage.audit)


def test_ohne_luecke_kein_zaehler(lage):
    import bilanz
    assert lage.lauf([EXO_A, EXT_A]).startswith("250")
    assert bilanz.stand() == dict.fromkeys(bilanz.NAMEN, 0)


def test_gegenprobe_altes_verhalten_verliert_den_empfaenger(lage, monkeypatch):
    """Rückbau: sendmail-Rückgabe wieder verwerfen. Dann muss die unabhängige Prüfung anschlagen."""
    import smtp_senden
    monkeypatch.setattr(smtp_senden, "senden",
                        lambda smtp, von, empf, inhalt: (smtp.sendmail(von, empf, inhalt), {})[1])
    lage.regeln = {EXT_A: F5}
    antwort = lage.lauf([EXO_A, EXT_A])
    assert _probleme(lage, [EXO_A, EXT_A], [antwort]) != [], "ohne Auswertung geht EXT_A still verloren"


# ── Bilanz selbst ────────────────────────────────────────────────────────────

def test_bilanz_erkennt_luecke_doppelt_und_fremd():
    import bilanz
    b = bilanz.Bilanz(["a@x.de", "b@x.de"])
    b.buche("a@x.de", bilanz.ZUGESTELLT)
    assert b.pruefen()["luecke"] == ["b@x.de"]
    b.buche("b@x.de", bilanz.ABGEWIESEN)
    b.buche("B@x.de", bilanz.ZURUECKGEHALTEN)
    assert b.pruefen()["doppelt"] == ["b@x.de"]
    b.buche("c@x.de", bilanz.ZUGESTELLT)
    assert b.pruefen()["fremd"] == ["c@x.de"]
    with pytest.raises(ValueError):
        b.buche("a@x.de", "verschollen")


def test_zaehler_haelt_dreissig_tage_und_kennt_nur_bekannte_namen():
    import bilanz
    for tag in range(40):
        bilanz.zaehlen("luecke", jetzt=1_700_000_000 + tag * 86400)
    assert bilanz._laden().__len__() == bilanz.HALTEN_TAGE
    with pytest.raises(ValueError):
        bilanz.zaehlen("erfunden")


# ── Strukturtests: unbekannter Zweig = rot ───────────────────────────────────

def _returns(funktion: str) -> list[str]:
    baum = ast.parse((WURZEL / "app" / "handler.py").read_text(encoding="utf-8"))
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.AsyncFunctionDef) and knoten.name == funktion:
            aus, stapel = [], list(knoten.body)
            while stapel:                       # nur die Rückgaben der Funktion selbst, nicht der inneren
                n = stapel.pop()
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue
                if isinstance(n, ast.Return):
                    aus.append(ast.unparse(n.value) if n.value else "None")
                stapel.extend(ast.iter_child_nodes(n))
            return aus
    raise AssertionError(funktion)


# Zulässige Rückgaben von handle_DATA: Ablehnung für ALLE im Dialog (vor der Zustellung, nichts angenommen)
# oder der Ausgang `ende(...)`, der die Bilanz prüft. Eine neue Rückgabe ohne Eintrag macht den Test rot.
ERLAUBT_DATA = re.compile(r"^(abweisung_geraet\(peer_ip\)|antwort|ende\(.*)$", re.S)


def test_jede_rueckgabe_von_handle_data_ist_bekannt_und_geht_durch_die_bilanz():
    rueckgaben = _returns("_handle_data")
    unbekannt = [r for r in rueckgaben if not ERLAUBT_DATA.match(r)]
    assert not unbekannt, f"neue Rückgabe in handle_DATA ohne Bilanz: {unbekannt}"
    assert sum(r.startswith("ende(") for r in rueckgaben) >= 5
    # Gegenprobe der Regel selbst
    assert not ERLAUBT_DATA.match('"250 OK"')


def test_kein_nacktes_sendmail_ausser_in_smtp_senden():
    treffer = []
    for datei in sorted((WURZEL / "app").rglob("*.py")):
        if datei.name == "smtp_senden.py":
            continue
        for nr, zeile in enumerate(datei.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\.sendmail\(", zeile) and not zeile.lstrip().startswith(("#", '"', "`")):
                treffer.append(f"{datei.relative_to(WURZEL)}:{nr}: {zeile.strip()}")
    assert not treffer, "sendmail nur über smtp_senden.senden:\n" + "\n".join(treffer)


# ── Schleifen und Wiederholungen ─────────────────────────────────────────────

def test_rueckweg_traegt_den_stempel_und_zweiter_durchlauf_wird_abgewiesen(lage):
    import bilanz
    assert lage.lauf([EXO_A]).startswith("250")
    host, _empf, inhalt = lage.inhalte[-1]
    assert b"X-Relay-Durchlauf:" in inhalt.split(b"\r\n\r\n")[0]
    anzahl = len(lage.inhalte)
    antwort = lage.lauf([EXO_A], inhalt=inhalt)                  # Exchange schickt sie zurück an das Relay
    assert antwort.startswith("554 5.4.6") and len(lage.inhalte) == anzahl, "nichts mehr zugestellt"
    assert bilanz.stand()["schleife"] == 1
    assert any(e["action"] == "schleife_abgewiesen" for e in lage.audit)


def test_gegenprobe_ohne_stempel_wird_die_schleife_nicht_erkannt(lage, monkeypatch):
    import exo_quelle
    monkeypatch.setattr(exo_quelle, "schleifen_kopf", lambda: b"")
    lage.lauf([EXO_A])
    inhalt = lage.inhalte[-1][2]
    assert lage.lauf([EXO_A], inhalt=inhalt).startswith("250"), "ohne Stempel läuft die Schleife durch"


def test_warnung_nach_zwanzig_wiederholungen_einmal(lage, monkeypatch):
    import bilanz
    import direktweg
    lage.regeln = {EXO_A: V4}                     # bleibt dauerhaft vorläufig abgelehnt
    for i in range(19):
        assert lage.lauf([EXO_A]).startswith("451")
    assert bilanz.stand()["wiederholungen"] == 0
    for i in range(5):
        assert lage.lauf([EXO_A]).startswith("451")
    assert bilanz.stand()["wiederholungen"] == 1, "genau einmal, beim zwanzigsten Versuch"


def test_wiederholungszaehler_ist_begrenzt(monkeypatch):
    import direktweg
    monkeypatch.setattr(direktweg, "_versuche", {})
    monkeypatch.setattr(direktweg, "UEBERGEBEN_MAX", 5)
    for i in range(50):
        direktweg.versuch_zaehlen(f"k{i}")
    assert len(direktweg._versuche) <= 5


# ── Zeitüberschreitung nach dem Datenende: Wiederholung geht wieder an Exchange, mit Protokoll und Zähler ──

def test_wiederholung_nach_zeitueberschreitung_nach_data_geht_wieder_an_exchange_mit_log_und_zaehler(lage, monkeypatch, caplog):
    """Kein Mailverlust: Nach einer Zeitüberschreitung nach DATA wird die Wiederholung erneut übergeben. Dabei entstehen
    die Logzeile (mögliche Doppelzustellung) und der Zähler."""
    import logging

    import bilanz
    import smarthost

    def haengt(*a, **k):
        raise smarthost.ZeitueberschreitungNachDaten("read operation timed out")
    monkeypatch.setattr(smarthost, "send", haengt)
    inhalt = b"Subject: Scan\r\nMessage-ID: <77@x>\r\n\r\nAnbei.\r\n"
    assert lage.lauf([EXO_A], inhalt=inhalt).startswith("451"), "erster Versuch: Gerät soll wiederholen"
    gesendet = []
    monkeypatch.setattr(smarthost, "send",
                        lambda *a, **k: gesendet.append(1) or {"ziel": "x", "antwort": "250", "abgelehnt": {}})
    with caplog.at_level(logging.WARNING):
        antwort = lage.lauf([EXO_A], inhalt=inhalt)                   # dieselbe Nachricht, dieselben Empfänger
    assert antwort.startswith("250"), antwort
    assert gesendet, "die Wiederholung muss erneut an Exchange übergeben werden"
    assert any("mögliche Doppelzustellung" in m and EXO_A in m and "Zeitüberschreitung nach DATA am" in m
               for m in caplog.messages), caplog.messages
    assert bilanz.stand()["zeit_nach_data"] == 1
    assert direktweg.vermutlich_uebergeben(direktweg.nachricht_schluessel(ABSENDER, [EXO_A], inhalt)) == {}, \
        "nach der Zustellung ist der Vermerk vergessen"


def test_gegenprobe_normaler_4xx_fehler_wird_wiederholt_und_nicht_vermutet(lage, monkeypatch):
    import bilanz
    import smarthost
    inhalt = b"Subject: Scan\r\nMessage-ID: <78@x>\r\n\r\nAnbei.\r\n"
    monkeypatch.setattr(smarthost, "send", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Verbindung abgelehnt")))
    assert lage.lauf([EXO_A], inhalt=inhalt).startswith("451")
    gesendet = []
    monkeypatch.setattr(smarthost, "send", lambda *a, **k: gesendet.append(1) or {"ziel": "x", "antwort": "250", "abgelehnt": {}})
    assert lage.lauf([EXO_A], inhalt=inhalt).startswith("250")
    assert gesendet
    assert bilanz.stand()["zeit_nach_data"] == 0, "ein gewöhnlicher Fehler zählt nicht als Zeitüberschreitung nach DATA"


def test_vermutlich_uebergeben_ueberlebt_einen_neustart(lage, monkeypatch):
    """Gleicher Speicher wie die übergebenen Empfänger: nach dem Neuladen aus data/ ist die Zeit noch da, die Empfänger
    gelten aber nicht als übergeben."""
    schluessel = direktweg.nachricht_schluessel(ABSENDER, [EXO_A], b"x")
    direktweg.uebergeben_merken(schluessel, [EXO_A], vermutlich="2026-01-02 03:04:05 UTC")
    monkeypatch.setattr(direktweg, "_uebergeben", None)
    monkeypatch.setattr(direktweg, "_vermutlich", {})
    assert direktweg.vermutlich_uebergeben(schluessel) == {EXO_A: "2026-01-02 03:04:05 UTC"}
    assert EXO_A not in direktweg.schon_uebergeben(schluessel), "nur vermerkt, nicht als übergeben gebucht"


def test_uebergabe_an_exchange_wird_vor_der_quittung_ans_geraet_gemerkt(lage, monkeypatch):
    """Wird das Relay nach der Annahme durch Exchange und vor der 250 ans Gerät beendet, wiederholt das Gerät;
    die Nachricht geht dann nicht noch einmal an Exchange."""
    import smarthost
    inhalt = b"Subject: Scan\r\nMessage-ID: <79@x>\r\n\r\nAnbei.\r\n"
    gesendet = []
    monkeypatch.setattr(smarthost, "send",
                        lambda *a, **k: gesendet.append(1) or {"ziel": "x", "antwort": "250", "abgelehnt": {}})

    def beendet(*a, **k):
        raise KeyboardInterrupt
    echt = direktweg.uebergeben_abschliessen
    monkeypatch.setattr(direktweg, "uebergeben_abschliessen", beendet)
    with pytest.raises(KeyboardInterrupt):
        lage.lauf([EXO_A], inhalt=inhalt)
    assert len(gesendet) == 1
    monkeypatch.setattr(direktweg, "uebergeben_abschliessen", echt)
    assert lage.lauf([EXO_A], inhalt=inhalt).startswith("250")
    assert len(gesendet) == 1, "die Wiederholung darf nicht noch einmal an Exchange gehen"


def test_zustellfehler_steht_im_protokoll(lage, monkeypatch, caplog):
    import logging

    import smarthost
    monkeypatch.setattr(smarthost, "send", lambda *a, **k: (_ for _ in ()).throw(OSError("Connection refused")))
    with caplog.at_level(logging.WARNING):
        assert lage.lauf([EXO_A], inhalt=b"Subject: S\r\nMessage-ID: <80@x>\r\n\r\nx\r\n").startswith("451")
    assert any("Zustellung fehlgeschlagen" in m and "Connection refused" in m for m in caplog.messages), caplog.messages


@pytest.mark.parametrize("weg_ist, ok, nicht", [([], True, False), ([EXO_A], True, True), ([EXO_A, EXO_B], False, True)])
def test_protokoll_sagt_nur_fuer_angenommene_zustellung_ok(lage, caplog, weg_ist, ok, nicht):
    caplog.set_level("INFO")
    lage.regeln = {r: F5 for r in weg_ist}
    lage.lauf([EXO_A, EXO_B])
    gut = [m for m in caplog.messages if m.startswith("Zustellung OK") and "from=" + ABSENDER in m]
    schlecht = [m for m in caplog.messages if m.startswith("Nicht zugestellt") and "from=" + ABSENDER in m]
    assert bool(gut) is ok and bool(schlecht) is nicht, caplog.messages
    assert not any(r in m for r in weg_ist for m in gut) and all(r in schlecht[0] and "550" in schlecht[0] for r in weg_ist)


def test_ausgeschaltetes_relay_heisst_im_protokoll_auch_so(lage, einstellungen, caplog):
    einstellungen["SMTP_RELAY_ENABLED"] = False
    assert "ausgeschaltet" in lage.lauf([EXO_A])
    assert any("das Relay ist ausgeschaltet" in m for m in caplog.messages) and "Geräteliste" not in caplog.text


def test_abgelehnte_testmail_erscheint_nirgends_als_echte_mail(lage, monkeypatch):
    import testmail
    monkeypatch.setattr(testmail, "einloesen", lambda raw, ip: {"geraet": "192.0.2.30", "von": ABSENDER, "an": EXO_A})
    monkeypatch.setattr(testmail, "merken", lambda *a, **kw: None)
    lage.regeln = {EXO_A: F5}
    assert lage.lauf([EXO_A], inhalt="Subject: =?utf-8?b?UHLDvGZ1bmc=?=\r\nMessage-ID: <1@x>\r\n\r\nx\r\n".encode()).startswith("550")
    assert lage.audit and all(a["quelle"].startswith("Testmail") for a in lage.audit), lage.audit
    assert {a["subject"] for a in lage.audit} == {"Prüfung"}


@pytest.mark.parametrize("kopf, angekommen", [
    ("", 3), ("Date:\r\n", 3), ("Date: Fri, 25 Dec 2026 01:00:00 +0100\r\n", 1), ("message-id: <a@b>\r\n", 1)])
def test_gleiche_meldung_ohne_kennung_geht_nicht_verloren(lage, kopf, angekommen):
    """Ein Alarmmelder ohne Date und Message-ID schickt jedes Mal denselben Inhalt. „250“ ohne Zustellung wäre Mailverlust."""
    inhalt = ("Subject: ALARM\r\n" + kopf + "\r\nDate: im Text zaehlt nicht\r\n").encode()
    assert [lage.lauf([EXO_A], inhalt=inhalt)[:3] for _ in range(3)] == ["250"] * 3
    assert len(lage.angenommen) == angekommen
    texte = [a.get("error") for a in lage.audit if a["action"] == "relay"]
    assert len([t for t in texte if t and "Wiederholung" in t]) == 3 - angekommen, texte


def test_teilausfall_ohne_kennung_nicht_doppelt_und_danach_wieder_neu(lage):
    inhalt = b"Subject: ALARM\r\n\r\nx\r\n"
    lage.regeln = {EXO_B: V4}
    assert lage.lauf([EXO_A, EXO_B], inhalt=inhalt).startswith("451")
    lage.regeln = {}
    assert lage.lauf([EXO_A, EXO_B], inhalt=inhalt).startswith("250")
    assert sorted(r for r, _ in lage.angenommen) == sorted([EXO_A, EXO_B]), "die Wiederholung geht nur an den, der fehlte"
    assert lage.lauf([EXO_A, EXO_B], inhalt=inhalt).startswith("250") and len(lage.angenommen) == 4, "die nächste Meldung ist neu"


def test_gesperrtes_geraet_nennt_die_sperre(lage, caplog):
    import relay_hosts
    relay_hosts.speichern("192.0.2.30", gesperrt=True)
    assert "gesperrt" in lage.lauf([EXO_A])
    assert "gesperrt" in relay_hosts.abgewiesene()[0]["grund"] and "nicht in der Geräteliste" not in caplog.text


@pytest.mark.parametrize("fehler, drin, nicht", [
    ({EXT_A: (550, "5.1.1 User unknown")}, ["Tippfehler"], ["kleiner"]),
    ({EXT_A: (552, "5.2.2 Mailbox full")}, ["später noch einmal"], ["Tippfehler"]),
    ({EXT_A: (552, "5.3.4 Message too big")}, ["kleiner"], ["Tippfehler"]),
    ({EXT_A: (550, "5.7.1 Denied")}, ["an deine IT weiter"], ["Tippfehler"]),
    ({EXT_A: (552, "5.2.2 voll"), EXT_B: (550, "5.1.1 unknown")}, ["Das Postfach ist voll. Versuch", "Diese Adresse gibt es dort nicht. Prüfe"], [])])
def test_bericht_raet_passend_zum_grund(fehler, drin, nicht):
    import email

    import ablehnung
    m = email.message_from_bytes(ablehnung.ndr_bauen(ABSENDER, fehler, b"Subject: Scan\r\n\r\nx", "relay.example.com"))
    text = m.get_payload()[0].get_payload(decode=True).decode("utf-8")
    rat = text[text.index("Das kannst du tun"):text.index("Für die IT")]
    assert all(d in rat for d in drin) and not any(n in rat for n in nicht), rat
    assert "Alle anderen" not in text and "relay.example.com" in m.as_string()


@pytest.mark.parametrize("roh, lesbar", [
    ("Rechnung Müller".encode("latin-1"), "Rechnung Müller"), ("Rechnung Müller €".encode("utf-8"), "Rechnung Müller €"),
    (b"=?utf-8?b?UHLDvGZ1bmc=?=", "Prüfung"), (b"=?kaputt?x?=\xff", None), (b"", ""), (b"\xfc" * 3000, None)])
def test_roher_betreff_ist_kein_grund_zur_ablehnung(lage, roh, lesbar):
    inhalt = b"Subject: " + roh + b"\r\nMessage-ID: <1@x>\r\n\r\nAnbei.\r\n"
    assert lage.lauf([EXO_A], inhalt=inhalt).startswith("250")
    assert len(lage.angenommen) == 1 and lage.inhalte[0][2].endswith(inhalt), "unverändert weitergereicht"
    betreff = lage.audit[-1]["subject"]
    assert isinstance(betreff, str) and (lesbar is None or betreff == lesbar)
    betreff.encode("utf-8")                                  # keine Ersatzzeichen, an denen SQLite scheitert


def test_interner_fehler_ist_sichtbar_und_das_geraet_wiederholt(lage, monkeypatch):
    import handler
    monkeypatch.setattr(handler, "_received_header", lambda ip, tls: 1 / 0)
    assert lage.lauf([EXO_A]).startswith("451")
    assert not lage.angenommen and lage.audit[-1]["action"] == "relay_fehler" and "ZeroDivisionError" in lage.audit[-1]["error"]
    monkeypatch.undo()
