"""Bricht der Browser eine lange Anfrage ab (Handy gesperrt, Tab gewechselt), läuft die Arbeit
dahinter trotzdem zu Ende — sonst bliebe eine Zertifikatsausstellung halb liegen.

Gemessen an der echten App über ASGI: Der Client schickt nach dem Rumpf `http.disconnect`.
Weder die Middlewares (@app.middleware) noch FastAPI fragen während der Anfrage danach, und
uvicorn bricht den Task bei Verbindungsverlust nicht ab (es merkt nur `disconnected`). Kommt
eine Middleware hinzu, die bei Abbruch den Task beendet, wird dieser Test rot — die Gegenprobe
unten zeigt, dass er das erkennt.
"""
from __future__ import annotations

import asyncio
import json

import pytest

ANFRAGEN = [
    ("/api/tls/dns01/auto", {"domain": "relay.example.com", "email": "a@example.com"}),
    ("/api/letsencrypt", {"domain": "relay.example.com", "email": "a@example.com"}),
]


@pytest.fixture
def ausstellung(einstellungen, monkeypatch, tmp_path):
    import config
    import le_certbot
    import tls_acme_dns
    import tls_cert
    from webui.app import app
    from webui.deps import _check_auth
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    einstellungen.update({"DNS01_PROVIDER": "azure"})
    stand = {"fertig": 0, "vermerkt": []}

    async def dns01(namen, email, staging):
        await asyncio.sleep(0.5)            # Bestellung, TXT-Eintrag, Validierung
        stand["fertig"] += 1
        return {"not_after": "2027-03-01T00:00:00Z", "hostnames": namen}

    def http01(domain, email):
        import time
        time.sleep(0.5)
        stand["fertig"] += 1
        return True, "01.03.2027"
    monkeypatch.setattr(tls_acme_dns, "automatisch", dns01)
    monkeypatch.setattr(le_certbot, "ausstellen", http01)
    monkeypatch.setattr(le_certbot, "lauf_vermerken", lambda ok, text, *a: stand["vermerkt"].append(ok))
    monkeypatch.setattr(tls_cert, "info", lambda: {})
    app.dependency_overrides[_check_auth] = lambda: "admin"
    try:
        yield app, stand
    finally:
        app.dependency_overrides.pop(_check_auth, None)


def _abbrechen_nach_rumpf(app, pfad: str, daten: dict) -> list[str]:
    body = json.dumps(daten).encode()
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "https", "path": pfad, "raw_path": pfad.encode(), "query_string": b"",
             "root_path": "", "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
             "client": ("127.0.0.1", 1), "server": ("testserver", 443)}
    rumpf_weg = [False]

    async def receive():
        if not rumpf_weg[0]:
            rumpf_weg[0] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(0.05)
        return {"type": "http.disconnect"}
    gesendet: list[str] = []

    async def send(m):
        gesendet.append(m["type"])

    async def lauf():
        await asyncio.wait_for(app(scope, receive, send), 10)
        await asyncio.sleep(0.1)
    asyncio.run(lauf())
    return gesendet


@pytest.mark.parametrize("pfad, daten", ANFRAGEN)
def test_ausstellung_laeuft_nach_abbruch_zu_ende(ausstellung, pfad, daten):
    app, stand = ausstellung
    _abbrechen_nach_rumpf(app, pfad, daten)
    assert stand["fertig"] == 1, "die Ausstellung wurde mittendrin abgebrochen"
    assert stand["vermerkt"] == [True], "der Lauf steht nicht im Verlauf — die Seite zeigt ihn nach dem Neuladen nicht"


def test_gegenprobe_abbrechende_middleware_wird_erkannt(ausstellung, monkeypatch):
    """Eine Middleware, die bei `http.disconnect` den Task beendet — der Test muss das sehen."""
    app, stand = ausstellung

    async def abbrechend(scope, receive, send):
        erst = await receive()
        gelesen = [False]

        async def nur_rumpf():
            if not gelesen[0]:
                gelesen[0] = True
                return erst
            await asyncio.Event().wait()
        t = asyncio.ensure_future(app(scope, nur_rumpf, send))
        w = asyncio.ensure_future(receive())
        await asyncio.wait([t, w], return_when=asyncio.FIRST_COMPLETED)
        if not t.done():
            t.cancel()
    _abbrechen_nach_rumpf(abbrechend, *ANFRAGEN[0])
    assert stand["fertig"] == 0 and stand["vermerkt"] == []
