"""Azure DNS selbst einrichten — Routen zum Knopf unter Let's Encrypt (azure_dns_app.py).

Ablauf in der Oberfläche (_letsencrypt.html):

  GET  /api/tls/azure/anmelden   → Anmeldeadresse (Fenster im Klick, Rückadresse http://localhost)
  POST /api/tls/azure/einloesen  → {url} aus der Adressleiste: Code einlösen, Zonen auflisten, Vorschlag
  POST /api/tls/azure/einrichten → {vorgang, zone_id}: App, Dienstprinzipal, Rolle, Felder, Test

Antworten tragen nie Token oder Schlüssel. Fehler kommen als verständlicher Satz (``meldung``)
und die Antwort des Dienstes als ``output`` — die Oberfläche zeigt sie nur aufklappbar.
"""
from __future__ import annotations

import asyncio
import urllib.parse

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

import azure_dns_app
import setup_wizard

from webui.deps import log, _require_admin

router = APIRouter()


def _fehler(exc: Exception, status: int = 502) -> JSONResponse:
    from dns_provider.azure_einrichtung import EinrichtungFehler, RechteFehlen
    if isinstance(exc, azure_dns_app.AnmeldungAbgelaufen):
        return JSONResponse({"ok": False, "meldung": str(exc), "abgelaufen": True}, status_code=400)
    if isinstance(exc, EinrichtungFehler):
        return JSONResponse({"ok": False, "meldung": str(exc), "output": exc.details or "",
                             "rechte": isinstance(exc, RechteFehlen)}, status_code=status)
    return JSONResponse({"ok": False, "meldung": f"Unerwarteter Fehler: {type(exc).__name__}",
                         "output": str(exc)[:600]}, status_code=500)


@router.get("/api/tls/azure/anmelden")
async def api_azure_anmelden(user: str = Depends(_require_admin)):
    redirect_uri = setup_wizard.fallback_redirect_uri()
    return JSONResponse({"ok": True, "auth_url": azure_dns_app.anmeldung_starten(redirect_uri),
                         "redirect_uri": redirect_uri, "paste": True})


@router.post("/api/tls/azure/einloesen")
async def api_azure_einloesen(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    params = urllib.parse.parse_qs(urllib.parse.urlparse(str(daten.get("url") or "").strip()).query)
    if params.get("error"):
        return JSONResponse({"ok": False, "meldung": f"Microsoft meldet: {params['error'][0]}",
                             "output": params.get("error_description", [""])[0]}, status_code=400)
    code, state = params.get("code", [""])[0], params.get("state", [""])[0]
    if not code or not state:
        return JSONResponse({"ok": False, "meldung": "Die Adresse enthält keinen Code. Bitte die komplette Adresse "
                             "aus der Adressleiste des Anmeldefensters kopieren (http://localhost/?code=…&state=…)."},
                            status_code=400)
    try:
        anm = await asyncio.to_thread(azure_dns_app.anmeldung_einloesen, code, state)
        z = await asyncio.to_thread(azure_dns_app.zonen, anm["vorgang"])
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Azure-DNS-Einrichtung (Anmeldung) durch %s: %s", user, exc)
        return _fehler(exc)
    if not z["zonen"]:
        return JSONResponse({"ok": False, "meldung": f"Im Tenant {z['tenant']} ist keine DNS-Zone sichtbar, auf die "
                             "du Zugriff hast. Liegt die Zone in einem anderen Tenant, dort anmelden "
                             "(im Anmeldefenster das passende Konto wählen)."}, status_code=404)
    return JSONResponse({"ok": True, "vorgang": anm["vorgang"], **z})


@router.post("/api/tls/azure/einrichten")
async def api_azure_einrichten(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    try:
        erg = await asyncio.to_thread(azure_dns_app.einrichten, str(daten.get("vorgang") or ""),
                                      str(daten.get("zone_id") or ""))
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Azure-DNS-Einrichtung durch %s: %s", user, exc)
        return _fehler(exc)
    log.info("Azure DNS durch %s eingerichtet: App %s, Zone %s, Test %s", user, erg["app_id"], erg["zone"],
             "ok" if erg["ok"] else "noch fehlgeschlagen")
    antwort = {**erg, "werte": azure_dns_app.felder_anzeige(), "status": azure_dns_app.zustand()}
    if not erg["ok"]:
        antwort["meldung"] = ("Eingerichtet und gespeichert, aber der Test schlägt noch fehl. Azure braucht "
                              "manchmal einige Minuten — dann „DNS-Provider testen“.")
        antwort["output"] = erg["test_text"]
    return JSONResponse(antwort)
