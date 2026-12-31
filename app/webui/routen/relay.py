"""Schnittstelle des Relays — Geräteliste, Lernmodus, Abweisungen (Seite „Geräte“).

Kein `REINJECT_MODE` (fest `smtp`). Der Zustand der Adressquelle wird mitgeliefert, weil
ein Relay ohne bekannte Adressen jede Einlieferung mit 451 abweist — das soll
man auf der Geräteseite sehen, nicht erst im Protokoll.
"""
from __future__ import annotations

import ipaddress
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse

import aenderungsprotokoll
import config
import exo_mailboxes
import geraete_regeln
import mail_audit
import relay_hosts
import settings_store
import smtp_relay

from webui.deps import templates, log, _require_admin

router = APIRouter()

NICHT_GESCHRIEBEN = "Die Geräteliste ließ sich nicht schreiben. Einzelheiten stehen im Protokoll."
NICHT_ENTFERNT = "Der Eintrag ist nicht mehr vorhanden oder ließ sich nicht entfernen. Lade die Seite neu."


def _zustand() -> dict:
    bis = smtp_relay.lernmodus_bis()
    return {
        "aktiv": bis is not None,
        "bis": bis.strftime("%Y-%m-%dT%H:%M:%SZ") if bis else "",
        "rest_sek": max(0, int((bis - datetime.now(timezone.utc)).total_seconds())) if bis else 0,
        "bereiche": settings_store.get("SMTP_RELAY_LERN_NETZE") or [],
        "extern_vorgabe": bool(settings_store.get("SMTP_RELAY_EXTERN_VORGABE")),
        "max_minuten": smtp_relay.MAX_LERNDAUER_MIN,
        "standard_minuten": smtp_relay.STANDARD_LERNDAUER_MIN,
    }


@router.get("/relay", response_class=HTMLResponse)
async def relay_page(request: Request, user: str = Depends(_require_admin)):
    """SMTP-Relay-Verwaltungsseite: Geräte, Lernmodus, Abweisungen."""
    return templates.TemplateResponse(
        request=request, name="relay.html",
        context={"active": "relay", "aufbewahrung": mail_audit.aufbewahrung_tage(),
                 "hostname": settings_store.get("PUBLIC_HOSTNAME") or "", "smtp_port": config.SMTP_PORT},
    )


@router.get("/api/relay/liste")
async def api_relay_liste(namen: int = 0, tage: int = 30, user: str = Depends(_require_admin)):
    if namen:
        relay_hosts.namen_nachtragen()
    tage = tage if tage in (1, 7, 30, 90) else 30
    return JSONResponse({
        "ok": True,
        "tage": tage,
        "geraete": _mit_regeln(mail_audit.mit_statistik(relay_hosts.liste(), mail_audit.auswertung(tage))),
        "von_ablehnen": bool(settings_store.get(geraete_regeln.SCHALTER)),
        "abgewiesen": relay_hosts.abgewiesene(),
        "fenster": list(relay_hosts.FENSTER),
        "lernmodus": _zustand(),
        "relay_an": bool(settings_store.get("SMTP_RELAY_ENABLED")),
        "adressen_bekannt": len(exo_mailboxes.known_addresses()),
        "smarthost": bool((settings_store.get("EXO_SMARTHOST") or "").strip()
                          or (settings_store.get("EXO_SUBMIT_MODE") == "oauth")),
    })


def _mit_regeln(geraete: list[dict]) -> list[dict]:
    """Listen je Gerät (geraete_regeln) an die Zeilen hängen."""
    regeln = geraete_regeln.alle()
    for g in geraete:
        g["regeln"] = regeln.get(g.get("ip"), {"absender": [], "empfaenger": []})
    return geraete


def _geraet_fuers_protokoll(ip: str) -> dict | None:
    """Was ein Mensch am Gerät einstellt, ohne Zähler und Zeitpunkte aus dem Mailfluss."""
    h = relay_hosts.host(ip)
    if not h:
        return None
    return {**{k: h.get(k) for k in ("dns", "kommentar", "ansprechpartner", "extern", "gesperrt")},
            **{f"nur_{k}": ", ".join(v) for k, v in geraete_regeln.lesen(ip).items()}}


