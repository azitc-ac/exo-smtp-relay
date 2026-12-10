"""Ohne Anmeldung antworten schreibende Anfragen mit einem Statuscode, nie mit einer Weiterleitung.

⚠️ Eine Weiterleitung zur Anmeldeseite endet bei einem Client, der ihr folgt, mit 200 und dem HTML der
Anmeldeseite: Ein Skript meldet Erfolg, obwohl nichts geschehen ist. Deshalb gilt (deps.ist_api_anfrage):
* /api/ und /log/, jede schreibende Methode und `Accept: application/json` → 401 (bzw. 403 bei
  Vorgabe-Kennwort), nie 3xx;
* Seitenaufrufe per GET → Weiterleitung zur Anmeldeseite.

Der Test ruft ALLE schreibenden Routen ohne Anmeldung auf (aus den Routen abgezählt: eine neue Route
wird automatisch mitgeprüft). Ausnahmen stehen mit Grund in OEFFENTLICH.
Gegenprobe: mit der alten Entscheidung (nur /api/ und /log/) schlägt er an."""
import re

import pytest
from fastapi.testclient import TestClient

from test_layout_breite import anlage  # noqa: F401 — frische Daten

SCHREIBEND = {"POST", "PUT", "PATCH", "DELETE"}
# Pfad → Grund. Nur Wege, die ohne Anmeldung gelten MÜSSEN (die Anmeldung selbst).
OEFFENTLICH = {
    "/auth/local": "das Anmeldeformular selbst",
    "/auth/logout": "Abmelden braucht keine Anmeldung",
}


def _schreibrouten() -> list[tuple[str, str]]:
    from webui.app import ROUTENMODULE
    return sorted({(m, r.path) for mod in ROUTENMODULE for r in mod.router.routes
                   for m in (getattr(r, "methods", None) or ()) if m in SCHREIBEND and r.path not in OEFFENTLICH})


def _füllen(pfad: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", pfad)


@pytest.fixture
def ohne_anmeldung(anlage):  # noqa: F811
    from webui.app import app
    app.dependency_overrides.clear()
    yield TestClient(app, base_url="https://testserver", follow_redirects=False)


def _alle_ohne_statuscode(c) -> list[str]:
    schlecht = []
    for methode, pfad in _schreibrouten():
        r = c.request(methode, _füllen(pfad))
        if r.status_code not in (401, 403, 429):
            schlecht.append(f"{methode} {pfad} → {r.status_code}")
    return schlecht


def test_alle_schreibrouten_ohne_anmeldung_geben_einen_statuscode(ohne_anmeldung):
    assert len(_schreibrouten()) > 20, "zu wenige Schreibrouten gefunden — Zählung kaputt?"
    assert _alle_ohne_statuscode(ohne_anmeldung) == []


def test_seiten_per_get_leiten_zur_anmeldung_um(ohne_anmeldung):
    r = ohne_anmeldung.get("/einstellungen")
    assert r.status_code == 302 and r.headers["location"].startswith("/auth/login")


def test_get_mit_accept_json_bekommt_401(ohne_anmeldung):
    r = ohne_anmeldung.get("/einstellungen", headers={"accept": "application/json"})
    assert r.status_code == 401


@pytest.fixture
def schreibroute_ausserhalb_api(ohne_anmeldung):
    """Eine künstliche Schreibroute außerhalb von /api/ — heute gibt es keine; so bleibt die Regel
    für eine künftige geprüft."""
    from fastapi import Depends
    from webui.app import app
    from webui.deps import _check_auth

    async def schreiben(user: str = Depends(_check_auth)):
        return {"ok": True}
    app.add_api_route("/zz-schreiben", schreiben, methods=["POST"])
    yield ohne_anmeldung
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/zz-schreiben"]


def test_schreibroute_ausserhalb_api_gibt_401(schreibroute_ausserhalb_api):
    assert schreibroute_ausserhalb_api.post("/zz-schreiben").status_code == 401


def test_gegenprobe_alte_entscheidung_faellt_auf(schreibroute_ausserhalb_api, monkeypatch):
    """Mit der alten Regel (nur /api/ und /log/) leitet dieselbe Anfrage zur Anmeldeseite um —
    ein folgender Client sähe 200 mit Anmeldeseite."""
    import webui.deps as deps
    monkeypatch.setattr(deps, "ist_api_anfrage",
                        lambda req: req.url.path.startswith("/api/") or req.url.path.startswith("/log/"))
    assert schreibroute_ausserhalb_api.post("/zz-schreiben").status_code == 302
    assert schreibroute_ausserhalb_api.get("/einstellungen", headers={"accept": "application/json"}).status_code == 302
