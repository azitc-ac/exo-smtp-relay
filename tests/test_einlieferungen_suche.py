"""Suche in „Letzte Einlieferungen“."""
import time

import pytest

import mail_audit
from test_oberflaeche import _anmelden, client  # noqa: F401


@pytest.fixture
def protokoll(monkeypatch, tmp_path):
    monkeypatch.setattr(mail_audit, "DB_PATH", tmp_path / "mail_audit.db")
    monkeypatch.setattr(mail_audit, "_initialised", False)
    mail_audit.init_db()

    def dazu(betreff, action="relay", quelle="10.1.5.30", an=("lager@example.com",), error=None):
        mail_audit.log_event(sender="scanner@example.com", recipients=list(an), subject=betreff, message_id="<x>", action=action,
                             quelle=quelle, error=error)
    return dazu


def betreffe(**kw):
    return [z["subject"] for z in mail_audit.suchen(**kw)["zeilen"]]


def test_findet_in_jedem_feld_und_braucht_alle_woerter(protokoll):
    protokoll("Rechnung 4711")
    protokoll("Scan", an=["Büro@example.com"], quelle="10.1.5.31")
    protokoll("Alarm", action="relay_fehler", error="Mailbox voll")
    namen = {"10.1.5.31": "Kopierer Empfang"}
    assert betreffe(text="rechnung 4711") == ["Rechnung 4711"]
    assert betreffe(text="4711 alarm") == []
    assert betreffe(text="BÜRO") == ["Scan"]                  # LIKE allein kann Umlaute nicht
    assert betreffe(text="empfang", geraete=namen) == ["Scan"]
    assert betreffe(text="10.1.5.31") == ["Scan"] and betreffe(text="voll") == ["Alarm"]
    assert betreffe() == ["Alarm", "Scan", "Rechnung 4711"]


@pytest.mark.parametrize("text", ["%", "_", "' OR 1=1 --", "\\"])
def test_sonderzeichen_sind_text(protokoll, text):
    protokoll("Scan")
    assert betreffe(text=text) == []


def test_nur_fehler(protokoll):
    protokoll("gut")
    for a in ("relay_fehler", "relay_abgelehnt", "empfaenger_abgewiesen", "relay_zurueckgehalten"):
        protokoll(a, action=a)
    assert "gut" not in betreffe(nur_fehler=True) and len(betreffe(nur_fehler=True)) == 4


def test_blaettern_ohne_luecke_und_ohne_doppelte(protokoll):
    for n in range(60):
        protokoll(f"Mail {n}")
    alle, vor = [], 0
    while True:
        d = mail_audit.suchen(vor=vor)
        alle += [z["subject"] for z in d["zeilen"]]
        if not d["weitere"]:
            break
        vor = d["zeilen"][-1]["id"]
        protokoll("kommt dazwischen")                         # verschiebt die Seiten nicht
    assert alle == [f"Mail {n}" for n in range(59, -1, -1)]


def test_zeitraum_gilt(protokoll):
    protokoll("alt")
    with mail_audit._conn() as c:
        c.execute("UPDATE mail_log SET ts='2020-01-01T00:00:00Z'")
    protokoll("neu")
    assert betreffe(tage=90) == ["neu"]


def test_gross_genug_fuer_ein_grosses_haus(protokoll):
    """200.000 Mails (rund 2.200 je Tag über 90 Tage): Suche ohne Treffer liest alles und bleibt bedienbar."""
    with mail_audit._conn() as c:
        jetzt = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        c.executemany("INSERT INTO mail_log (ts, sender, recipients, subject, action, quelle) VALUES (?,?,?,?,?,?)",
                      ((jetzt, "scanner@example.com", '["lager@example.com"]', f"Scan {n}", "relay", "10.1.5.30") for n in range(200_000)))
    t = time.monotonic()
    assert betreffe(text="gibtesnicht", tage=90) == []
    assert time.monotonic() - t < 5


def test_route(client, protokoll):  # noqa: F811
    _anmelden(client)
    protokoll("Rechnung 4711")
    protokoll("anderes", action="relay_fehler")
    d = client.get("/api/einlieferungen?q=4711").json()
    assert d["ok"] and [z["subject"] for z in d["zeilen"]] == ["Rechnung 4711"] and d["weitere"] is False
    assert [z["subject"] for z in client.get("/api/einlieferungen?fehler=1").json()["zeilen"]] == ["anderes"]
