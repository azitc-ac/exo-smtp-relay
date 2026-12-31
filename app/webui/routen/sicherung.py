"""Routen der automatischen Sicherung (relay_sicherung). Nie Kennwort oder Zugang in einer Antwort."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

import azure_sicherung
import relay_sicherung
import sicherung
import sicherung_ziele

from webui.deps import _require_admin

router = APIRouter()
FELDER = ("ziel", "ordner", "uhrzeit", "kennwort")


async def _tun(arbeit, *a):
    try:
        return await asyncio.to_thread(arbeit, *a)
    except (sicherung.SicherungFehler, sicherung_ziele.Zielfehler) as exc:
        raise HTTPException(400, str(exc)) from exc


async def _stand() -> dict:
    return {"ok": True, **await asyncio.to_thread(relay_sicherung.stand)}


@router.get("/api/sicherung/stand")
async def api_sicherung_stand(user: str = Depends(_require_admin)):
    return await _stand()


@router.post("/api/sicherung/verbinden")
async def api_sicherung_verbinden(request: Request, user: str = Depends(_require_admin)):
    art = str((await request.json()).get("ziel") or "")
    if art not in sicherung_ziele.ANBIETER:
        raise HTTPException(400, "Dieses Ziel braucht keine Anmeldung.")
    adresse, pruefwert = sicherung_ziele.anmeldung_beginnen(art)
    relay_sicherung.speichern({**await _tun(relay_sicherung.laden), "offen": {"ziel": art, "pruefwert": pruefwert}})
    return {"ok": True, "adresse": adresse}


@router.post("/api/sicherung/verbunden")
async def api_sicherung_verbunden(request: Request, user: str = Depends(_require_admin)):
    eingabe = str((await request.json()).get("eingabe") or "")
    d = await _tun(relay_sicherung.laden)
    offen = d.pop("offen", None) or {}
    if not offen:
        raise HTTPException(400, "Klick zuerst auf „Verbinden“.")
    zugang = await _tun(sicherung_ziele.anmeldung_abschliessen, offen["ziel"], eingabe, offen["pruefwert"])
    relay_sicherung.speichern({**d, "ziel": offen["ziel"], "zugang": zugang,
                               "bekannt": [] if d.get("ziel") != offen["ziel"] else d.get("bekannt") or []})
    return {"ok": True}


@router.post("/api/sicherung/einschalten")
async def api_sicherung_einschalten(request: Request, user: str = Depends(_require_admin)):
    roh = await request.json()
    await _tun(sicherung.einschalten, relay_sicherung.anwendung(), {k: str(roh[k]) for k in FELDER if str(roh.get(k) or "").strip()})
    return await _stand()


@router.post("/api/sicherung/ausschalten")
async def api_sicherung_ausschalten(user: str = Depends(_require_admin)):
    await _tun(sicherung.ausschalten, relay_sicherung.anwendung())
    return await _stand()


@router.post("/api/sicherung/jetzt")
async def api_sicherung_jetzt(user: str = Depends(_require_admin)):
    await _tun(sicherung.sichern, relay_sicherung.anwendung())
    return await _stand()


@router.post("/api/sicherung/probe")
async def api_sicherung_probe(request: Request, user: str = Depends(_require_admin)):
    e = await _tun(sicherung.probe, relay_sicherung.anwendung(), str((await request.json()).get("kennwort") or ""), relay_sicherung.pruefen)
    return {"ok": True, "name": e["name"]}


# ── Azure: einrichten (azure_sicherung). Der Zustand bekommt Angaben und Zertifikat, die Antwort nie. ──

def _azure_frei(user: str = Depends(_require_admin)) -> None:
    """Azure ausgeblendet (sicherung_ziele.AZURE_FREI): Die Einrichtung gibt es nicht. Erst die Anmeldung, dann 404."""
    if not sicherung_ziele.AZURE_FREI:
        raise HTTPException(404, "Not Found")


async def _azure(arbeit, *a):
    try:
        return await asyncio.to_thread(arbeit, *a)
    except azure_sicherung.Fehler as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/sicherung/azure/anmelden", dependencies=[Depends(_azure_frei)])
async def api_sicherung_azure_anmelden(user: str = Depends(_require_admin)):
    return {"ok": True, "adresse": azure_sicherung.anmeldung_starten()}


@router.post("/api/sicherung/azure/einloesen", dependencies=[Depends(_azure_frei)])
async def api_sicherung_azure_einloesen(request: Request, user: str = Depends(_require_admin)):
    vorgang = await _azure(azure_sicherung.rueckadresse_einloesen, str((await request.json()).get("url") or ""))
    return {"ok": True, "vorgang": vorgang, **await _azure(azure_sicherung.auswahl, vorgang)}


@router.post("/api/sicherung/azure/anlegen", dependencies=[Depends(_azure_frei)])
async def api_sicherung_azure_anlegen(request: Request, user: str = Depends(_require_admin)):
    roh = await request.json()
    angaben = {k: str(roh.get(k) or "").strip() for k in ("abo", "gruppe", "region", "konto", "tage")}
    try:
        angaben["tage"] = int(angaben["tage"] or azure_sicherung.TAGE_VORGABE)
    except ValueError as exc:
        raise HTTPException(400, "Gib die Aufbewahrung in Tagen an.") from exc
    gespeichert = (await _tun(relay_sicherung.laden)).get("azure") or {}
    if angaben["konto"] != gespeichert.get("konto"):                  # das eigene Konto erneut einrichten geht immer
        frei, warum = await _azure(azure_sicherung.name_frei, str(roh.get("vorgang") or ""), angaben["abo"], angaben["konto"])
        if not frei:
            raise HTTPException(400, warum)

    def fertig(neu: dict) -> None:
        d = relay_sicherung.laden()
        relay_sicherung.speichern({**d, "ziel": "azure", "azure": neu, "bekannt": []})
    st = await _azure(azure_sicherung.anlegen_starten, str(roh.get("vorgang") or ""), angaben, gespeichert, fertig)
    return {"ok": True, **st}


@router.get("/api/sicherung/azure/stand", dependencies=[Depends(_azure_frei)])
async def api_sicherung_azure_stand(vorgang: str = "", user: str = Depends(_require_admin)):
    return {"ok": True, **azure_sicherung.anlegen_stand(vorgang)}


@router.post("/api/sicherung/azure/rechte", dependencies=[Depends(_azure_frei)])
async def api_sicherung_azure_rechte(user: str = Depends(_require_admin)):
    angaben = (await _tun(relay_sicherung.laden)).get("azure") or {}
    if not angaben:
        raise HTTPException(400, "Azure ist noch nicht eingerichtet.")
    erg = await asyncio.to_thread(azure_sicherung.rechte_belegen, angaben, frist=0)
    ok, text = azure_sicherung.rechte_text(erg)
    return {"ok": True, "passt": ok, "text": text}
