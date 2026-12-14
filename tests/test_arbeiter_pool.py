"""Arbeiter-Pool: Nur so viele Nachrichten gleichzeitig in der Übergabe, wie eingestellt; wer darüber liegt, bekommt
sofort 451 4.3.2 statt zu warten, und eine Wiederholung derselben Nachricht, während die erste noch läuft, geht
nicht noch einmal an Exchange Online."""
import asyncio
import contextvars
import threading
import time

import pytest

import direktweg
from test_empfaenger_bilanz import ABSENDER, EXO_A, lage  # noqa: F401  (Fixture)
from test_oberflaeche import _anmelden, client  # noqa: F401  (Fixture)


@pytest.fixture(autouse=True)
def _pool_neu():
    try:
        import arbeiter_pool
    except ImportError:
        yield
        return
    arbeiter_pool.zuruecksetzen_fuer_tests()
    yield
    arbeiter_pool.zuruecksetzen_fuer_tests()


class _Messer:
    """Ersetzt smarthost.send: blockiert `dauer` Sekunden und hält fest, wie viele gleichzeitig dort sind."""

    def __init__(self, dauer=0.5):
        self.dauer, self.jetzt, self.spitze, self.gesamt = dauer, 0, 0, 0
        self.sperre = threading.Lock()

    def __call__(self, *a, **k):
        with self.sperre:
            self.jetzt += 1
            self.gesamt += 1
            self.spitze = max(self.spitze, self.jetzt)
        time.sleep(self.dauer)
        with self.sperre:
            self.jetzt -= 1
        return {"ziel": "x", "antwort": "250", "abgelehnt": {}}


class _Sitzung:
    peer, ssl = ("192.0.2.30", 5000), None


class _Umschlag:
    def __init__(self, nr):
        self.mail_from, self.rcpt_tos = ABSENDER, [EXO_A]
        self.content = f"Subject: Last {nr}\r\nMessage-ID: <last{nr}@x>\r\n\r\nAnbei {nr}.\r\n".encode()


async def _viele(anzahl):
    import handler

    async def eine(nr):
        t0 = time.monotonic()
        antwort = await handler.RelayHandler().handle_DATA(None, _Sitzung(), _Umschlag(nr))
        return antwort, time.monotonic() - t0
    return await asyncio.gather(*(eine(n) for n in range(anzahl)))


def test_lasttest_40_gleichzeitige_mails_32_in_der_uebergabe_8_sofort_451(lage, monkeypatch):  # noqa: F811
    import smarthost
    messer = _Messer(0.5)
    monkeypatch.setattr(smarthost, "send", messer)
    ergebnis = asyncio.run(_viele(40))
    angenommen = [a for a, _ in ergebnis if a.startswith("250")]
    abgewiesen = [(a, d) for a, d in ergebnis if a.startswith("451 4.3.2")]
    assert messer.spitze == 32, f"gleichzeitig in der Übergabe: {messer.spitze}"
    assert len(angenommen) == 32 and len(abgewiesen) == 8, (len(angenommen), len(abgewiesen))
    assert all(d < 0.3 for _, d in abgewiesen), "die Abweisung muss sofort kommen, nicht nach der Übergabe"
    import bilanz
    assert bilanz.stand()["ueberlast"] == 8


def test_einstellung_aendert_die_hoechstzahl(lage, monkeypatch, einstellungen):  # noqa: F811
    import arbeiter_pool
    import smarthost
    einstellungen.update({"SMTP_ARBEITER": 4})
    arbeiter_pool.zuruecksetzen_fuer_tests()
    messer = _Messer(0.3)
    monkeypatch.setattr(smarthost, "send", messer)
    ergebnis = asyncio.run(_viele(6))
    assert messer.spitze == 4
    assert sum(a.startswith("451 4.3.2") for a, _ in ergebnis) == 2


