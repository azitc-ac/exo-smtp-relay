"""Der Einrichtungsassistent — wenige Klicks, im Hintergrund die ganze Arbeit.

Sechs Schritte, jeder mit sichtbarem Zustand:

  1. Passwort setzen
  2. Hostname: DNS-Prüfung (interner Eintrag auf diesen Server), Zertifikat von Let's Encrypt
  3. Entra-Login → App-Registrierung, Zustimmung, Rolle, Zertifikat-Upload,
     Tenant, Smarthost — alles automatisch (`setup_wizard.run_post_auth_setup`)
  4. Inbound-Connector in Exchange Online (PowerShell)
  5. Geräte: Lernmodus oder von Hand
  6. Abschluss

`/` leitet hierher, bis Schritt 6 geklickt ist.
"""
from __future__ import annotations

import asyncio
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

import auth_cert
import config
import dns_pruefung
import exo_mailboxes
import exo_setup
import pkce as pkce_mod
import rechte
import relay_hosts
import settings_store
import setup_wizard
import smarthost
import smtp_relay
import testmail
import tls_cert

from webui.deps import (templates, fusszeile, log, _gateway_name, _require_admin, _get_session_user,
                        _password_change_required)
from webui.routen.einstellungen import _le_zustand

router = APIRouter()


