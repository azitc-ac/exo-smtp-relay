"""Betrieb: Erreichbarkeit, Übersicht, Protokoll, Mail-Protokoll."""
from __future__ import annotations

import asyncio
import json as _json
import queue as _queue_mod

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

import aenderungen_routen
import aenderungen_web
import aenderungsprotokoll
import annahme
import config
import exo_mailboxes
import mail_audit
import relay_hosts
import settings_store
import smarthost
import smtp_relay
import tls_cert

from webui.deps import (templates, _gateway_name, _require_admin, _make_log_token,
                        _check_log_token, _LOG_BUFFER, _LOG_SUBSCRIBERS, _LOG_SUBSCRIBERS_LOCK)

router = APIRouter()


@router.get("/health")
async def health():
    """Ohne Anmeldung — für Docker-HEALTHCHECK und den Online-Punkt der Leiste.
    Sagt, ob der Listener bedient; verrät sonst nichts."""
    import runtime_state
    c = runtime_state.smtp_controller
    smtp_ok = bool(c and getattr(c, "server", None))
    return JSONResponse({"ok": True, "smtp": smtp_ok, "version": config.VERSION},
                        status_code=200 if smtp_ok else 503)


@router.get("/log/aenderungen", response_class=HTMLResponse)
async def aenderungen_page(request: Request, user: str = Depends(_require_admin)):
    """Protokolle → Änderungen: wer hat wann was geändert."""
    return templates.TemplateResponse(request=request, name="aenderungen.html", context={
        "active": "log", "gateway_name": _gateway_name(),
        "namen": aenderungen_routen.NAMEN, "felder": aenderungen_routen.FELDER,
        "tage": settings_store.frist_tage("AENDERUNGEN_RETENTION_DAYS"),
        "auswahl": await asyncio.to_thread(aenderungsprotokoll.auswahl)})


def _aenderungen_filter(request: Request) -> dict:
    try:
        return aenderungen_web.filter_aus(request, settings_store.anzeige_zone())
    except ValueError:
        raise HTTPException(400, "Datum ungültig")


@router.get("/api/aenderungen")
async def api_aenderungen(request: Request, vor: int = 0, user: str = Depends(_require_admin)):
    """Eine Seite; Filter: von, bis, bereich, wer, q."""
    f = _aenderungen_filter(request)
    d = await asyncio.to_thread(lambda: aenderungsprotokoll.lesen(vor=vor, **f))
    for z in d["zeilen"]:
        z["zeit"] = settings_store.ortszeit(z["ts"], sekunden=True)
    return {"ok": True, **d}


