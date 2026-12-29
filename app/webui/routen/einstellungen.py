"""Einstellungen: Rückweg, Tenant, Adressquelle, Zertifikate, Connector.

Alle Schreibwege gehen über `settings_store.nur_bekannte()`: Unbekanntes und
Festes (`REINJECT_MODE`) wird gemeldet, nicht still geschluckt.
"""
from __future__ import annotations

import asyncio
import sys

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response

import annahme
import auth_cert
import config
import erneuerung
import exo_mailboxes
import exo_quelle
import exo_setup
import settings_store
import smarthost
import speicher
import stoermeldung
import testmail
import le_certbot
import tls_acme_dns
import tls_cert

from webui.deps import templates, log, _gateway_name, _require_admin

router = APIRouter()


@router.get("/einstellungen", response_class=HTMLResponse)
async def einstellungen_page(request: Request, user: str = Depends(_require_admin)):
    return templates.TemplateResponse(
        request=request, name="einstellungen.html",
        context={"active": "einstellungen", "gateway_name": _gateway_name(),
                 "s": settings_store.public_view(),
                 "tls": tls_cert.info(), "auth": auth_cert.info(),
                 "le": _le_zustand(),
                 "exo": exo_mailboxes.zustand(),
                 "pwsh": config.PWSH, "data_dir": config.DATA_DIR,
                 "smtp_port": config.SMTP_PORT, "tm": testmail.zustand(), "annahme": annahme.stand(),
                 "direkt": _direkt_zustand(), "exo_an": exo_quelle.zustand(),
                 "anbindung": _anbindung(), "speicher": speicher.stand(), "stoer": stoermeldung.stand(),
                 "umstellung": smarthost.modus() == "umstellung",
                 "altwerte_gesichert": smarthost.altwerte_gesichert()})


def _anbindung() -> dict:
    """Statuszeilen „App-Anmeldung“ und „Connector“: was gespeichert ist, ohne Abfrage bei Exchange."""
    return {"app": _app_stand(), "connector": _connector_stand()}


def _app_stand() -> dict:
    import rechte
    cert, z, abruf = auth_cert.info(), rechte.zustand(), exo_mailboxes.zustand()
    if not settings_store.get("CLIENT_ID"):
        return {"zustand": "warnung", "text": "Noch keine App eingerichtet. Ohne sie gibt es keine Postfachliste aus Exchange Online."}
    if not cert.get("vorhanden") or cert.get("fehler"):
        return {"zustand": "fehler", "text": "App eingetragen, aber das Auth-Zertifikat "
                + ("ist nicht lesbar." if cert.get("fehler") else "fehlt.")}
    offen = not z["herabgestuft"] and bool(settings_store.get("EXO_CONNECTOR_CREATED"))
    if not z["eigene_app"]:
        text, offen = "App von Hand eingetragen", False
    elif z["herabgestuft"]:
        text = "App eingerichtet, nur Leserechte"
    else:
        text = "App eingerichtet, " + ("noch " if offen else "") + "mit der Rolle Exchange-Administrator"
    text += " · Auth-Zertifikat gültig bis " + erneuerung.datum(cert.get("not_after"))
    if abruf["letzter_fehler"]:
        return {"zustand": "warnung", "text": text + " · Der letzte Abruf der Postfachliste ist gescheitert, siehe „Adressquelle“."}
    return {"zustand": "warnung" if offen else "ok", "text": text}


def _connector_stand() -> dict:
    from webui.deps import ortszeit
    if not settings_store.get("EXO_CONNECTOR_CREATED"):
        if smarthost.modus() == "oauth":
            return {"zustand": "aus", "text": "Kein Connector angelegt. Für „Port 587 mit OAuth“ ist keiner nötig."}
        if settings_store.get("CONNECTOR_VON_HAND"):
            return {"zustand": "ok", "text": "Von dir selbst angelegt, laut deiner Angabe in der Einrichtung. Das Relay kann das nicht prüfen."}
        return {"zustand": "warnung", "text": "Noch kein Connector angelegt."}
    lauf = settings_store.get("EXO_CONNECTOR_LAUF") or {}
    text = "Connector angelegt" + (" am " + ortszeit(lauf["zeit"]) if lauf.get("zeit") else "")
    if lauf.get("ips"):
        text += ", erkannt an der IP " + ", ".join(lauf["ips"])
    elif lauf.get("zeit"):
        text += ", erkannt am Zertifikat für " + (lauf.get("hostname") or settings_store.get("PUBLIC_HOSTNAME") or "")
    return {"zustand": "ok", "text": text}


@router.get("/api/einstellungen/schalter")
async def api_einstellungen_schalter(user: str = Depends(_require_admin)):
    """Gespeicherter Stand der Schalter mit Statuszeile (Relay, stündlicher Abruf) — zum
    Neuzeichnen nach dem Speichern. `annahme`: nimmt das Relay Post an, und wenn nicht, warum."""
    return JSONResponse({"ok": True, "annahme": annahme.stand(),
                         "EXO_ABFRAGE_AN": bool(settings_store.get("EXO_ABFRAGE_AN"))})