def _lern_rest_min() -> int | None:
    """Restminuten des Lernmodus für Schritt 5 — None, wenn er nicht läuft (smtp_relay entscheidet)."""
    bis = smtp_relay.lernmodus_bis()
    if bis is None:
        return None
    return max(1, int((bis - datetime.now(timezone.utc)).total_seconds() // 60) + 1)


def offene_schritte(z: dict) -> list[int]:
    """Nummern der Schritte 1 bis 5, die noch offen sind (dieselben Bedingungen wie die Seite).

    Schritt 6 ist der Abschluss selbst und zählt nicht mit: Ob die Einrichtung fertig ist,
    folgt aus den Schritten davor, nicht aus dem Merker „abgeschlossen“ allein."""
    tls = z.get("tls") or {}
    dns = z.get("dns") or {}
    r = z.get("rechte") or {}
    hand = bool(z.get("von_hand"))
    erledigt = {
        1: bool(z.get("password_ok")),
        2: bool(z.get("hostname") and dns.get("ok") and tls.get("vorhanden") and not tls.get("fehler")),
        3: bool(z.get("azure_app_created")) or (hand and bool(z.get("rueckweg_da") and z.get("adressen_da"))),
        # Die eigene App bleibt sonst Exchange-Administrator, während der Abschluss „Erledigt“ sagt.
        # Von Hand: Das Relay kann den Connector ohne App nicht sehen, es zählt die Angabe des Betreibers.
        4: (hand and bool(z.get("connector_von_hand") or z.get("ohne_connector")))
        or (bool(z.get("connector_created")) and not (r.get("eigene_app") and not r.get("herabgestuft"))),
        5: bool(z.get("geraete")),
    }
    return [n for n in sorted(erledigt) if not erledigt[n]]


def zustand() -> dict:
    """Was ist erledigt? Eine Quelle für Seite und Live-Aktualisierung."""
    s = settings_store.get_all()
    geraete = relay_hosts.liste()
    tls = tls_cert.info()
    z = {
        "password_ok": not _password_change_required(),
        "hostname": s.get("PUBLIC_HOSTNAME") or "",
        "dns": dns_pruefung.pruefen(s.get("PUBLIC_HOSTNAME") or ""),
        "tls": tls,
        # Kann Let's Encrypt für diesen Namen überhaupt ausstellen?
        "name_oeffentlich": tls_cert.oeffentlicher_name(s.get("PUBLIC_HOSTNAME") or ""),
        "connector_variante": tls_cert.connector_variante(tls, s.get("PUBLIC_HOSTNAME") or ""),
        "login_rechte": pkce_mod.bootstrap_rechte(),
        "login_standard": pkce_mod.DIALOG_STANDARD,
        "bootstrap_client_id": s.get("BOOTSTRAP_CLIENT_ID") or "",
        "bootstrap_redirect_uris": s.get("BOOTSTRAP_REDIRECT_URIS") or [],
        "sso_redirect_uri": setup_wizard.sso_redirect_uri(),
        "localhost_redirect_uri": setup_wizard.aktuelle_localhost_uri(),
        "erstlogin_uri": setup_wizard.fallback_redirect_uri(),
        "azure_app_created": bool(s.get("AZURE_APP_CREATED")),
        "tenant_domain": s.get("TENANT_DOMAIN") or "",
        "tenant_id": s.get("TENANT_ID") or "",
        "client_id": s.get("CLIENT_ID") or "",
        "smarthost": s.get("EXO_SMARTHOST") or "",
        "auth_cert": auth_cert.info(),
        "auth_cert_lauf": s.get("AUTH_CERT_LAUF") or {},
        "rechte": rechte.zustand(),
        "exo": exo_mailboxes.zustand(),
        "connector_created": bool(s.get("EXO_CONNECTOR_CREATED")),
        "connector_lauf": s.get("EXO_CONNECTOR_LAUF") or {},
        "lern_rest_min": _lern_rest_min(),
        "lern_netze": s.get("SMTP_RELAY_LERN_NETZE") or [],
        "quell_netze": s.get("SMTP_QUELL_NETZE") or [],
        "netz_vorschlag": _netz_vorschlag(),
        "geraete": len(geraete),
        # Liste im Schritt selbst — nicht nur „1 Gerät“, sondern mit Namen.
        "geraete_liste": [{"ip": g["ip"], "name": g.get("kommentar") or g.get("dns") or "",
                           "extern": g.get("extern")} for g in geraete[:20]],
        "setup_complete": bool(s.get("SETUP_COMPLETE")),
        "pwsh": config.PWSH,
        "webui_port": config.WEBUI_PORT,
        "smtp_port": config.SMTP_PORT,
    }
    # Ohne Microsoft-Anmeldung. Gibt es eine App des Assistenten, gilt der normale Weg.
    z["von_hand"] = bool(s.get("EINRICHTUNG_VON_HAND")) and not z["azure_app_created"]
    z["rueckweg_da"] = not smarthost.fehlt()
    z["adressen_da"] = bool(exo_mailboxes.known_addresses())
    z["ohne_connector"] = smarthost.modus() == "oauth"
    z["connector_von_hand"] = bool(s.get("CONNECTOR_VON_HAND"))
    z["connector_befehl"] = exo_setup.connector_befehl(z["hostname"], z["connector_variante"] == "zertifikat") if z["hostname"] else ""
    z["offene_schritte"] = offene_schritte(z)
    return z


@router.get("/einrichtung", response_class=HTMLResponse)
async def einrichtung_page(request: Request, user: str = Depends(_require_admin)):
    return templates.TemplateResponse(
        request=request, name="einrichtung.html",
        context={"active": "einrichtung", "gateway_name": _gateway_name(), "e": zustand(),
                 "s": settings_store.public_view(),
                 # Let's Encrypt im Assistenten: derselbe Zustand und dieselbe Vorlage
                 # (_letsencrypt.html) wie unter Einstellungen → TLS.
                 "le": _le_zustand(),
                 "tm": testmail.zustand(),
                 "auth_error": request.query_params.get("auth_error", "")})


@router.get("/api/setup/status")
async def api_setup_status(user: str = Depends(_require_admin)):
    return JSONResponse({"ok": True, **zustand()})


# ── Schritt 2: Hostname ──────────────────────────────────────────────────────

def _netz_vorschlag() -> str:
    """Lokales Subnetz als Vorschlag für Schritt 5 (smtp_acl: erlaubte Netze, im Zweifel verweigern)."""
    try:
        import smtp_acl
        return smtp_acl.vorschlag()
    except Exception:                                         # noqa: BLE001
        return ""


@router.post("/api/setup/hostname")
async def api_setup_hostname(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    hostname = (daten.get("hostname") or "").strip().lower()
    if not hostname or " " in hostname or "/" in hostname:
        return JSONResponse({"ok": False, "error": "Bitte einen Hostnamen wie relay.example.com angeben."},
                            status_code=400)
    settings_store.update({"PUBLIC_HOSTNAME": hostname})
    import direktweg
    direktweg.nach_aenderung({"PUBLIC_HOSTNAME"})            # HELO des Direktversands folgt dem Namen
    # Sofort prüfen, ob der Name im eigenen Netz auf diesen Server auflöst: erst der
    # DNS-Eintrag, dann das Zertifikat.
    dns = await asyncio.to_thread(dns_pruefung.pruefen, hostname, frisch=True)
    log.info("Hostname durch %s auf %s gesetzt — DNS: %s", user, hostname, dns["hinweis"])
    return JSONResponse({"ok": True, "dns": dns, "tls": tls_cert.info()})


@router.post("/api/setup/dns-pruefen")
async def api_setup_dns_pruefen(user: str = Depends(_require_admin)):
    hostname = (settings_store.get("PUBLIC_HOSTNAME") or "").strip()
    if not hostname:
        return JSONResponse({"ok": False, "error": "Erst einen Hostnamen eintragen."}, status_code=400)
    return JSONResponse({"ok": True, "dns": await asyncio.to_thread(dns_pruefung.pruefen, hostname, frisch=True)})


# ── Schritt 3 und 4 ohne Microsoft-Anmeldung ─────────────────────────────────

@router.post("/api/setup/von-hand")
async def api_setup_von_hand(request: Request, user: str = Depends(_require_admin)):
    """`an`: Weg ohne Microsoft-Anmeldung wählen oder verlassen. `connector`: „Ich habe den Connector angelegt“."""
    daten = await request.json()
    neu = {}
    if isinstance(daten, dict):
        neu = {ziel: daten[k] for k, ziel in (("an", "EINRICHTUNG_VON_HAND"), ("connector", "CONNECTOR_VON_HAND"))
               if isinstance(daten.get(k), bool)}
    if not neu:
        return JSONResponse({"ok": False, "error": "Keine gültige Angabe."}, status_code=400)
    settings_store.update(neu)
    return JSONResponse({"ok": True})


# ── Schritt 3: Entra-Login ───────────────────────────────────────────────────

def _herkunft_uri(request: Request) -> str:
    """Die Rückadresse unter der Adresse, über die der Browser die Oberfläche GERADE aufruft —
    mit dem Schema dieser Laufzeit: ohne Zertifikat HTTP (main._run_webui). Entra
    nimmt HTTP nur für localhost; eine HTTP-Herkunft trägt patch_bootstrap_redirect_uri nicht ein."""
    host = (request.headers.get("host") or request.url.netloc or "").strip()
    schema = "https" if request.url.scheme == "https" else "http"
    return f"{schema}://{host}/auth/callback" if host else ""


def _setup_redirect_uri(zweck: str, herkunft: str = "") -> str:
    """HTTPS-Rückadresse nur, wenn der Browser des Admins sie erreicht UND die Login-App sie
    kennt: die Adresse, über die er die Oberfläche gerade aufruft (`herkunft`). Sonst
    localhost (Copy-Paste). Nicht ungeprüft der öffentliche Hostname aus dem
    Zertifikat — der löst oft nur von aussen auf (oder gar nicht: DNS-01 braucht nur TXT),
    und das Login-Fenster landete sonst auf DNS_PROBE_FINISHED_NXDOMAIN.
    Einrichtung (Schritt 3): immer Graph-CLI-App (pkce.client_fuer), also `http://localhost`."""
    if zweck == "einrichtung":
        return setup_wizard.fallback_redirect_uri()
    if herkunft and herkunft in (settings_store.get("BOOTSTRAP_REDIRECT_URIS") or []):
        return herkunft
    return setup_wizard.aktuelle_localhost_uri()


@router.get("/auth/start")
async def auth_start(request: Request, user: str = Depends(_require_admin)):
    """Anmeldeadresse als JSON — für den Knopf im Assistenten."""
    herkunft = _herkunft_uri(request)
    zweck = request.query_params.get("zweck") or "einrichtung"
    if zweck not in pkce_mod.ZWECKE:
        raise HTTPException(400, "Unbekannter Zweck")
    redirect_uri = _setup_redirect_uri(zweck, herkunft)
    _state, auth_url = pkce_mod.create_session(redirect_uri, zweck, herkunft)
    return JSONResponse({"auth_url": auth_url, "redirect_uri": redirect_uri,
                         "paste": redirect_uri.startswith("http://localhost")})


_ERFOLG = {   # Text je Zweck des Logins, nicht immer „eingerichtet“
    "einrichtung": "App-Registrierung und Auth-Zertifikat eingerichtet.",
    "herabstufen": "Anmeldung erfolgreich — die App wird auf Leserechte zurückgesetzt.",
    "hochstufen": "Anmeldung erfolgreich — die App hat wieder Exchange-Administrator.",
}


def _callback_page(ok: bool, msg: str = "", zweck: str = "einrichtung") -> str:
    icon, heading, body, color = (("✓", "Anmeldung abgeschlossen",
                                   _ERFOLG.get(zweck, _ERFOLG["einrichtung"]) + " Dieses Fenster schließt sich …",
                                   "#16a34a") if ok
                                  else ("✗", "Anmeldung fehlgeschlagen", msg or "Unbekannter Fehler", "#dc2626"))
    import json as _json
    post = _json.dumps({"type": "setup-auth-done" if ok else "setup-auth-fail", "msg": msg})
    return f"""<!DOCTYPE html><html lang="de"><head><meta charset="UTF-8"><title>{heading}</title></head>
<body style="font-family:sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100vh;margin:0;background:#f8fafc">
<div style="text-align:center;padding:40px;max-width:460px"><div style="font-size:52px;margin-bottom:16px">{icon}</div>
<h2 style="color:{color};margin:0 0 10px">{heading}</h2><p style="color:#64748b;margin:0">{body}</p>
<p style="margin-top:18px"><a href="/einrichtung">Zur Einrichtung</a></p></div>
{fusszeile()}
<script>try{{window.opener&&window.opener.postMessage({post},window.opener.location.origin);}}catch(e){{}}
{'setTimeout(function(){window.close();},1500);' if ok else ''}</script></body></html>"""


class _SitzungAbgelaufen(RuntimeError):
    """Kein Fehler des Dienstes — der Betreiber klickt einfach noch einmal."""


async def _nach_login(code: str, state: str) -> dict:
    sitzung = pkce_mod.pop_session(state)
    if not sitzung:
        raise _SitzungAbgelaufen("Anmeldesitzung abgelaufen — bitte erneut auf „Jetzt anmelden“ klicken.")
    antwort = await pkce_mod.exchange_code(code, sitzung["verifier"], sitzung["redirect_uri"],
                                           sitzung.get("client_id") or "")
    token, gueltig = antwort["access_token"], antwort.get("expires_in")
    zweck = sitzung.get("zweck") or "einrichtung"
    # Nur die Rechte ändern — keine neue App, kein neues Zertifikat.
    if zweck == "herabstufen":
        lauf = await rechte.herabstufen(token)
        return {"rechte": lauf, "app_id": settings_store.get("CLIENT_ID"), "zweck": zweck}
    if zweck == "hochstufen":
        rechte.merke_admin_token(token, gueltig)
        lauf = await rechte.adminrolle_zuweisen(token)
        return {"rechte": lauf, "app_id": settings_store.get("CLIENT_ID"), "zweck": zweck}
    ergebnis = await setup_wizard.run_post_auth_setup(token, gueltig, sitzung.get("herkunft") or "")
    # Die Postfachliste gleich holen — im Hintergrund, der Login soll nicht darauf warten.
    asyncio.get_running_loop().run_in_executor(None, exo_mailboxes.list_mailboxes, True)
    return ergebnis


@router.get("/auth/callback", response_class=HTMLResponse)
async def auth_callback(request: Request, code: str = "", state: str = "", error: str = "",
                        error_description: str = ""):
    """Rückkehr von Microsoft (HTTPS-Weg, im Popup). Ohne Sitzung wird nichts
    ausgeführt — dann bleibt der Copy-Paste-Weg."""
    if error:
        return HTMLResponse(_callback_page(False, f"{error}: {error_description}"))
    if not _get_session_user(request):
        return HTMLResponse(_callback_page(False, "Nicht angemeldet — kopiere die Adresse dieser Seite und füge sie "
                                                  "in der Einrichtung über „Fenster zeigt eine Fehlerseite? Adresse "
                                                  "hier einfügen“ ein."))
    # Läuft nicht über `_check_auth` — die Sperre des Auslieferungs-Kennworts
    # (deps._vorgabe_kennwort_sperre) gilt hier deshalb ausdrücklich.
    if _password_change_required():
        return HTMLResponse(_callback_page(False, "Zuerst das Startpasswort ändern "
                                                  "(Einrichtung → Schritt 1)."))
    try:
        ergebnis = await _nach_login(code, state)
    except Exception as exc:                                  # noqa: BLE001
        log.error("Einrichtung nach Login fehlgeschlagen: %s", exc)
        return HTMLResponse(_callback_page(False, str(exc)))
    ergebnis = ergebnis or {}
    if ergebnis.get("rechte", {}).get("ok") is False:
        return HTMLResponse(_callback_page(False, ergebnis["rechte"].get("text") or "Rechte nicht geändert"))
    return HTMLResponse(_callback_page(True, zweck=ergebnis.get("zweck") or "einrichtung"))


@router.post("/api/setup/auth-paste")
async def api_setup_auth_paste(request: Request, user: str = Depends(_require_admin)):
    """Copy-Paste-Weg: Die Adresse, auf der der Browser nach dem Login landete."""
    daten = await request.json()
    try:
        params = urllib.parse.parse_qs(urllib.parse.urlparse((daten.get("url") or "").strip()).query)
    except Exception:                                         # noqa: BLE001
        raise HTTPException(400, "Ungültige Adresse")
    if params.get("error"):
        raise HTTPException(400, f"Microsoft meldet: {params['error'][0]} — "
                                 f"{params.get('error_description', [''])[0]}")
    code, state = params.get("code", [""])[0], params.get("state", [""])[0]
    if not code or not state:
        raise HTTPException(400, "Die Adresse enthält keinen Code. Bitte die komplette Adresse aus "
                                 "der Adressleiste des Login-Fensters kopieren (enthält …/auth/callback?code=…&state=…).")
    try:
        ergebnis = await _nach_login(code, state)
    except _SitzungAbgelaufen as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:                                  # noqa: BLE001
        log.error("Einrichtung nach Login fehlgeschlagen: %s", exc)
        raise HTTPException(500, str(exc))
    log.info("Einrichtung nach Login abgeschlossen durch %s: App %s", user, ergebnis.get("app_id"))
    return JSONResponse({"ok": True, **{k: v for k, v in ergebnis.items() if k != "tenant"}})


# ── Schritt 4: Connector ─────────────────────────────────────────────────────

@router.post("/api/setup/exo-check")
async def api_setup_exo_check(user: str = Depends(_require_admin)):
    modul = await asyncio.to_thread(exo_setup.modul_pruefen)
    if not modul["ok"]:
        return JSONResponse({"ok": False, "modul": modul, "text": modul["text"]})
    anmeldung = await asyncio.to_thread(exo_setup.verbindung_testen)
    return JSONResponse({"ok": anmeldung["ok"], "modul": modul, "text": anmeldung["text"]})


@router.post("/api/setup/connector")
async def api_setup_connector(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    hostname = (settings_store.get("PUBLIC_HOSTNAME") or "").strip()
    if not hostname:
        return JSONResponse({"ok": False, "output": "Erst Schritt 2 (Hostname) erledigen."}, status_code=400)
    ips = daten.get("sender_ips") or ""
    if isinstance(ips, str):
        ips = [t.strip() for t in ips.split(",") if t.strip()]
    r = await asyncio.to_thread(exo_setup.connector_einrichten, hostname, ips, daten.get("ip_entfernen") is True)
    log.info("Inbound-Connector über den Assistenten durch %s: %s", user, "ok" if r.get("ok") else "fehlgeschlagen")
    # Admin-Recht wird nur für den Connector gebraucht — gleich danach zurück auf
    # Lesen. Ohne frische Admin-Anmeldung meldet `herabstufen` das sichtbar.
    if r.get("ok") and rechte.eigene_app()[0]:
        r["rechte"] = await rechte.herabstufen()
    return JSONResponse(r)


# ── Rechte der App ───────────────────────────────────────────────────────────

@router.get("/api/setup/rechte")
async def api_setup_rechte(user: str = Depends(_require_admin)):
    return JSONResponse({"ok": True, **rechte.zustand()})


@router.post("/api/setup/rechte/messen")
async def api_setup_rechte_messen(user: str = Depends(_require_admin)):
    m = await asyncio.to_thread(rechte.messen)
    return JSONResponse({"ok": m["stufe"] in ("admin", "lesen"), **m})


@router.post("/api/setup/rechte/herabstufen")
async def api_setup_rechte_herabstufen(user: str = Depends(_require_admin)):
    lauf = await rechte.herabstufen()
    log.info("Herabstufen durch %s: %s", user, lauf.get("text"))
    return JSONResponse({**lauf, "anmelden": not lauf["ok"] and rechte.admin_token() is None})


@router.post("/api/auth-cert/erneuern")
async def api_auth_cert_erneuern(user: str = Depends(_require_admin)):
    r = await asyncio.to_thread(auth_cert.erneuern, True)
    log.info("Auth-Zertifikat erneuern durch %s: %s", user, r.get("text"))
    return JSONResponse(r)


# ── Schritt 6: Abschluss ─────────────────────────────────────────────────────

@router.post("/api/setup/mark-complete")
async def api_setup_complete(user: str = Depends(_require_admin)):
    # Jede Instanz hat ein TLS-Zertifikat: Ohne bleibt Port 587 zu und Geräte liefern unverschlüsselt ein.
    tls = tls_cert.info() or {}
    if not tls.get("vorhanden") or tls.get("fehler"):
        return JSONResponse({"ok": False, "error": "Erst ein TLS-Zertifikat einrichten (Schritt 2). Ohne Zertifikat "
                             "bleibt Port 587 zu und Geräte liefern ohne Verschlüsselung ein."}, status_code=409)
    settings_store.update({"SETUP_COMPLETE": True})
    log.info("Einrichtung durch %s abgeschlossen", user)
    return JSONResponse({"ok": True})


@router.post("/api/setup/reopen")
async def api_setup_reopen(user: str = Depends(_require_admin)):
    settings_store.update({"SETUP_COMPLETE": False})
    return JSONResponse({"ok": True})
