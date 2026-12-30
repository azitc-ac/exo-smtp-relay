"""Routen der automatischen Sicherung (relay_sicherung). Nie Kennwort oder Zugang in einer Antwort."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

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
