"""„587 mit OAuth“: Anmelden (PKCE und Gerätecode), Status, Abmelden, Prüfen. Die Logik steht in `oauth_rueckweg`;
hier nur die Wege dorthin."""
from __future__ import annotations

import asyncio
import html
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse

import geheimspeicher
import oauth_absender
import oauth_app
import oauth_rueckweg
import settings_store
import smarthost

from webui.deps import fusszeile, log, _get_session_user, _password_change_required, _require_admin

router = APIRouter()
_geraet: dict = {}          # laufende Geräteanmeldung: {device_code, client_id, tenant}


def _rueckleitung(request: Request) -> str:
    """Die Adresse, unter der der Browser die Oberfläche gerade aufruft — Microsoft schickt den Admin dorthin zurück."""
    host = (request.headers.get("host") or request.url.netloc or "").strip()
    schema = "https" if request.url.scheme == "https" else "http"
    return f"{schema}://{host}/oauth/rueckleitung" if host else ""


def _angemeldet() -> bool:
    try:
        return bool(geheimspeicher.lesen(oauth_rueckweg.REFRESH_NAME))
    except geheimspeicher.GeheimFehler:
        return False


def _app_und_mandant(daten: dict) -> tuple[str, str]:
    client_id = str(daten.get("client_id") or settings_store.get("OAUTH_CLIENT_ID") or "").strip()
    mandant = str(daten.get("tenant") or settings_store.get("OAUTH_TENANT") or "organizations").strip()
    return client_id, mandant


@router.get("/api/oauth/status")
async def api_oauth_status(request: Request, user: str = Depends(_require_admin)):
    return JSONResponse({"ok": True, "angemeldet": _angemeldet(), "bereit": smarthost.oauth_bereit(), "app_bereit": smarthost.oauth_bereit("clientcredentials"),
                         "flow": smarthost.oauth_flow(), "rueckleitung": _rueckleitung(request),
                         "benutzer": (settings_store.get("OAUTH_USER") or ""),
                         "schluessel_ort": geheimspeicher.schluessel_ort(),
                         "app": {"verfahren": oauth_app.verfahren(), "zertifikat": oauth_app.zertifikat_info(),
                                 "secret": oauth_app.secret_vorhanden()}})


@router.post("/api/oauth/anmelden")
async def api_oauth_anmelden(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    flow = str(daten.get("flow") or "")
    client_id, mandant = _app_und_mandant(daten)
    if flow not in ("authcode", "devicecode"):
        return JSONResponse({"ok": False, "error": "Diese Anmeldung gilt nur für „Anmeldung im Browser“ und „Gerätecode“."},
                            status_code=400)
    if not client_id:
        return JSONResponse({"ok": False, "error": "Erst die App-ID eintragen."}, status_code=400)
    settings_store.update({"OAUTH_CLIENT_ID": client_id, "OAUTH_TENANT": mandant, "OAUTH_FLOW": flow})
    try:
        if flow == "authcode":
            rueckleitung = _rueckleitung(request)
            _state, url = oauth_rueckweg.pkce_start(client_id, mandant, rueckleitung,
                                                    (settings_store.get("OAUTH_USER") or ""))
            return JSONResponse({"ok": True, "flow": flow, "auth_url": url, "rueckleitung": rueckleitung})
        start = await asyncio.to_thread(oauth_rueckweg.device_start, client_id, mandant)
    except oauth_rueckweg.OAuthFehler as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    _geraet.clear()
    _geraet.update(device_code=start["device_code"], client_id=client_id, tenant=mandant)
    return JSONResponse({"ok": True, "flow": flow, "code": start["user_code"], "adresse": start["verification_uri"],
                         "intervall": int(start.get("interval") or 5), "gueltig_sek": int(start.get("expires_in") or 900)})


@router.get("/api/oauth/geraet")
async def api_oauth_geraet(user: str = Depends(_require_admin)):
    """Abfrage der Geräteanmeldung: wartet | ok | fehler."""
    if not _geraet:
        return JSONResponse({"ok": False, "status": "fehler", "text": "Keine Anmeldung gestartet."})
    status, text = await asyncio.to_thread(oauth_rueckweg.device_abfragen, _geraet["client_id"], _geraet["tenant"],
                                           _geraet["device_code"])
    if status != "wartet":
        _geraet.clear()
    return JSONResponse({"ok": status == "ok", "status": status, "text": text, "angemeldet": _angemeldet()})


@router.post("/api/oauth/abmelden")
async def api_oauth_abmelden(user: str = Depends(_require_admin)):
    await asyncio.to_thread(oauth_rueckweg.vergessen)
    return JSONResponse({"ok": True, "angemeldet": False})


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


def _seite(ok: bool, text: str) -> str:
    kopf, farbe, symbol = (("Anmeldung gespeichert", "#16a34a", "✓") if ok else ("Anmeldung fehlgeschlagen", "#dc2626", "✗"))
    nachricht = json.dumps({"type": "oauth-done" if ok else "oauth-fail", "msg": text})
    return f"""<!DOCTYPE html><html lang="de"><head><meta charset="UTF-8"><title>{kopf}</title></head>
<body style="font-family:sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100vh;margin:0;background:#f8fafc">
<div style="text-align:center;padding:40px;max-width:460px"><div style="font-size:52px;margin-bottom:16px">{symbol}</div>
<h2 style="color:{farbe};margin:0 0 10px">{kopf}</h2><p style="color:#64748b;margin:0">{html.escape(text)}</p>
<p style="margin-top:18px"><a href="/einstellungen#rueckweg">Zurück zu den Einstellungen</a></p></div>
{fusszeile()}
<script>try{{window.opener&&window.opener.postMessage({nachricht},window.opener.location.origin);}}catch(e){{}}
{'setTimeout(function(){window.close();},1500);' if ok else ''}</script></body></html>"""


@router.get("/oauth/rueckleitung", response_class=HTMLResponse)
async def oauth_rueckleitung(request: Request, code: str = "", state: str = "", error: str = "",
                             error_description: str = ""):
    """Rückkehr von Microsoft nach der Anmeldung im Browser. Läuft nicht über `_check_auth` (Navigation des Browsers);
    ohne Anmeldung an der Oberfläche wird nichts ausgeführt."""
    if error:
        return HTMLResponse(_seite(False, oauth_rueckweg.aadsts_text({"error": error,
                                                                       "error_description": error_description})))
    if not _get_session_user(request):
        return HTMLResponse(_seite(False, "Nicht an der Oberfläche angemeldet. Bitte zuerst anmelden und dann noch "
                                          "einmal „Anmelden“ wählen."))
    if _password_change_required():
        return HTMLResponse(_seite(False, "Zuerst das Startpasswort ändern (Einrichtung → Schritt 1)."))
    try:
        token = await asyncio.to_thread(oauth_rueckweg.pkce_abschliessen, state, code)
    except oauth_rueckweg.OAuthFehler as exc:
        return HTMLResponse(_seite(False, str(exc)))
    except Exception as exc:                                  # noqa: BLE001
        log.error("OAuth-Rückleitung: %s", exc)
        return HTMLResponse(_seite(False, "Die Anmeldung konnte nicht gespeichert werden."))
    if token.benutzer and not (settings_store.get("OAUTH_USER") or "").strip():
        settings_store.update({"OAUTH_USER": token.benutzer})
    return HTMLResponse(_seite(True, f"Angemeldet als {token.benutzer or 'dem gewählten Konto'}. Dieses Fenster schließt sich …"))
