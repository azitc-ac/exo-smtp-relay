"""Zustellprotokoll des Direktversands (zustellprotokoll.py) und seine Anzeige.

Die Protokollzeilen folgen dem Format des Postfix; Adressen, Server und Kennungen sind Beispiele."""
import datetime as dt
import os
import sys
from pathlib import Path, PurePath

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import direktversand        # noqa: E402
import zustellprotokoll as zp  # noqa: E402
from test_oberflaeche import _anmelden, client  # noqa: E402,F401  (Fixture)

MID = "<111.1.222@relay.example.com>"
LOG = """\
Dec 01 12:00:01 relay postfix/smtpd[1492]: AAA111: client=relay[172.29.0.2]
Dec 01 12:00:01 relay postfix/cleanup[1697]: AAA111: message-id=<111.1.222@relay.example.com>
Dec 01 12:00:02 relay postfix/smtp[1698]: AAA111: to=<ziel@example.net>, relay=mx.example.net[192.0.2.27]:25, delay=1.1, delays=0.03/0.2/0.56/0.34, dsn=2.0.0, status=sent (250 2.0.0 OK 1234567890 abc.123 - gsmtp)
Dec 01 12:10:01 relay postfix/cleanup[1700]: BBB222: message-id=<333.1.444@relay.example.com>
Dec 01 12:10:31 relay postfix/smtp[1701]: BBB222: to=<spaet@example.net>, relay=none, delay=30, delays=0.1/0/30/0, dsn=4.4.1, status=deferred (connect to mx.example.net[192.0.2.27]:25: Connection timed out)
Dec 01 12:20:01 relay postfix/cleanup[1702]: CCC333: message-id=<555.1.666@relay.example.com>
Dec 01 12:20:02 relay postfix/smtp[1703]: CCC333: to=<weg@example.net>, relay=mx.example.net[192.0.2.27]:25, delay=1, delays=0.1/0/0.4/0.5, dsn=5.1.1, status=bounced (host mx.example.net[192.0.2.27] said: 550-5.1.1 The email account that you tried to reach does not exist. (in reply to RCPT TO command))
Dec 01 12:30:01 relay postfix/smtp[1704]: DDD444: to=<x@example.net>, relay=mx.example.net[192.0.2.27]:25, delay=1, delays=0.1/0/0.4/0.5, dsn=5.7.1, status=bounced (host mx.example.net said: 550 5.7.1 Unusual rejection reason 42 (in reply to end of DATA command))
"""


@pytest.fixture
def protokoll(tmp_path, monkeypatch):
    monkeypatch.setattr(direktversand, "mta_verzeichnis", lambda: tmp_path)
    (tmp_path / zp.DATEI).write_text(LOG, encoding="utf-8")
    return tmp_path


def test_zeilen_werden_gelesen(protokoll):
    v = {x["id"]: x for x in zp.lesen()}
    assert v["AAA111"]["status"] == "zugestellt" and v["AAA111"]["an"] == "ziel@example.net"
    assert v["AAA111"]["relay"].startswith("mx.example.net") and v["AAA111"]["antwort"].startswith("250 2.0.0 OK")
    assert v["AAA111"]["message_id"] == "111.1.222@relay.example.com"
    assert v["BBB222"]["status"] == "zurueckgestellt" and v["BBB222"]["dsn"] == "4.4.1"
    assert v["CCC333"]["status"] == "abgewiesen"
    assert [x["id"] for x in zp.letzte(2)] == ["DDD444", "CCC333"], "neueste zuerst, höchstens n"


def test_erklaerungen_nur_aus_der_tabelle_unbekanntes_woertlich(protokoll):
    v = {x["id"]: x for x in zp.lesen()}
    assert "nicht erreichbar" in v["BBB222"]["deutung"]
    assert "Empfängeradresse" in v["CCC333"]["deutung"]
    assert v["DDD444"]["deutung"] == "" and "Unusual rejection reason 42" in v["DDD444"]["antwort"]
    assert v["AAA111"]["deutung"] == "", "Zugestelltes braucht keine Erklärung"
    for text, wort in [("550 5.7.1 SPF check failed", "SPF"), ("450 4.7.25 Client host rejected: no PTR record", "PTR"),
                       ("554 5.7.1 Service unavailable; Client host blocked using zen.spamhaus.org", "Sperrliste"),
                       ("451 4.7.1 Greylisted, try again later", "späteren Versuch")]:
        assert wort in zp.deutung(text), text
    assert zp.deutung("550 mailbox not listed in our records") == "", "kein Treffer durch bloßes „listed“"


def test_gegenprobe_ohne_tabelle_keine_erklaerung(protokoll, monkeypatch):
    monkeypatch.setattr(zp, "DEUTUNG", [])
    assert all(x["deutung"] == "" for x in zp.lesen())


def test_zustand_einer_mail(protokoll):
    assert zp.fuer_message_id("<111.1.222@relay.example.com>")["zustand"] == "zugestellt"
    assert zp.fuer_message_id("<333.1.444@relay.example.com>")["zustand"] == "zurueckgestellt"
    assert zp.fuer_message_id("<555.1.666@relay.example.com>")["zustand"] == "abgewiesen"