@router.post("/api/relay/geraet")
async def api_relay_geraet(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    ip = (daten.get("ip") or "").strip()
    if not ip:
        return JSONResponse({"ok": False, "error": "Keine Adresse angegeben."}, status_code=400)
    try:
        adresse = ipaddress.ip_address(ip)
        if adresse.is_unspecified or adresse.is_multicast or str(adresse) == "255.255.255.255":
            raise ValueError("kein einzelnes Gerät")
    except ValueError:
        return JSONResponse({"ok": False, "error": f"„{ip}“ ist keine gültige IP-Adresse eines Geräts."},
                            status_code=400)
    felder = {k: daten[k] for k in ("dns", "kommentar", "ansprechpartner", "extern", "gesperrt")
              if k in daten}
    vorher = _geraet_fuers_protokoll(ip)
    neu_angelegt = vorher is None
    if daten.get("neu") and not neu_angelegt:
        name = str((relay_hosts.host(ip) or {}).get("kommentar") or "").strip()
        return JSONResponse({"ok": False, "error": f"{ip} steht schon in der Liste" + (f" („{name}“)." if name else ".")},
                            status_code=409)
    if daten.get("bestehend") and neu_angelegt:
        return JSONResponse({"ok": False, "error": f"{ip} steht nicht mehr in der Liste. Lade die Seite neu."}, status_code=409)
    listen = {k: str(daten[f"nur_{k}"]) for k in ("absender", "empfaenger") if f"nur_{k}" in daten}
    if listen and neu_angelegt:
        return JSONResponse({"ok": False, "error": "Listen erst nach dem Eintragen des Geräts setzen."}, status_code=400)
    if listen:
        # Zuerst die Listen: Sie werden geprüft, und ein Fehler soll nichts halb gespeichert zurücklassen.
        extern = bool(felder["extern"]) if "extern" in felder else bool((relay_hosts.host(ip) or {}).get("extern"))
        fehler = geraete_regeln.speichern(ip, extern=extern, **listen)
        if fehler:
            feld = "absender" if fehler.startswith(geraete_regeln.FELD_ABSENDER) else "empfaenger"
            return JSONResponse({"ok": False, "error": fehler, "feld": feld}, status_code=400)
    if not relay_hosts.speichern(ip, **felder):
        return JSONResponse({"ok": False, "error": NICHT_GESCHRIEBEN}, status_code=500)
    aenderungsprotokoll.werte("SMTP-Relay", "Gerät", {ip: vorher}, {ip: _geraet_fuers_protokoll(ip)})
    relay_hosts.vergiss_abweisung(ip)
    # Nur ein NEU freigegebenes Gerät nimmt seine Adresse in die erlaubten Netze auf — Kommentar
    # oder Sperre eines bestehenden ändern die Netze nicht (der Betreiber kann sie bewusst enger
    # gefasst haben).
    import smtp_acl
    netze_neu = smtp_acl.ergaenzen([ip]) if neu_angelegt and not felder.get("gesperrt") else []
    log.info("SMTP-Relay: Gerät %s durch %s gespeichert (%s)", ip, user,
             ", ".join(felder) or "nur angelegt")
    return JSONResponse({"ok": True, "geraet": relay_hosts.host(ip), "netze_ergaenzt": netze_neu})


@router.post("/api/relay/geraet/loeschen")
async def api_relay_geraet_loeschen(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    ip = (daten.get("ip") or "").strip()
    weg = relay_hosts.entfernen(ip)
    if weg:
        geraete_regeln.entfernen(ip)     # sonst gälten alte Listen für ein neues Gerät mit derselben Adresse
        log.info("SMTP-Relay: Gerät %s durch %s entfernt", ip, user)
    return JSONResponse({"ok": weg} if weg else {"ok": False, "error": NICHT_ENTFERNT})


@router.post("/api/relay/lernmodus")
async def api_relay_lernmodus(request: Request, user: str = Depends(_require_admin)):
    daten = await request.json()
    if not daten.get("start"):
        settings_store.update({"SMTP_RELAY_LERN_BIS": ""})
        log.info("SMTP-Relay: Lernmodus durch %s beendet", user)
        return JSONResponse({"ok": True, "lernmodus": _zustand()})
    bereiche = [str(b).strip() for b in (daten.get("bereiche") or []) if str(b).strip()]
    if not bereiche:
        return JSONResponse({"ok": False, "error": "Bereich erforderlich — bitte ein Netz "
                                                   "oder eine Spanne angeben."}, status_code=400)
    import smtp_acl
    for b in bereiche:
        netze = [ipaddress.ip_network(n) for n in smtp_acl._als_netze(b)]
        if not netze:
            return JSONResponse({"ok": False, "error": f"„{b}“ ist weder ein Netz noch eine Spanne. Erwartet wird zum "
                                 "Beispiel 192.0.2.0/24 oder 198.51.100.10-198.51.100.20."}, status_code=400)
        if any(n.prefixlen < (8 if n.version == 4 else 32) for n in netze):
            return JSONResponse({"ok": False, "error": f"„{b}“ ist zu groß. Gib nur die Netze an, in denen deine Geräte "
                                 "stehen, höchstens so groß wie /8."}, status_code=400)
    try:
        minuten = int(daten.get("minuten", smtp_relay.STANDARD_LERNDAUER_MIN))
    except (TypeError, ValueError):
        minuten = 0
    if not 1 <= minuten <= smtp_relay.MAX_LERNDAUER_MIN:
        return JSONResponse({"ok": False, "error": f"Minuten: eine Zahl von 1 bis {smtp_relay.MAX_LERNDAUER_MIN}."},
                            status_code=400)
    settings_store.update({
        "SMTP_RELAY_LERN_NETZE": bereiche,
        "SMTP_RELAY_EXTERN_VORGABE": bool(daten.get("extern_vorgabe")),
        "SMTP_RELAY_LERN_BIS": (datetime.now(timezone.utc) + timedelta(minutes=minuten)).isoformat(),
    })
    netze_neu = smtp_acl.ergaenzen(bereiche)                  # sonst läuft der Lernmodus am Vorfilter auf
    zustand = _zustand()
    verstanden = len(smtp_relay._lernbereiche())
    log.info("SMTP-Relay: Lernmodus durch %s gestartet, %d Minuten, %d von %d Bereichen verstanden",
             user, minuten, verstanden, len(bereiche))
    return JSONResponse({"ok": True, "lernmodus": zustand,
                         "verstanden": verstanden, "eingetragen": len(bereiche),
                         "netze_ergaenzt": netze_neu})


@router.post("/api/relay/von-ablehnen")
async def api_relay_von_ablehnen(request: Request, user: str = Depends(_require_admin)):
    """Schalter „Fremde Absenderdomäne im Von ablehnen“ (ohne Begleitfeld: speichert sofort)."""
    daten = await request.json()
    an = bool((daten or {}).get("an"))
    settings_store.update({geraete_regeln.SCHALTER: an})      # der Einstellungsspeicher protokolliert alt und neu
    log.info("SMTP-Relay: Fremde Absenderdomäne im Von ablehnen %s durch %s", "an" if an else "aus", user)
    return JSONResponse({"ok": True, "an": an})


@router.post("/api/relay/abweisungen/leeren")
async def api_relay_abweisungen_leeren(user: str = Depends(_require_admin)):
    n = relay_hosts.abweisungen_leeren()
    log.info("SMTP-Relay: %d Abweisungen durch %s geleert", n, user)
    return JSONResponse({"ok": True, "geloescht": n})


# ── Sende-Identitäten (Port 587) ──────────────────────────────────────────────

def _identitaeten_liste() -> list:
    import sende_identitaeten
    liste = sende_identitaeten.liste()
    zuletzt = mail_audit.zuletzt_je_quelle("587:")
    for i in liste:
        quelle = "587:" + (i.get("login") or "")
        i["zuletzt"] = zuletzt.get(quelle, "")
        i["heute"] = mail_audit.anzahl_heute(quelle)
    return liste


@router.get("/api/relay/identitaeten")
async def api_relay_identitaeten(user: str = Depends(_require_admin)):
    import identitaet_postfach
    import tls_cert
    tls = tls_cert.info()
    return JSONResponse({
        "ok": True,
        "identitaeten": _identitaeten_liste(),
        "submission_an": bool(settings_store.get("SUBMISSION_ENABLED")),
        "port": config.SUBMISSION_PORT,
        # Ohne Zertifikat bleibt Port 587 zu; ohne Schreibrechte entsteht kein Postfach (Rechte herabgestuft).
        "zertifikat": bool(tls.get("vorhanden")) and not tls.get("fehler"),
        "rechte_herabgestuft": identitaet_postfach.rechte_herabgestuft(),
    })


@router.get("/api/relay/domaenen")
async def api_relay_domaenen(user: str = Depends(_require_admin)):
    """Die Domänen des Tenants für die Auswahl; Vorauswahl = zuletzt gewählte, sonst die erste, die nicht `onmicrosoft.com` ist."""
    domaenen = sorted(smtp_relay._eigene_domaenen())
    gewaehlt = (settings_store.get("RELAY_IDENT_DEFAULT_DOMAIN") or "").strip().lower()
    if gewaehlt in domaenen:
        standard = gewaehlt
    else:
        eigene = [d for d in domaenen if not d.endswith(".onmicrosoft.com")]
        standard = (eigene or domaenen or [""])[0]
    return JSONResponse({"ok": bool(domaenen), "domaenen": domaenen, "standard": standard,
                         "error": "" if domaenen else "Noch keine Domäne bekannt — erst die Postfachliste abrufen."})


@router.post("/api/relay/identitaet")
async def api_relay_identitaet(request: Request, user: str = Depends(_require_admin)):
    """Sende-Identität anlegen (ohne `id`, samt Postfach in Exchange) oder ändern (mit `id`).
    Ein leeres Feld lässt beim Ändern den gespeicherten Wert unverändert; der Hash geht nie nach außen."""
    import asyncio
    import identitaet_postfach
    import sende_identitaeten
    daten = await request.json()
    id_ = (daten.get("id") or "").strip()
    vorher = {i["id"]: i for i in sende_identitaeten.liste()}
    try:
        if id_:
            ok = sende_identitaeten.aktualisieren(
                id_, name=daten.get("name"), aktiv=daten.get("aktiv"), passwort=(daten.get("passwort") or None),
                extern=daten.get("extern"), kontingent=daten.get("kontingent"),
                tls_erforderlich=daten.get("tls_erforderlich"))
            if not ok:
                return JSONResponse({"ok": False, "error": "Identität nicht gefunden."}, status_code=404)
            log.info("Sende-Identität %s durch %s geändert", id_, user)
            jetzt = {i["id"]: i for i in sende_identitaeten.liste()}
            aenderungsprotokoll.werte("SMTP-Relay", "Sende-Identität", {id_: vorher.get(id_)}, {id_: jetzt.get(id_)})
            if daten.get("passwort"):
                aenderungsprotokoll.merke("SMTP-Relay", "Kennwort der Sende-Identität", id_, alt="x", neu="y", geheim=True)
            return JSONResponse({"ok": True})
        domaene = (daten.get("domaene") or "").strip().lower().lstrip("@")
        if identitaet_postfach.rechte_herabgestuft():
            # Vorher prüfen: Eine Identität ohne Postfach wäre halb angelegt (Login da, Absender gibt es nicht).
            return JSONResponse({"ok": False, "error": identitaet_postfach.HERABGESTUFT_TEXT, "herabgestuft": True},
                                status_code=409)
        rec = sende_identitaeten.anlegen(name=daten.get("name") or "", login=daten.get("login") or "",
                                         passwort=daten.get("passwort") or "", domaene=domaene,
                                         extern=bool(daten.get("extern")),
                                         tls_erforderlich=bool(daten.get("tls_erforderlich", True)))
        log.info("Sende-Identität %s (%s) durch %s angelegt", rec["id"], rec["login"], user)
        if domaene:
            settings_store.update({"RELAY_IDENT_DEFAULT_DOMAIN": domaene})
        postfach = None
        if rec.get("adresse"):
            postfach = await asyncio.to_thread(identitaet_postfach.einrichten, rec["login"], rec["name"], rec["adresse"])
            if postfach.get("ok"):
                exo_mailboxes.invalidate()
        return JSONResponse({"ok": True, "identitaet": rec, "postfach": postfach})
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@router.post("/api/relay/identitaet/postfach")
async def api_relay_identitaet_postfach(request: Request, user: str = Depends(_require_admin)):
    """Postfach und Freigaben einer vorhandenen Identität noch einmal herstellen (wiederholbar)."""
    import asyncio
    import identitaet_postfach
    import sende_identitaeten
    daten = await request.json()
    rec = next((i for i in sende_identitaeten.liste() if i["id"] == (daten.get("id") or "").strip()), None)
    if not rec or not rec.get("adresse"):
        return JSONResponse({"ok": False, "error": "Identität nicht gefunden."}, status_code=404)
    r = await asyncio.to_thread(identitaet_postfach.einrichten, rec["login"], rec["name"], rec["adresse"])
    if r.get("ok"):
        exo_mailboxes.invalidate()
    return JSONResponse(r)


@router.post("/api/relay/identitaet/loeschen")
async def api_relay_identitaet_loeschen(request: Request, user: str = Depends(_require_admin)):
    import sende_identitaeten
    daten = await request.json()
    id_ = (daten.get("id") or "").strip()
    weg = sende_identitaeten.entfernen(id_)
    if weg:
        log.info("Sende-Identität %s durch %s entfernt (das Postfach in Exchange bleibt)", id_, user)
    return JSONResponse({"ok": weg} if weg else {"ok": False, "error": NICHT_ENTFERNT})
