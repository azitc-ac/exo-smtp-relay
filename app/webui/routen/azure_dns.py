"""Azure DNS selbst einrichten — Routen zum Knopf unter Let's Encrypt (azure_dns_app.py).

Ablauf in der Oberfläche (_letsencrypt.html):

  GET  /api/tls/azure/anmelden   → Anmeldeadresse (Fenster im Klick, Rückadresse http://localhost)
  POST /api/tls/azure/einloesen  → {url} aus der Adressleiste: Code einlösen, Zonen auflisten, Vorschlag
  POST /api/tls/azure/einrichten       → {vorgang, zone_id}: startet App, Dienstprinzipal, Rolle,
                                         Felder, Test im Hintergrund; antwortet sofort
  GET  /api/tls/azure/einrichten/stand → ?vorgang=…: Stand und Ergebnis (die Seite fragt alle 3 s)

Antworten tragen nie Token oder Schlüssel. Fehler kommen als verständlicher Satz (``meldung``)
und die Antwort des Dienstes als ``output`` — die Oberfläche zeigt sie nur aufklappbar.
"""
from __future__ import annotations

import asyncio
import urllib.parse

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

import azure_dns_app

from webui.deps import log, _require_admin

router = APIRouter()


def _fehler(exc: Exception, status: int = 502) -> JSONResponse:
    if isinstance(exc, azure_dns_app.AnmeldungAbgelaufen):
        status = 400
    elif not hasattr(exc, "details"):
        status = 500
    return JSONResponse({"ok": False, **azure_dns_app.fehler_stand(exc)}, status_code=status)


@router.get("/api/tls/azure/anmelden")
async def api_azure_anmelden(user: str = Depends(_require_admin)):
    return JSONResponse({"ok": True, "auth_url": azure_dns_app.anmeldung_starten(),
                         "redirect_uri": azure_dns_app.REDIRECT_URI, "paste": True})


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
        st = azure_dns_app.einrichten_starten(str(daten.get("vorgang") or ""), str(daten.get("zone_id") or ""))
    except Exception as exc:                                  # noqa: BLE001
        return _fehler(exc)
    log.info("Azure-DNS-Einrichtung durch %s gestartet", user)
    return JSONResponse({"ok": True, **st})


@router.get("/api/tls/azure/einrichten/stand")
async def api_azure_einrichten_stand(vorgang: str = "", user: str = Depends(_require_admin)):
    st = azure_dns_app.einrichten_stand(vorgang)
    if st is None:
        return JSONResponse({"ok": False, "abgelaufen": True,
                             "meldung": "Kein Einrichtungslauf zu dieser Anmeldung (abgelaufen oder nach einem "
                                        "Neustart) — bitte erneut auf „Azure DNS einrichten“ klicken."},
                            status_code=404)
    if st["zustand"] == azure_dns_app.FERTIG:
        erg = st["ergebnis"]
        log.info("Azure DNS durch %s eingerichtet: App %s, Zone %s, Test %s", user, erg["app_id"], erg["zone"],
                 "ok" if erg["ok"] else "noch fehlgeschlagen")
        antwort = {**erg, "zustand": st["zustand"], "werte": azure_dns_app.felder_anzeige(),
                   "status": azure_dns_app.zustand()}
        if not erg["ok"]:
            antwort["meldung"] = ("Eingerichtet und gespeichert, aber der Test schlägt noch fehl. Azure braucht "
                                  "manchmal einige Minuten — dann „DNS-Provider testen“.")
            antwort["output"] = erg["test_text"]
        return JSONResponse(antwort)
    if st["zustand"] == azure_dns_app.FEHLER:
        return JSONResponse({**st, "ok": False})
    return JSONResponse({"ok": True, **st})