def test_fehlende_mail_ist_wartet_oder_nicht_im_ausschnitt(protokoll):
    datei = protokoll / zp.DATEI
    uebergabe = "2026-12-01T13:00:00Z"
    ts = dt.datetime(2026, 12, 1, 13, 0, 10, tzinfo=dt.timezone.utc).timestamp()
    os.utime(datei, (ts, ts))                                   # Datei VOR der nächsten Aktualisierung
    assert zp.fuer_message_id("<neu@relay.example.com>", uebergabe)["zustand"] == "wartet"
    ts = dt.datetime(2026, 12, 1, 13, 1, 0, tzinfo=dt.timezone.utc).timestamp()
    os.utime(datei, (ts, ts))                                   # Datei NACH der Übergabe, Mail fehlt
    assert zp.fuer_message_id("<neu@relay.example.com>", uebergabe)["zustand"] == "nicht_im_ausschnitt"
    datei.unlink()
    assert zp.fuer_message_id("<neu@relay.example.com>", uebergabe)["zustand"] == "kein_protokoll"


def test_endpunkte_nur_fuer_angemeldete_admins(client, protokoll):  # noqa: F811
    for pfad in ("/api/direkt/zustellungen", "/api/testmail/zustellung"):
        r = client.get(pfad, follow_redirects=False)
        assert r.status_code in (401, 302, 303, 307) and "example.net" not in r.text, pfad
    _anmelden(client)
    r = client.get("/api/direkt/zustellungen")
    assert r.status_code == 200 and "ziel@example.net" in r.text and r.json()["stand"]


def test_testmail_verfolgt_die_zustellung(client, protokoll):  # noqa: F811
    import settings_store
    _anmelden(client)
    settings_store.update({"TESTMAIL_LAUF": {"zeit": "2026-12-01T12:00:00Z", "ok": True, "von": "a@example.com",
                                             "an": "ziel@example.net", "geraet": "192.0.2.10", "mid": MID,
                                             "antwort": "250 2.0.0 Ok: queued as AAA111",
                                             "ziel": "Direktversand (mta:25)"}})
    r = client.get("/api/testmail/zustellung").json()
    assert r["zustand"] == "zugestellt" and r["versuch"]["relay"].startswith("mx.example.net") and r["stand"]
    seite = client.get("/einstellungen").text
    assert 'id="direkt-testmail-zustellung"' in seite and "testmailZustellungVerfolgen('direkt-testmail')" in seite
    assert "Letzte Zustellungen" in seite and "Ausschnitt aus dem Protokollende" in seite


def test_postfix_ausschnitt_kommt_in_kein_backup():
    import backup_manager
    assert backup_manager._ausgeschlossen(PurePath("mta/postfix.tail"))
    assert not backup_manager._ausgeschlossen(PurePath("mta/postconf.cf")), "Gegenprobe: Rest bleibt im Backup"


def _js_fehler(html: str, client) -> list[str]:
    """Seite im Browser laden (statische Dateien und Schnittstellen aus der Test-App), JS-Fehler sammeln."""
    sync_api = pytest.importorskip("playwright.sync_api")
    fehler: list[str] = []

    def weiter(route):
        url = route.request.url.replace("https://testserver", "")
        if url == "/einstellungen":
            route.fulfill(status=200, body=html, headers={"content-type": "text/html; charset=utf-8"})
            return
        r = client.get(url)
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                                   # Chromium nicht installiert
            pytest.skip(f"Chromium fehlt: {exc}")
        seite = b.new_page()
        seite.on("pageerror", lambda e: fehler.append(str(e)))
        seite.route("https://testserver/**", weiter)
        seite.goto("https://testserver/einstellungen")
        seite.wait_for_timeout(1500)
        b.close()
    return fehler


def test_einstellungsseite_laeuft_ohne_skriptfehler_und_zeigt_die_zustellungen(client, protokoll):  # noqa: F811
    import settings_store
    _anmelden(client)
    settings_store.update({"TESTMAIL_LAUF": {"zeit": "2026-12-01T12:00:00Z", "ok": True, "von": "a@example.com",
                                             "an": "ziel@example.net", "geraet": "192.0.2.10", "mid": MID,
                                             "antwort": "250 2.0.0 Ok: queued as AAA111",
                                             "ziel": "Direktversand (mta:25)"}})
    import relay_hosts
    relay_hosts.speichern("192.0.2.10", kommentar="Scanner", extern=True)
    html = client.get("/einstellungen").text
    assert _js_fehler(html, client) == []
    # Gegenprobe: ein Skriptfehler in der Seite wird von diesem Weg tatsächlich gefunden
    kaputt = html.replace("</body>", "<script>return 1;</script></body>", 1)
    assert kaputt != html and _js_fehler(kaputt, client), "Fehler unbemerkt — Prüfung wertlos"
