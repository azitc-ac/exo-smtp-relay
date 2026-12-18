"""„587 mit OAuth“: Status, Prüfen, Zertifikat und Secret der App, Absender prüfen. Die Logik steht in `oauth_rueckweg`;
hier nur die Wege dorthin."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

import geheimspeicher
import oauth_absender
import oauth_app
import settings_store
import smarthost

from webui.deps import log, _require_admin

router = APIRouter()


@router.get("/api/oauth/status")
async def api_oauth_status(request: Request, user: str = Depends(_require_admin)):
    return JSONResponse({"ok": True, "bereit": smarthost.oauth_bereit(),
                         "schluessel_ort": geheimspeicher.schluessel_ort(),
                         "app": {"verfahren": oauth_app.verfahren(), "zertifikat": oauth_app.zertifikat_info(),
                                 "secret": oauth_app.secret_vorhanden()}})


@router.post("/api/oauth/pruefen")
async def api_oauth_pruefen(request: Request, user: str = Depends(_require_admin)):
    """Anmeldung am Server wirklich durchführen (kein Mail-Versand). `absender`: bei der App-Anmeldung das Postfach."""
    try:
        daten = await request.json()
    except ValueError:
        daten = {}
    absender = str(daten.get("absender") or "").strip()
    return JSONResponse(await asyncio.to_thread(smarthost.verbindungstest, absender))


@router.post("/api/oauth/app/zertifikat")
async def api_oauth_app_zertifikat(user: str = Depends(_require_admin)):
    """Neues Zertifikat der OAuth-App erzeugen (ersetzt das alte); den öffentlichen Teil lädt der Admin in Entra hoch."""
    try:
        info = await asyncio.to_thread(oauth_app.zertifikat_erzeugen)
    except Exception as exc:                                  # noqa: BLE001
        log.error("OAuth-App: Zertifikat nicht erzeugt: %s", exc)
        return JSONResponse({"ok": False, "error": "Das Zertifikat konnte nicht erzeugt werden (Geheimablage)."}, status_code=500)
    settings_store.update({"OAUTH_APP_AUTH": "zertifikat"})
    return JSONResponse({"ok": True, "zertifikat": info})


@router.get("/api/oauth/app/zertifikat.cer")
async def api_oauth_app_zertifikat_cer(user: str = Depends(_require_admin)):
    from fastapi.responses import Response
    der = oauth_app.zertifikat_cer()
    if not der:
        return JSONResponse({"ok": False, "error": "Noch kein Zertifikat erzeugt."}, status_code=404)
    return Response(der, media_type="application/pkix-cert",
                    headers={"Content-Disposition": 'attachment; filename="exo-smtp-relay-oauth.cer"'})


@router.post("/api/oauth/app/secret")
async def api_oauth_app_secret(request: Request, user: str = Depends(_require_admin)):
    """Secret der OAuth-App speichern (verschlüsselt in der Geheimablage; wird nie wieder angezeigt)."""
    try:
        daten = await request.json()
        oauth_app.secret_setzen(str(daten.get("secret") or ""))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except Exception as exc:                                  # noqa: BLE001
        log.error("OAuth-App: Secret nicht gespeichert: %s", exc)
        return JSONResponse({"ok": False, "error": "Das Secret konnte nicht gespeichert werden (Geheimablage)."}, status_code=500)
    settings_store.update({"OAUTH_APP_AUTH": "secret"})
    return JSONResponse({"ok": True})


@router.post("/api/oauth/absender")
async def api_oauth_absender(request: Request, user: str = Depends(_require_admin)):
    """Absenderadressen prüfen: je Adresse eine Testanmeldung, fehlende Rechte mit PowerShell-Befehl zum Kopieren.
    Das Relay setzt nichts."""
    try:
        daten = await request.json()
    except ValueError:
        daten = {}
    zusatz = [z.strip() for z in (daten.get("zusaetzlich") or []) if isinstance(z, str) and z.strip()]
    if "zusaetzlich" in daten:
        settings_store.update({"OAUTH_ABSENDER": zusatz})
    adressen = oauth_absender.zu_pruefende(zusatz)
    if not adressen:
        return JSONResponse({"ok": False, "error": "Noch keine Absender eingetragen. Trage die Adressen ein, die deine "
                                                   "Geräte als Absender verwenden."}, status_code=400)
    erg = await asyncio.to_thread(oauth_absender.pruefen, adressen)
    return JSONResponse({"ok": True, **erg})