def test_geraet_wiederholt_waehrend_die_erste_laeuft_451_danach_250_genau_eine_uebergabe(lage, monkeypatch):  # noqa: F811
    import handler
    import smarthost
    messer = _Messer(0.6)
    monkeypatch.setattr(smarthost, "send", messer)
    umschlag = _Umschlag(1)

    async def ablauf():
        h = handler.RelayHandler()
        erste = asyncio.ensure_future(h.handle_DATA(None, _Sitzung(), umschlag))
        await asyncio.sleep(0.2)                                  # die erste steckt in der Übergabe
        zweite = await h.handle_DATA(None, _Sitzung(), umschlag)  # das Gerät wiederholt nach seinem Timeout
        e = await erste
        dritte = await h.handle_DATA(None, _Sitzung(), umschlag)  # nach dem Ende der ersten
        return zweite, e, dritte
    zweite, erste, dritte = asyncio.run(ablauf())
    assert zweite.startswith("451 4.3.2"), zweite
    assert erste.startswith("250"), erste
    assert dritte.startswith("250"), dritte
    assert messer.gesamt == 1, f"Übergaben an Exchange: {messer.gesamt}"


def test_ein_anderer_umschlag_mit_gleichem_inhalt_wird_nicht_blockiert(lage, monkeypatch):  # noqa: F811
    """Gegenprobe zur Sperre: Sie gilt je Nachrichtenschlüssel, nicht für alles."""
    import smarthost
    messer = _Messer(0.3)
    monkeypatch.setattr(smarthost, "send", messer)
    ergebnis = asyncio.run(_viele(3))
    assert all(a.startswith("250") for a, _ in ergebnis)


def test_kontext_der_mail_gilt_im_pool(lage, monkeypatch):  # noqa: F811
    """run_in_executor kopiert den Kontext nicht; ohne Kopie ginge die Trace-ID im Pool verloren."""
    import mail_trace
    import smarthost
    gesehen = []

    def senden(*a, **k):
        gesehen.append(mail_trace._current.get())
        return {"ziel": "x", "antwort": "250", "abgelehnt": {}}
    monkeypatch.setattr(smarthost, "send", senden)
    asyncio.run(_viele(1))
    assert gesehen and gesehen[0], f"Trace-ID im Pool: {gesehen}"


def test_schluessel_wird_nach_jedem_ausgang_freigegeben(lage, monkeypatch):  # noqa: F811
    """Auch nach einem Fehler: sonst blockierte die Sperre jede Wiederholung für immer."""
    import smarthost
    monkeypatch.setattr(smarthost, "send", lambda *a, **k: (_ for _ in ()).throw(OSError("Verbindung abgelehnt")))
    erste = asyncio.run(_viele(1))[0][0]
    assert erste.startswith("451 4.4.1"), erste
    monkeypatch.setattr(smarthost, "send", lambda *a, **k: {"ziel": "x", "antwort": "250", "abgelehnt": {}})
    zweite = asyncio.run(_viele(1))[0][0]
    assert zweite.startswith("250"), zweite
    import arbeiter_pool
    assert arbeiter_pool.zaehler()["belegt"] == 0


def test_einstellung_wird_geprueft_und_gespeichert(client):
    import settings_store
    _anmelden(client)
    for schlecht in (0, 257, "viele", None):
        r = client.post("/api/einstellungen", json={"SMTP_ARBEITER": schlecht})
        assert r.status_code == 400, (schlecht, r.text)
    r = client.post("/api/einstellungen", json={"SMTP_ARBEITER": "8"})
    assert r.status_code == 200, r.text
    assert settings_store.get("SMTP_ARBEITER") == 8


def test_einstellung_steht_in_der_oberflaeche_und_der_dashboardhinweis_im_dashboard(client):
    _anmelden(client)
    seite = client.get("/einstellungen").text
    assert 'id="SMTP_ARBEITER"' in seite and "Gleichzeitige Übergaben" in seite
    from pathlib import Path
    vorlage = (Path(__file__).resolve().parent.parent / "app" / "webui" / "templates" / "dashboard.html").read_text(encoding="utf-8")
    assert "b.ueberlast" in vorlage