@router.post("/api/einstellungen")
async def api_einstellungen(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    uebernommen, verworfen = settings_store.nur_bekannte(daten)
    # Ein maskiertes Geheimnis, das unverändert zurückkommt, ist keine Änderung.
    for k in settings_store.SECRET_KEYS:
        if uebernommen.get(k) == settings_store.MASK:
            uebernommen.pop(k)
    if not uebernommen and verworfen:
        return JSONResponse({"ok": False, "error": "Unbekannte Einstellungen: " + ", ".join(verworfen)},
                            status_code=400)
    import aktualisierung
    if "UPDATE_KANAL" in uebernommen and uebernommen["UPDATE_KANAL"] not in aktualisierung.KANAELE:
        return JSONResponse({"ok": False, "error": "Kanal muss Stabil oder Beta sein."}, status_code=400)
    if "UPDATE_PRUEF_STUNDEN" in uebernommen and \
            str(uebernommen["UPDATE_PRUEF_STUNDEN"]) not in {str(h) for h in aktualisierung.INTERVALLE_H}:
        return JSONResponse({"ok": False, "error": "Unzulässiges Prüfintervall."}, status_code=400)
    if "SMTP_ARBEITER" in uebernommen:
        import arbeiter_pool
        try:
            n = int(uebernommen["SMTP_ARBEITER"])
        except (TypeError, ValueError):
            n = 0
        if not arbeiter_pool.GRENZE[0] <= n <= arbeiter_pool.GRENZE[1]:
            return JSONResponse({"ok": False, "error": "Gleichzeitige Übergaben: eine Zahl von %d bis %d."
                                 % arbeiter_pool.GRENZE}, status_code=400)
        uebernommen["SMTP_ARBEITER"] = n
    import smtp_grenzen
    try:
        smtp_grenzen.pruefen(uebernommen)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if "LE_METHODE" in uebernommen and uebernommen["LE_METHODE"] not in ("http01", "dns01"):
        return JSONResponse({"ok": False, "error": "Bitte als Methode HTTP-01 oder DNS-01 wählen."}, status_code=400)
    if "DNS01_PROVIDER" in uebernommen:
        import dns_provider
        if (uebernommen["DNS01_PROVIDER"] or "") not in ("", *dns_provider.PROVIDER):
            return JSONResponse({"ok": False, "error": "Unbekannter DNS-Provider."}, status_code=400)
    import nur_docker
    gesperrt = sorted(k for k in uebernommen if nur_docker.betrifft(k))
    if gesperrt and not nur_docker.aktiv():
        return JSONResponse({"ok": False, "error": nur_docker.MELDUNG + " (" + ", ".join(gesperrt) + ")"},
                            status_code=400)
    if "EXO_SMARTHOST_ANNAHME" in uebernommen:
        return JSONResponse({"ok": False, "error": "Die Annahme von Exchange Online bitte im eigenen Abschnitt "
                             "einstellen (EXO_SMARTHOST_ANNAHME)"}, status_code=400)
    direkt = sorted(k for k in uebernommen if k.startswith("DIREKT_"))
    if direkt:
        # Nur über /api/direkt/einstellungen: dort Hostname-Sperre, Port-25-Test und die
        # Konfiguration für Postfix — hier gingen alle drei verloren.
        return JSONResponse({"ok": False, "error": "Direktversand bitte im eigenen Abschnitt speichern ("
                             + ", ".join(direkt) + ")"}, status_code=400)
    if any(k.startswith("STOERUNG_") for k in uebernommen):
        # Nur über /api/stoermeldung: dort werden Adressen, Mailserver und Kennwort zusammen geprüft.
        return JSONResponse({"ok": False, "error": "Störungen per Mail bitte im eigenen Abschnitt einstellen."}, status_code=400)
    dkim = sorted(k for k in uebernommen if k.startswith("DKIM_"))
    if dkim:
        # Nur über /api/dkim/*: Eine Domäne ohne Schlüsseldatei ließe jede Mail scheitern zu signieren,
        # ein Wechsel ohne Schlüsseldatei stellte auf nichts um.
        return JSONResponse({"ok": False, "error": "DKIM bitte im eigenen Abschnitt verwalten ("
                             + ", ".join(dkim) + ")"}, status_code=400)
    import direktweg
    routing = sorted(k for k in uebernommen if k in direktweg.ROUTING_SCHLUESSEL)
    if routing:
        # Nur über /api/routing/*: dort Prüfung der Ziele und der eigenen Domänen.
        return JSONResponse({"ok": False, "error": "Mail-Routing bitte im eigenen Abschnitt einstellen ("
                             + ", ".join(routing) + ")"}, status_code=400)
    import re
    if (uebernommen.get("EXO_SMARTHOST") or "").strip():
        host = uebernommen["EXO_SMARTHOST"] = uebernommen["EXO_SMARTHOST"].strip()
        if not re.fullmatch(r"(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*", host):
            return JSONResponse({"ok": False, "error": "Smarthost-Adresse: nur der Name ohne http:// und ohne Leerzeichen, zum "
                                 "Beispiel contoso-com.mail.protection.outlook.com"}, status_code=400)
    for k, name in (("EXO_PORT", "Port"), ("SUBMIT_PORT", "Port")):
        if k in uebernommen and str(uebernommen[k]).strip() not in {str(n) for n in range(1, 65536)}:
            return JSONResponse({"ok": False, "error": f"{name}: eine Zahl von 1 bis 65535."}, status_code=400)
    for k, name in (("LOG_RETENTION_DAYS", "Aufbewahrung"), ("AENDERUNGEN_RETENTION_DAYS", "Änderungsprotokoll aufbewahren")):
        if k in uebernommen and str(uebernommen[k]).strip() not in {str(n) for n in range(1, settings_store.FRIST_BIS + 1)}:
            return JSONResponse({"ok": False, "error": f"{name}: eine Zahl von 1 bis {settings_store.FRIST_BIS} Tagen."}, status_code=400)
    if "LOG_TIMEZONE" in uebernommen:
        import zoneinfo
        zone = uebernommen["LOG_TIMEZONE"] = str(uebernommen["LOG_TIMEZONE"] or "").strip()
        try:
            zoneinfo.ZoneInfo(zone)
        except Exception:                                     # noqa: BLE001 (leer, unbekannt, Pfad, Ordner)
            return JSONResponse({"ok": False, "error": f"Unbekannte Zeitzone: {zone[:60] or 'leer'}. Zum Beispiel Europe/Berlin."},
                                status_code=400)
    if "ADRESSEN_ZUSAETZLICH" in uebernommen:
        # Die Seite schickt Text, die Schnittstelle nimmt auch eine Liste: dieselbe Umwandlung wie beim Speichern, dann prüfen.
        uebernommen["ADRESSEN_ZUSAETZLICH"] = settings_store._coerce("ADRESSEN_ZUSAETZLICH", uebernommen["ADRESSEN_ZUSAETZLICH"])
        falsch = [a for a in uebernommen["ADRESSEN_ZUSAETZLICH"] if str(a).strip()
                  and not re.fullmatch(r"[^@\s,;<>]*@[^@\s,;<>]+\.[^@\s,;<>.]+", str(a).strip())]
        if falsch:
            return JSONResponse({"ok": False, "error": f"Keine Adresse: {str(falsch[0])[:80]}. Erwartet wird name@example.com oder "
                                 "@example.com für die ganze Domäne."}, status_code=400)
    if "SMTP_QUELL_NETZE" in uebernommen:
        import smtp_acl
        try:
            uebernommen["SMTP_QUELL_NETZE"] = smtp_acl.normalisieren(uebernommen["SMTP_QUELL_NETZE"])
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if "SMTP_PROXY_QUELLEN" in uebernommen:
        import smtp_proxy
        try:
            uebernommen["SMTP_PROXY_QUELLEN"] = smtp_proxy.normalisieren(uebernommen["SMTP_PROXY_QUELLEN"])
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    settings_store.update(uebernommen)
    direktweg.nach_aenderung(uebernommen)                     # Hostname = HELO des Direktversands
    if "ADRESSEN_ZUSAETZLICH" in uebernommen:
        exo_mailboxes.invalidate()
    if "LOG_RETENTION_DAYS" in uebernommen or "LOG_TIMEZONE" in uebernommen:
        import postfix_protokoll
        postfix_protokoll.tage_schreiben()      # Aufbewahrung und Zeitzone gelten auch für das Postfix-Protokoll
    if "LOG_LEVEL" in uebernommen:
        import log_manager
        import log_stufe
        log_manager.stufe_anwenden()    # wirkt sofort, nicht erst nach dem Neustart
        log_stufe.takt()                # DEBUG gilt nur vorübergehend, ab jetzt läuft die Frist
    log.info("Einstellungen durch %s geändert: %s", user, ", ".join(sorted(uebernommen)))
    return JSONResponse({"ok": True, "verworfen": verworfen})


# ── Störungen per Mail melden (stoermeldung.py) ──────────────────────────────

@router.post("/api/stoermeldung")
async def api_stoermeldung(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    try:
        stoermeldung.speichern(daten if isinstance(daten, dict) else {})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    log.info("Störungen per Mail durch %s gespeichert: an=%s", user, settings_store.get("STOERUNG_AN"))
    return JSONResponse({"ok": True, "stand": stoermeldung.stand()})


@router.post("/api/stoermeldung/test")
async def api_stoermeldung_test(user: str = Depends(_require_admin)):
    return JSONResponse(await asyncio.to_thread(stoermeldung.probe))


# ── Direktversand (nur Docker, direktweg.py) ─────────────────────────────────

def _direkt_zustand() -> dict:
    import direktweg
    return direktweg.zustand()


def _direkt_gesperrt() -> JSONResponse | None:
    import nur_docker
    if not nur_docker.aktiv():
        return JSONResponse({"ok": False, "error": nur_docker.MELDUNG}, status_code=400)
    return None


@router.post("/api/direkt/einstellungen")
async def api_direkt_einstellungen(request: Request, user: str = Depends(_require_admin)):
    """Schalter, Betriebsart, Smarthost und Ausgangsadresse des Direktversands. Einschalten per
    MX verlangt einen bestandenen Port-25-Test, Einschalten überhaupt den Hostnamen des Relays
    (direktweg.speichern) — blockierend, daher im Thread."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    daten = await request.json()
    try:
        await asyncio.to_thread(direktweg.speichern, daten if isinstance(daten, dict) else {})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    e = direktweg.zustand()
    log.info("Direktversand durch %s gespeichert: aktiv=%s modus=%s", user, e.get("aktiv"), e.get("modus"))
    return JSONResponse({"ok": True, "direkt": e})


@router.get("/api/exo-annahme/zustand")
async def api_exo_annahme_zustand(user: str = Depends(_require_admin)):
    import direktweg
    import exo_quelle
    z = exo_quelle.zustand()
    # Dieselbe Messung wie in der Karte Direktversand. Nur hier, nicht in exo_quelle.zustand(): Die Verbindung
    # wartet bis zu 2 s, und zustand() läuft auch beim Aufbau der Seite.
    if z["docker"] and z["aktiv"]:
        z["mta_erreichbar"] = await asyncio.to_thread(direktweg.mta_erreichbar)
    return JSONResponse({"ok": True, **z})


@router.post("/api/exo-annahme")
async def api_exo_annahme(request: Request, user: str = Depends(_require_admin)):
    """Annahme von Post aus Exchange Online ein-/ausschalten (exo_quelle.speichern)."""
    import exo_quelle
    import nur_docker
    daten = await request.json()
    try:
        z = exo_quelle.speichern(bool(daten.get("aktiv")) if isinstance(daten, dict) else False)
    except (ValueError, nur_docker.NurDocker) as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    log.info("Annahme von Exchange Online durch %s: %s", user, "an" if z["aktiv"] else "aus")
    return JSONResponse({"ok": True, **z})


@router.post("/api/direkt/port25-test")
async def api_direkt_port25_test(user: str = Depends(_require_admin)):
    """Ist ausgehender Port 25 offen? Nur Verbindung und Begrüßung, keine Mail."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    return JSONResponse(await asyncio.to_thread(direktweg.port25_test))


@router.post("/api/direkt/ausgang-erkennen")
async def api_direkt_ausgang_erkennen(user: str = Depends(_require_admin)):
    """Öffentliche Ausgangsadresse messen (EHLO an fremde MX, Rückfall Webdienst). Nur ein
    VORSCHLAG: gespeichert wird die Messung, nie DIREKT_AUSSEN_IP."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    return JSONResponse(await asyncio.to_thread(direktweg.ausgang_erkennen))


@router.get("/api/direkt/zustand")
async def api_direkt_zustand(user: str = Depends(_require_admin)):
    """Einstellungen (ohne Passwort), HELO, Sperre — zum Neuzeichnen der Karte, wenn eine andere
    Karte (Hostname) sie ändert."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    return JSONResponse({"ok": True, "direkt": direktweg.zustand()})


@router.get("/api/direkt/status")
async def api_direkt_status(user: str = Depends(_require_admin)):
    """Postfix-Container erreichbar? Was meldet er (Zähler, Warteschlange, letzte Fehler)?"""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    return JSONResponse({"ok": True, **await asyncio.to_thread(direktweg.status)})


@router.get("/api/direkt/dns-pruefung")
async def api_direkt_dns_pruefung(domain: str = "", user: str = Depends(_require_admin)):
    """Was ein Empfänger über die Absenderdomäne sieht: SPF für die Ausgangsadresse, DMARC, PTR
    und ob er zum HELO-Namen passt. Liest nur öffentliches DNS."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    if not domain.strip():
        return JSONResponse({"ok": False, "error": "Bitte eine Absenderdomäne angeben."}, status_code=400)
    import direktweg
    return JSONResponse({"ok": True, **await asyncio.to_thread(direktweg.dns_pruefen, domain.strip())})


# ── DKIM-Schlüssel (nur Docker, direktweg.py) ────────────────────────────────
# Antworten enthalten nur, was ohnehin im DNS steht (Selektor, TXT-Name und -Wert) — nie den
# privaten Schlüssel; ins Protokoll kommen Domäne, Selektor und wer es war.

@router.get("/api/dkim")
async def api_dkim_liste(user: str = Depends(_require_admin)):
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    return JSONResponse({"ok": True, "domaenen": direktweg.dkim_liste()})


@router.post("/api/dkim/erzeugen")
async def api_dkim_erzeugen(request: Request, user: str = Depends(_require_admin)):
    """Domäne hinzufügen und Schlüssel erzeugen; mit `neu` einen vorhandenen ersetzen."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    daten = await request.json()
    daten = daten if isinstance(daten, dict) else {}
    try:
        eintrag = await asyncio.to_thread(direktweg.dkim_erzeugen, str(daten.get("domain") or ""),
                                          str(daten.get("selektor") or ""), bool(daten.get("neu")))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    log.info("DKIM-Schlüssel für %s (Selektor %s) durch %s erzeugt",
             eintrag.get("domain"), eintrag.get("selektor"), user)
    return JSONResponse({"ok": True, "eintrag": eintrag})


@router.post("/api/dkim/umstellen")
async def api_dkim_umstellen(request: Request, user: str = Depends(_require_admin)):
    """Auf den bereitliegenden Schlüssel umstellen — nur, wenn sein Eintrag im DNS steht
    (409 sonst, mit Grund). DNS-Abfrage im Thread."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    daten = await request.json()
    domain = str((daten if isinstance(daten, dict) else {}).get("domain") or "")
    try:
        eintrag = await asyncio.to_thread(direktweg.dkim_umstellen, domain)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=409)
    log.info("DKIM für %s durch %s auf Selektor %s umgestellt", eintrag.get("domain"), user, eintrag.get("selektor"))
    return JSONResponse({"ok": True, "eintrag": eintrag})


@router.post("/api/dkim/verwerfen")
async def api_dkim_verwerfen(request: Request, user: str = Depends(_require_admin)):
    """Bereitliegenden Schlüssel löschen; signiert wird unverändert weiter."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    daten = await request.json()
    domain = str((daten if isinstance(daten, dict) else {}).get("domain") or "")
    weg = direktweg.dkim_verwerfen(domain)
    if weg:
        log.info("DKIM-Wechsel für %s durch %s verworfen", domain, user)
    return JSONResponse({"ok": weg} if weg else {"ok": False, "error": "Für diese Domäne liegt kein neuer Schlüssel bereit."},
                        status_code=200 if weg else 404)


@router.post("/api/dkim/entfernen")
async def api_dkim_entfernen(request: Request, user: str = Depends(_require_admin)):
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    daten = await request.json()
    domain = str((daten if isinstance(daten, dict) else {}).get("domain") or "")
    weg = direktweg.dkim_entfernen(domain)
    if weg:
        log.info("DKIM für %s durch %s entfernt", domain, user)
    return JSONResponse({"ok": weg} if weg else {"ok": False, "error": "Diese Domäne steht nicht in der Liste."},
                        status_code=200 if weg else 404)


@router.get("/api/dkim/pruefen")
async def api_dkim_pruefen(domain: str = "", user: str = Depends(_require_admin)):
    """TXT-Eintrag im öffentlichen DNS gegen den eigenen Schlüssel: passt, fehlt, abweichend."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    return JSONResponse({"ok": True, **await asyncio.to_thread(direktweg.dkim_pruefen, domain)})


# ── Mail-Routing (nur Docker, direktweg.py → routing_kern) ───────────────────

@router.get("/api/routing")
async def api_routing(user: str = Depends(_require_admin)):
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    return JSONResponse({"ok": True, **direktweg.routing_zustand()})


@router.post("/api/routing/extern")
async def api_routing_extern(request: Request, user: str = Depends(_require_admin)):
    """Ziel für Empfänger außerhalb des Tenants: `direkt` oder `exo`."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    daten = await request.json()
    ziel = str((daten if isinstance(daten, dict) else {}).get("ziel") or "")
    try:
        direktweg.extern_route_setzen(ziel)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    log.info("Route für externe Empfänger → %s durch %s gesetzt", ziel.strip().lower(), user)
    return JSONResponse({"ok": True, **direktweg.routing_zustand()})


@router.post("/api/routing/route")
async def api_routing_route(request: Request, user: str = Depends(_require_admin)):
    """Domänenausnahme setzen (`exo`/`direkt`); leeres Ziel entfernt sie."""
    gesperrt = _direkt_gesperrt()
    if gesperrt:
        return gesperrt
    import direktweg
    daten = await request.json()
    daten = daten if isinstance(daten, dict) else {}
    domain, ziel = str(daten.get("domain") or ""), str(daten.get("ziel") or "")
    try:
        await asyncio.to_thread(direktweg.route_setzen, domain, ziel)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    log.info("Domänen-Route %s → %s durch %s gesetzt", domain.strip().lower(),
             ziel.strip().lower() or "—", user)
    return JSONResponse({"ok": True, **direktweg.routing_zustand()})


# ── Adressquelle ─────────────────────────────────────────────────────────────

@router.get("/api/exo/zustand")
async def api_exo_zustand(user: str = Depends(_require_admin)):
    return JSONResponse({"ok": True, **exo_mailboxes.zustand()})


@router.post("/api/exo/abfragen")
async def api_exo_abfragen(user: str = Depends(_require_admin)):
    liste = await asyncio.to_thread(exo_mailboxes.list_mailboxes, True)
    z = exo_mailboxes.zustand()
    return JSONResponse({"ok": bool(liste) and not z["letzter_fehler"], "anzahl": len(liste), **z})


@router.post("/api/exo/modul")
async def api_exo_modul(user: str = Depends(_require_admin)):
    return JSONResponse(await asyncio.to_thread(exo_setup.modul_pruefen))


@router.post("/api/exo/verbindung")
async def api_exo_verbindung(user: str = Depends(_require_admin)):
    return JSONResponse(await asyncio.to_thread(exo_setup.verbindung_testen))


@router.post("/api/exo/connector")
async def api_exo_connector(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    hostname = (daten.get("hostname") or settings_store.get("PUBLIC_HOSTNAME") or "").strip()
    if not hostname:
        return JSONResponse({"ok": False, "output": "Hostname fehlt."}, status_code=400)
    ips = daten.get("sender_ips") or []
    if isinstance(ips, str):
        ips = [t.strip() for t in ips.split(",") if t.strip()]
    r = await asyncio.to_thread(exo_setup.connector_einrichten, hostname, ips, daten.get("ip_entfernen") is True)
    log.info("Inbound-Connector durch %s: %s", user, "ok" if r.get("ok") else "fehlgeschlagen")
    return JSONResponse(r)


@router.get("/api/exo/connector")
async def api_exo_connector_pruefen(user: str = Depends(_require_admin)):
    return JSONResponse(await asyncio.to_thread(exo_setup.connector_pruefen))


@router.post("/api/smarthost/test")
async def api_smarthost_test(user: str = Depends(_require_admin)):
    return JSONResponse(await asyncio.to_thread(smarthost.verbindungstest))


@router.post("/api/testmail")
async def api_testmail(request: Request, user: str = Depends(_require_admin)):
    """Testmail über den eigenen Listener (testmail.py) — derselbe Weg wie Gerätepost."""
    import testmail
    daten = await request.json()
    log.info("Testmail durch %s: %s → %s (Regeln von %s)", user, daten.get("von"), daten.get("an"),
             daten.get("geraet"))
    erg = await asyncio.to_thread(testmail.senden, daten.get("von") or "", daten.get("an") or "",
                                  daten.get("geraet") or "")
    return JSONResponse(erg, status_code=200 if erg.get("ok") or erg.get("zeit") else 400)


def _mit_ortszeit(v: dict) -> dict:
    from webui.deps import ortszeit
    return {**v, "zeit_text": ortszeit(v.get("zeit"))}


@router.get("/api/direkt/zustellungen")
async def api_direkt_zustellungen(n: int = 20, user: str = Depends(_require_admin)):
    """Die jüngsten Zustellversuche des Postfix (zustellprotokoll.py), neueste zuerst."""
    import zustellprotokoll
    eintraege = await asyncio.to_thread(zustellprotokoll.letzte, max(1, min(n, 100)))
    return JSONResponse({"ok": True, "eintraege": [_mit_ortszeit(v) for v in eintraege],
                         "stand": _mit_ortszeit({"zeit": zustellprotokoll.stand()})["zeit_text"]})


@router.get("/api/testmail/zustellung")
async def api_testmail_zustellung(user: str = Depends(_require_admin)):
    """Was der Postfix aus der letzten Testmail gemacht hat (über die Message-ID)."""
    import testmail
    import zustellprotokoll
    lauf = testmail.zustand().get("lauf") or {}
    if not lauf.get("ok") or not str(lauf.get("ziel") or "").startswith("Direktversand"):
        return JSONResponse({"ok": True, "zustand": "kein_direktversand"})
    erg = await asyncio.to_thread(zustellprotokoll.fuer_message_id, lauf.get("mid") or "", lauf.get("zeit") or "")
    if erg.get("versuch"):
        erg["versuch"] = _mit_ortszeit(erg["versuch"])
    erg.pop("versuche", None)
    return JSONResponse({"ok": True, **erg, "stand": _mit_ortszeit({"zeit": zustellprotokoll.stand()})["zeit_text"]})


# ── Auth-Zertifikat (App-Registrierung) ──────────────────────────────────────

@router.post("/api/auth-cert/erzeugen")
async def api_auth_cert_erzeugen(user: str = Depends(_require_admin)):
    info = auth_cert.erzeugen()
    log.info("Auth-Zertifikat durch %s neu erzeugt", user)
    return JSONResponse({"ok": True, **info})


@router.post("/api/auth-cert/import")
async def api_auth_cert_import(user: str = Depends(_require_admin),
                               datei: UploadFile = File(...), passwort: str = Form("")):
    try:
        info = auth_cert.importieren(await datei.read(), passwort)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    log.info("Auth-Zertifikat durch %s importiert", user)
    return JSONResponse({"ok": True, **info})


@router.get("/api/auth-cert/public.cer")
async def api_auth_cert_public(user: str = Depends(_require_admin)):
    der = auth_cert.public_cer()
    if der is None:
        return JSONResponse({"ok": False, "error": "Kein Auth-Zertifikat vorhanden."}, status_code=404)
    return Response(der, media_type="application/pkix-cert",
                    headers={"Content-Disposition": 'attachment; filename="exo-smtp-relay-auth.cer"'})


# ── TLS-Zertifikat des Listeners ─────────────────────────────────────────────

@router.get("/api/tls/stand")
async def api_tls_stand(user: str = Depends(_require_admin)):
    """Liegt ein neueres Zertifikat bereit, als die Oberfläche bedient? Wohin geht es danach?
    (tls_stand; die Seite fragt es beim Laden und nach jeder Ausstellung.)"""
    import startmenue
    import tls_stand
    return JSONResponse({"ok": True, **tls_stand.stand(), "ziel": startmenue.ziel_url()})


@router.post("/api/tls/neustart")
async def api_tls_neustart(user: str = Depends(_require_admin)):
    """Den Dienst neu starten: für ein neues Zertifikat der Oberfläche oder nach dem Wiederherstellen eines Backups.
    `adresse_neu`: Danach liefert die Oberfläche ein anderes Zertifikat aus, erreichbar unter `ziel`.

    Der Prozess beendet sich (Code 3) kurz nach der Antwort; neu starten ihn der Dienst-Wrapper
    (Windows) oder Docker (restart: unless-stopped). Von Hand
    gestartet gibt es niemanden, der das tut — dann nur der Hinweis."""
    import aktualisierung
    import startmenue
    art = aktualisierung.betriebsart()
    if art == "manuell":
        return JSONResponse({"ok": False, "error": "Der Dienst wurde von Hand gestartet — bitte selbst "
                             "beenden und neu starten."}, status_code=409)
    ziel = startmenue.ziel_url()
    import tls_stand
    adresse_neu = bool(tls_stand.stand().get("neustart_noetig"))
    log.warning("Neustart durch %s angefordert%s — danach %s", user, " (neues TLS-Zertifikat)" if adresse_neu else "", ziel)
    import os
    import threading
    threading.Timer(1.0, os._exit, (3,)).start()
    return JSONResponse({"ok": True, "ziel": ziel, "adresse_neu": adresse_neu})


def _umschalten() -> dict | None:
    """{"ziel": …}, wenn die Oberfläche gleich von selbst auf HTTPS neu startet (erstes Zertifikat,
    tls_umschalten) — die Seite wechselt dann dorthin. None: wie bisher Band „Neustart nötig“
    bzw. nichts zu tun (Erneuerung wird ohne Neustart nachgeladen)."""
    import tls_umschalten
    return tls_umschalten.kommt()


@router.post("/api/tls/import")
async def api_tls_import(user: str = Depends(_require_admin), datei: UploadFile = File(...),
                         passwort: str = Form(""), hostname: str = Form(""),
                         uebergehen: str = Form("")):
    try:
        info = tls_cert.install_pfx(await datei.read(), passwort,
                                    expected_host=hostname or settings_store.get("PUBLIC_HOSTNAME") or "",
                                    allow_mismatch=uebergehen in ("1", "true", "on"))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    log.info("TLS-Zertifikat durch %s importiert — SMTP sofort, Weboberfläche nachgeladen oder nach Neustart", user)
    return JSONResponse({"ok": True, "neustart_webui": True, **info, "umschalten": _umschalten()})


# ── Let's Encrypt ────────────────────────────────────────────────────────────
# HTTP-01 über certbot (le_certbot) und DNS-01 von Hand (tls_acme_dns). Beide
# schreiben über tls_cert._schreiben; der Listener lädt das Zertifikat bei der
# nächsten Verbindung, der Rückweg zu Exchange beim nächsten Versand.

# Felder ohne Eingabefeld: Die Einrichtung setzt sie, die Oberfläche zeigt eine Statuszeile
# (_letsencrypt.html). Sie gehen auch nicht in LE_FELDER — „Speichern“ fasst sie nie an.
VON_DER_EINRICHTUNG = {("azure", "zertifikat")}
# Felder, die nur zu einer Anmeldung gehören: (Provider, Feld) → Wert von <provider>.auth.
NUR_BEI_ANMELDUNG = {("azure", "client_secret"): "app"}


def _katalog() -> list[dict]:
    """Provider-Katalog für die Oberfläche: je Provider die Felder mit ihrem
    Einstellungsnamen (dieselbe Bildung wie settings_store und tls_acme_dns)."""
    import dns_provider
    return [{"name": n, "titel": cls.TITEL, "vorbereitet": cls.VORBEREITET,
             "felder": [{"id": tls_acme_dns.feld_schluessel(n, f.schluessel), "titel": f.titel,
                         "geheim": f.geheim, "pflicht": f.pflicht, "hinweis": f.hinweis,
                         "auswahl": list(f.auswahl),
                         "von_einrichtung": (n, f.schluessel) in VON_DER_EINRICHTUNG,
                         "nur_bei_anmeldung": NUR_BEI_ANMELDUNG.get((n, f.schluessel), "")}
                        for f in cls.FELDER]}
            for n, cls in dns_provider.PROVIDER.items()]


def _le_zustand() -> dict:
    import azure_dns_app
    import dns_provider
    import erneuerung
    p = tls_acme_dns.pending() or {}
    z = erneuerung.zustand()
    art, text = erneuerung.anzeige(z)
    return {"erneuerung": {**z, "art": art, "text": text},
            "certbot": le_certbot.verfuegbar(), "verwaltet": le_certbot.verwaltet(),
            "windows": sys.platform == "win32",
            "methode": settings_store.get("LE_METHODE") or settings_store.DEFAULTS["LE_METHODE"],
            "provider": settings_store.get("DNS01_PROVIDER") or "",
            "katalog": _katalog(), "katalog_version": dns_provider.__version__,
            "azure_app": azure_dns_app.zustand(),
            "lauf": settings_store.get("LE_LAUF") or {},
            "lauf_anzeige": le_certbot.lauf_anzeige(settings_store.get("LE_LAUF")),
            "dns01": {k: p.get(k) for k in ("domain", "record_name", "record_value", "staging")}
            if p else None}


@router.get("/api/tls/erneuerung")
async def api_tls_erneuerung(user: str = Depends(_require_admin)):
    """Statuskasten der Erneuerung nach „Speichern“ — dieselbe Entscheidung wie beim Seitenaufbau."""
    import erneuerung
    art, text = erneuerung.anzeige(erneuerung.zustand())
    return JSONResponse({"ok": True, "art": art, "text": text})


def _le_angaben(daten: dict) -> tuple[str, str]:
    domain = (daten.get("domain") or settings_store.get("LE_DOMAIN")
              or settings_store.get("PUBLIC_HOSTNAME") or "").strip().lower()
    email = (daten.get("email") or settings_store.get("LE_EMAIL") or "").strip()
    return domain, email


@router.post("/api/letsencrypt")
async def api_letsencrypt(request: Request, user: str = Depends(_require_admin)):
    """HTTP-01 über certbot — derselbe Weg wie die automatische Erneuerung."""
    domain, email = _le_angaben(await request.json())
    if not domain or not email:
        return JSONResponse({"ok": False, "error": "Domäne und E-Mail sind erforderlich."},
                            status_code=400)
    try:
        namen = tls_acme_dns.namen_aus(domain)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if any(n.startswith("*.") for n in namen) or len(namen) != 1:
        return JSONResponse({"ok": False, "error": "HTTP-01 nur für genau einen Namen ohne Wildcard — "
                                                   "für *.… oder mehrere Namen DNS-01 nehmen."}, status_code=400)
    settings_store.update({"LE_DOMAIN": domain, "LE_EMAIL": email, "LE_METHODE": "http01"})
    ok, info = await asyncio.to_thread(le_certbot.ausstellen, domain, email)
    le_certbot.lauf_vermerken(ok, f"Ausgestellt, gültig bis {info}" if ok else info, "http01")
    if not ok:
        log.error("certbot für %s fehlgeschlagen: %s", domain, info)
        return JSONResponse({"ok": False, "error": info}, status_code=502)
    log.info("Let's-Encrypt-Zertifikat für %s übernommen (gültig bis %s) durch %s", domain, info, user)
    return JSONResponse({"ok": True, "neustart_webui": True, **tls_cert.info(), "umschalten": _umschalten()})


@router.post("/api/tls/dns01/start")
async def api_dns01_start(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    domain, email = _le_angaben(daten)
    if not domain:
        return JSONResponse({"ok": False, "error": "Domäne fehlt."}, status_code=400)
    try:
        namen = tls_acme_dns.namen_aus(domain)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if len(namen) != 1 or namen[0].startswith("*."):
        return JSONResponse({"ok": False, "error": "DNS-01 von Hand nur für genau einen Namen ohne Wildcard — "
                                                   "für *.… oder mehrere Namen einen DNS-Provider wählen."},
                            status_code=400)
    staging = bool(daten.get("staging"))
    if not staging:   # Staging ist eine Probe: ändert weder Methode noch Domain der Erneuerung
        settings_store.update({"LE_DOMAIN": domain, "LE_EMAIL": email, "LE_METHODE": "dns01"})
    try:
        rec = await tls_acme_dns.start(domain, email, staging)
    except Exception as exc:                                  # noqa: BLE001
        log.error("DNS-01 für %s nicht gestartet: %s", domain, exc)
        return JSONResponse({"ok": False, "error": f"DNS-01 konnte nicht gestartet werden: {exc}"},
                            status_code=502)
    log.info("DNS-01-Bestellung für %s durch %s gestartet", domain, user)
    return JSONResponse({"ok": True, **rec})


@router.post("/api/tls/dns01/finish")
async def api_dns01_finish(user: str = Depends(_require_admin)):
    try:
        info = await tls_acme_dns.finish()
    except Exception as exc:                                  # noqa: BLE001
        le_certbot.lauf_vermerken(False, str(exc), "dns01")
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
    le_certbot.lauf_vermerken(True, "Ausgestellt, gültig bis "
                              + (erneuerung.datum(info.get("not_after")) or "?")
                              + (" (Testumgebung)" if info.get("staging") else ""), "dns01")
    if info.get("staging"):
        log.info("DNS-01-Probe (Staging) für %s durch %s: Zertifikat geholt, nicht installiert",
                 ", ".join(info.get("hostnames") or []), user)
        return JSONResponse(_probe_antwort(info))
    log.info("Let's-Encrypt-Zertifikat (DNS-01) für %s durch %s übernommen",
             ", ".join(info.get("hostnames") or []), user)
    return JSONResponse({"ok": True, "neustart_webui": True, **tls_cert.info(), "umschalten": _umschalten()})


def _probe_antwort(info: dict) -> dict:
    """Antwort nach einer Staging-Probe: was geholt wurde, nicht was installiert ist (das
    bisherige Zertifikat bleibt) — kein Neustart. Gleich für DNS-01 von Hand und automatisch."""
    return {"ok": True, "probe": True, "staging": True, "neustart_webui": False,
            "hostnames": info.get("hostnames") or [], "not_after": info.get("not_after") or ""}


@router.post("/api/tls/dns01/verwerfen")
async def api_dns01_verwerfen(user: str = Depends(_require_admin)):
    tls_acme_dns.verwerfen()
    log.info("Offene DNS-01-Bestellung durch %s verworfen", user)
    return JSONResponse({"ok": True})


# ── DNS-01 über eine DNS-API ─────────────────────────────────────────────────
# Ausstellen hier und Erneuern im Zeitplaner gehen durch tls_acme_dns.automatisch
# — mit den GESPEICHERTEN Einstellungen (die Oberfläche speichert vorher).

@router.post("/api/tls/dns01/test")
async def api_dns01_test(request: Request, user: str = Depends(_require_admin)):
    """Nur lesend: Zonen auflisten. Nimmt die Formularwerte (ungespeichert);
    ein maskiertes Geheimnis steht für das gespeicherte. Antwort ohne Geheimnis."""
    import dns_provider
    daten = await request.json()
    name = (daten.get("provider") or "").strip().lower()
    try:
        p = tls_acme_dns.provider_aus_einstellungen(name, daten.get("werte") or {})
        zonen = await asyncio.to_thread(p.zonen)
    except dns_provider.DnsProviderFehler as exc:
        log.warning("DNS-Provider-Test (%s) durch %s: %s", name or "-", user, exc)
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
    log.info("DNS-Provider-Test (%s) durch %s: %d Zone(n)", name, user, len(zonen))
    return JSONResponse({"ok": True, "provider": name, "zonen": zonen})


@router.post("/api/tls/dns01/auto")
async def api_dns01_auto(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    domain, email = _le_angaben(daten)
    try:
        namen = tls_acme_dns.namen_aus(domain)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if not namen:
        return JSONResponse({"ok": False, "error": "Domäne fehlt."}, status_code=400)
    provider = settings_store.get("DNS01_PROVIDER") or ""
    if not provider:
        return JSONResponse({"ok": False, "error": "Kein DNS-Provider gewählt und gespeichert."}, status_code=400)
    staging = bool(daten.get("staging"))
    if not staging:   # Staging ist eine Probe: ändert weder Methode noch Domain der Erneuerung
        settings_store.update({"LE_DOMAIN": domain, "LE_EMAIL": email, "LE_METHODE": "dns01"})
    try:
        info = await tls_acme_dns.automatisch(namen, email, staging)
    except Exception as exc:                                  # noqa: BLE001
        le_certbot.lauf_vermerken(False, str(exc), "dns01", provider)
        log.error("DNS-01 (%s) für %s fehlgeschlagen: %s", provider, ", ".join(namen), exc)
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
    le_certbot.lauf_vermerken(True, "Ausgestellt, gültig bis "
                              + (erneuerung.datum(info.get("not_after")) or "?")
                              + (" (Testumgebung)" if staging else ""), "dns01", provider)
    if staging:
        log.info("DNS-01-Probe (Staging, %s) für %s durch %s: Zertifikat geholt, nicht installiert",
                 provider, ", ".join(namen), user)
        return JSONResponse(_probe_antwort(info))
    log.info("Let's-Encrypt-Zertifikat (DNS-01, %s) für %s durch %s übernommen",
             provider, ", ".join(namen), user)
    return JSONResponse({"ok": True, "neustart_webui": True, **tls_cert.info(), "umschalten": _umschalten()})
