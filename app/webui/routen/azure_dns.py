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

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

import azure_dns_app

from webui.deps import log, _require_admin

router = APIRouter()

# Zone in einem anderen Tenant als dem des Kontos: ausgeschaltet. Das gemeinsame Modul azure_dns_app kann es; Oberfläche und
# Routen des Relays bieten es nur mit True an (Feld „Tenant der DNS-Zone“, Vorschläge, Hinweistexte).
FREMDER_TENANT = False


def _nur_eigener_tenant(antwort: dict) -> dict:
    """Antwort ohne Vorschläge für andere Tenants. Der Satz des gemeinsamen Moduls verweist auf das Eingabefeld, das es dann
    nicht gibt."""
    aus = {k: v for k, v in antwort.items() if k != "andere_tenants"}
    if "andere_tenants" in antwort and not antwort.get("ok"):
        aus["meldung"] = (f"Im Tenant {antwort['tenant']} ist keine DNS-Zone sichtbar, auf die du Zugriff hast. Melde dich "
                          "mit einem Konto des Tenants an, in dem die Zone liegt.")
    return aus


def _fehler(exc: Exception, status: int = 502) -> JSONResponse:
    if isinstance(exc, azure_dns_app.AnmeldungAbgelaufen):
        status = 400
    elif not hasattr(exc, "details"):
        status = 500
    return JSONResponse(azure_dns_app.fehlerantwort(azure_dns_app.fehler_stand(exc)), status_code=status)


@router.get("/api/tls/azure/anmelden")
async def api_azure_anmelden(tenant: str = "", user: str = Depends(_require_admin)):
    """`tenant`: Tenant der DNS-Zone (ID oder Domäne), nur mit FREMDER_TENANT; leer = Heimat-Tenant des Kontos."""
    if tenant.strip() and not FREMDER_TENANT:
        return JSONResponse({"ok": False, "detail": "Die Zone muss im Tenant des Kontos liegen, mit dem du dich anmeldest."},
                            status_code=400)
    try:
        auth_url = azure_dns_app.anmeldung_starten(tenant=tenant)
    except azure_dns_app.TenantUngueltig as exc:
        return JSONResponse({"ok": False, "detail": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "auth_url": auth_url,
                         "redirect_uri": azure_dns_app.REDIRECT_URI, "paste": True})


@router.post("/api/tls/azure/einloesen")
async def api_azure_einloesen(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    try:
        antwort, status = await asyncio.to_thread(azure_dns_app.rueckadresse_einloesen, str(daten.get("url") or ""))
    except Exception as exc:                                  # noqa: BLE001
        log.warning("Azure-DNS-Einrichtung (Anmeldung) durch %s: %s", user, exc)
        return _fehler(exc)
    if not FREMDER_TENANT:
        antwort = _nur_eigener_tenant(antwort)
    return JSONResponse(antwort if status < 400 else azure_dns_app.fehlerantwort(antwort), status_code=status)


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
        return JSONResponse(azure_dns_app.fehlerantwort({"abgelaufen": True,
                             "meldung": "Kein Einrichtungslauf zu dieser Anmeldung (abgelaufen oder nach einem "
                                        "Neustart) — bitte erneut auf „Azure DNS einrichten“ klicken."}),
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