@router.get("/api/aenderungen.csv")
async def api_aenderungen_csv(request: Request, user: str = Depends(_require_admin)):
    text = await asyncio.to_thread(aenderungen_web.als_csv, _aenderungen_filter(request),
                                   lambda ts: settings_store.ortszeit(ts, sekunden=True))
    return Response(text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="aenderungen.csv"', "Cache-Control": "no-store"})


@router.get("/", response_class=HTMLResponse)
async def startseite(request: Request, user: str = Depends(_require_admin)):
    # Bis der Assistent abgeschlossen ist, führt der Weg dorthin. Der Menüpunkt „Übersicht“ geht trotzdem (/uebersicht):
    # Gerade beim ersten Gerät will man sehen, was ankommt.
    if not settings_store.get("SETUP_COMPLETE"):
        return RedirectResponse("/einrichtung", status_code=302)
    return await dashboard(request, user)


@router.get("/uebersicht", response_class=HTMLResponse)
async def dashboard(request: Request, user: str = Depends(_require_admin)):
    return templates.TemplateResponse(
        request=request, name="dashboard.html",
        context={"active": "dashboard", "gateway_name": _gateway_name(),
                 "einrichtung_offen": not settings_store.get("SETUP_COMPLETE"),
                 "aufbewahrung": mail_audit.aufbewahrung_tage()})


@router.get("/api/einlieferungen")
async def api_einlieferungen(q: str = "", fehler: int = 0, tage: int = 30, vor: int = 0, user: str = Depends(_require_admin)):
    """Tabelle „Letzte Einlieferungen“: Suche, „nur Fehler“ und Weiterblättern. Der Name aus der Geräteliste gehört dazu,
    damit man das Gerät erkennt und danach suchen kann."""
    tage = tage if tage in (1, 7, 30, 90) else 30

    def lesen() -> dict:
        namen = {g["ip"]: g.get("kommentar") or "" for g in relay_hosts.liste()}
        return mail_audit.suchen(q[:200], nur_fehler=bool(fehler), tage=tage, vor=max(0, vor), geraete=namen)
    d = await asyncio.to_thread(lesen)
    if d.get("fehler"):
        return JSONResponse({"ok": False, "error": "Das Mail-Protokoll ist gerade nicht lesbar."}, status_code=500)
    return JSONResponse({"ok": True, **d})


@router.get("/api/dashboard")
async def api_dashboard(tage: int = 30, namen: int = 0, user: str = Depends(_require_admin)):
    """Alles fürs Dashboard in einem Aufruf: Zustand, Zähler, Geräte mit
    Auswertung (TLS/Klartext, intern/extern), Abweisungen, Lernmodus."""
    tage = tage if tage in (1, 7, 30, 90) else 30
    if namen:
        relay_hosts.namen_nachtragen()
    auswertung = mail_audit.auswertung(tage)
    geraete = mail_audit.mit_statistik(relay_hosts.liste(), auswertung)
    adressen = exo_mailboxes.known_addresses()
    modus = smarthost.modus()
    bis = smtp_relay.lernmodus_bis()
    from datetime import datetime, timezone
    import bilanz
    import exo_quelle
    import gesamtstand
    import geraete_regeln
    import proxy_meldung
    import speicher
    return JSONResponse({
        "ok": True,
        "gesamtstand": await asyncio.to_thread(gesamtstand.stand),
        "speicher": speicher.stand(),
        "bilanz": bilanz.stand_offen(),
        "proxy_zuletzt": proxy_meldung.zuletzt(),
        "von_zuletzt": geraete_regeln.zuletzt(),
        "exo_annahme": exo_quelle.zustand(),
        "tage": tage,
        "relay_an": bool(settings_store.get("SMTP_RELAY_ENABLED")),
        "annahme": annahme.stand(),
        "lernmodus": {
            "aktiv": bis is not None,
            "rest_sek": max(0, int((bis - datetime.now(timezone.utc)).total_seconds())) if bis else 0,
            "bereiche": settings_store.get("SMTP_RELAY_LERN_NETZE") or [],
            "extern_vorgabe": bool(settings_store.get("SMTP_RELAY_EXTERN_VORGABE")),
            "max_minuten": smtp_relay.MAX_LERNDAUER_MIN,
            "standard_minuten": smtp_relay.STANDARD_LERNDAUER_MIN,
        },
        "geraete": geraete,
        "fenster": list(relay_hosts.FENSTER),
        "abgewiesen": relay_hosts.abgewiesene(),
        "gesamt": auswertung["gesamt"],
        "zurueckgehalten": mail_audit.zurueckgehalten(tage),
        "heute": mail_audit.zaehler_heute(),
        "adressen": len(adressen),
        "exo": exo_mailboxes.zustand(),
        "rueckweg": {"modus": modus, "konfiguriert": not smarthost.fehlt(),
                     "umstellung": modus == "umstellung",
                     "ziel": settings_store.get("EXO_SMARTHOST") if modus == "smarthost"
                     else settings_store.get("SUBMIT_HOST")},
        "tls": tls_cert.info(),
        "smtp_port": config.SMTP_PORT,
    })


# Hinweise im Dashboard, die „Gesehen“ tragen: je Hinweis die Zähler, die er zeigt (bilanz.NAMEN).
QUITTIERBAR = {
    "bilanz": ("luecke", "doppelt"),
    "schleife": ("schleife",),
    "proxy": ("proxy_unbekannt",),
    "ueberlast": ("ueberlast",),
    "von": ("von_fremd", "von_unlesbar"),
    "zeit_nach_data": ("zeit_nach_data",),
    "wiederholungen": ("wiederholungen",),
    "abgewiesen": ("abgewiesen", "ndr", "ndr_unterdrueckt", "ndr_gescheitert"),
}


@router.post("/api/dashboard/gesehen")
async def api_dashboard_gesehen(request: Request, user: str = Depends(_require_admin)):
    """Hinweis als gesehen vermerken: Er erscheint erst wieder bei neuen Ereignissen."""
    import bilanz
    daten = await request.json()
    hinweis = (daten or {}).get("hinweis") if isinstance(daten, dict) else None
    if hinweis not in QUITTIERBAR:
        return JSONResponse({"ok": False, "error": "Unbekannter Hinweis."}, status_code=400)
    try:
        await asyncio.to_thread(bilanz.quittieren, list(QUITTIERBAR[hinweis]))
    except OSError:
        return JSONResponse({"ok": False, "error": "Konnte nicht gespeichert werden."}, status_code=500)
    return JSONResponse({"ok": True})


LOG_KEKS = "log_strom"


@router.get("/log", response_class=HTMLResponse)
async def log_page(request: Request, user: str = Depends(_require_admin)):
    antwort = templates.TemplateResponse(
        request=request, name="log.html", context={"active": "log", "gateway_name": _gateway_name()})
    # Als Keks, nicht in der Adresse: Adressen landen in Protokollen von Proxys und im Verlauf. Eine eigene Marke statt
    # der Sitzung, weil der Protokollstrom auch beim Notzugang mit Kennwort (ohne Sitzung) laufen muss.
    antwort.set_cookie(LOG_KEKS, _make_log_token(), max_age=3600, path="/log/stream", httponly=True, samesite="strict",
                       secure=request.url.scheme == "https")
    return antwort


@router.get("/log/stream")
async def log_stream(request: Request):
    if not _check_log_token(request.cookies.get(LOG_KEKS, "")):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    q: _queue_mod.Queue = _queue_mod.Queue(maxsize=200)
    with _LOG_SUBSCRIBERS_LOCK:
        _LOG_SUBSCRIBERS.append(q)

    async def generate():
        for line in list(_LOG_BUFFER):
            yield f"data: {_json.dumps(line)}\n\n"
        try:
            while True:
                try:
                    line = q.get_nowait()
                    yield f"data: {_json.dumps(line)}\n\n"
                except _queue_mod.Empty:
                    await asyncio.sleep(0.4)
                    yield ": keepalive\n\n"
        finally:
            with _LOG_SUBSCRIBERS_LOCK:
                try:
                    _LOG_SUBSCRIBERS.remove(q)
                except ValueError:
                    pass

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/log/postfix", response_class=HTMLResponse)
async def postfix_log_page(request: Request, user: str = Depends(_require_admin)):
    import postfix_protokoll
    return templates.TemplateResponse(
        request=request, name="postfix_log.html",
        context={"active": "log", "gateway_name": _gateway_name(), "tage": postfix_protokoll.tage()})


@router.get("/api/log/postfix")
async def api_postfix_log(q: str = "", n: int = 200, user: str = Depends(_require_admin)):
    import postfix_protokoll
    return JSONResponse(postfix_protokoll.lesen(q, n))


@router.get("/api/logs/search")
async def api_logs_search(q: str = "", time_from: str = "", time_to: str = "",
                          user: str = Depends(_require_admin)):
    if not q and not (time_from or time_to):
        raise HTTPException(400, "Suchbegriff oder Zeitraum fehlt")
    import log_manager
    results = log_manager.search(q, max_lines=500, time_from=time_from, time_to=time_to)
    return JSONResponse({"results": results, "count": len(results)})


@router.get("/api/audit/events")
async def api_audit_events(action: str | None = None, quelle: str | None = None,
                           limit: int = 200, offset: int = 0,
                           user: str = Depends(_require_admin)):
    return JSONResponse({"events": mail_audit.query_events(action=action, quelle=quelle,
                                                           limit=min(limit, 500), offset=offset)})
