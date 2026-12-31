"""Automatische Sicherung des Relays: Anschluss von sicherung.py an Backup, Planer und Störungsmeldung.

Zustand, Kennwort und Zugang liegen in der verschlüsselten Geheimablage (geheimspeicher) und damit in keinem Backup.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import secrets
import tempfile
from pathlib import Path

import backup_manager
import config
import geheimspeicher
import secure_io
import settings_store
import sicherung
import sicherung_ziele
import tls_vertrauen

log = logging.getLogger("relay_sicherung")
NAME = "automatische-sicherung"
sicherung_ziele.tls_pruefung = tls_vertrauen.client_kontext
ORT = "Update & Backup → Backup → Automatische Sicherung"


def _geraet() -> str:
    """Name in den Dateinamen am Ziel. Zwei Relays dürfen dieselbe Ablage nutzen, ohne einander aufzuräumen."""
    kurz = re.sub(r"[^a-z0-9]+", "-", (settings_store.get("PUBLIC_HOSTNAME") or "").lower()).strip("-")[:28]
    return "relay-" + (kurz + "-" if kurz else "") + secrets.token_hex(2)


def laden() -> dict:
    try:
        d = json.loads(geheimspeicher.lesen(NAME) or "{}")
    except Exception as exc:                               # noqa: BLE001 — Schlüssel fehlt, Datei beschädigt
        raise sicherung.SicherungFehler("Die Einstellungen der Sicherung sind nicht lesbar. Richte sie neu ein.") from exc
    return {"uhrzeit": "02:30", **d, "geraet": d.get("geraet") or _geraet()}


def speichern(d: dict) -> None:
    geheimspeicher.schreiben(NAME, json.dumps(d))


def eingerichtet() -> bool:
    try:
        return bool(laden().get("ziel"))
    except sicherung.SicherungFehler:
        return True                                        # nicht lesbar ist eine Störung, kein „aus“


def _arbeit() -> Path:
    ordner = Path(tempfile.gettempdir()) / "relay-sicherung"
    ordner.mkdir(mode=0o700, exist_ok=True)
    return ordner


def _erstellen() -> Path:
    return secure_io.write_secret_bytes(_arbeit() / "relay.zip", backup_manager.create_backup()[0])


def anwendung() -> sicherung.Anwendung:
    return sicherung.Anwendung("EXO SMTP Relay", Path(config.DATA_DIR), _arbeit(), _erstellen, laden, speichern,
                               lambda: settings_store.get("LOG_TIMEZONE") or "Europe/Berlin")


def ziele_frei() -> bool:
    import sicherung_ziele
    return sicherung_ziele.AZURE_FREI


def azure_erneuern(heute: _dt.date | None = None) -> None:
    """Einmal am Tag: Zertifikat der Sicherungs-App rechtzeitig erneuern (azure_sicherung.erneuern). Scheitert es, steht der
    Fehler im Zustand und in `stoerung()`; der nächste Versuch kommt am nächsten Tag."""
    import azure_sicherung
    heute = heute or _dt.date.today()
    d = laden()
    a = d.get("azure") or {}
    if not ziele_frei() or d.get("ziel") != "azure" or not a or a.get("geprueft") == heute.isoformat():
        return
    try:
        neu = azure_sicherung.erneuern(a, heute) or dict(a)
        neu.pop("erneuern_fehler", None)
    except Exception as exc:                               # noqa: BLE001
        log.error("Azure-Sicherung: Zertifikat der App nicht erneuert: %s", exc)
        neu = {**a, "erneuern_fehler": str(exc)[:300]}
    neu["geprueft"] = heute.isoformat()
    speichern({**laden(), "azure": neu})


def takt() -> None:
    """Aufruf des Planers alle 30 Sekunden; meist ist nichts fällig."""
    if not eingerichtet():
        return
    try:
        azure_erneuern()
    except Exception as exc:                               # noqa: BLE001
        log.error("Azure-Sicherung: %s", exc)
    ergebnis = sicherung.lauf(anwendung())
    if ergebnis != "nicht fällig":
        log.info("Automatische Sicherung: %s", ergebnis)


def stand() -> dict:
    try:
        return sicherung.stand(anwendung())
    except sicherung.SicherungFehler as exc:
        return {"lage": "gescheitert", "ein": True, "ziel": "", "ordner": "", "geraet": "", "uhrzeit": "02:30", "kennwort_da": False,
                "verbunden": False, "letzte": {}, "fehler": {"text": str(exc), "neu_verbinden": True}, "verschwunden": {},
                "tage": sicherung.TAGE, "monate": sicherung.MONATE}


def stoerung() -> tuple[str, str] | None:
    """(Titel, Text), wenn der Administrator etwas tun muss, sonst None."""
    if not eingerichtet():
        return None
    s = stand()
    weg = s["verschwunden"].get("namen") or []
    if weg:
        return ("Sicherungen am Ziel fehlen", f"Am Ziel {'fehlt eine Sicherung' if len(weg) == 1 else f'fehlen {len(weg)} Sicherungen'}, "
                "die das Relay nicht selbst gelöscht hat. Sieh dort nach, wer sie entfernt hat.")
    a = (laden().get("azure") or {}) if s.get("ziel") == "azure" and ziele_frei() else {}
    if s["ein"] and a.get("bis") and _dt.date.fromisoformat(a["bis"]) - _dt.date.today() < _dt.timedelta(days=14):
        return ("Zertifikat der Sicherungs-App läuft ab",
                f"Das Zertifikat der Sicherungs-App in Azure läuft am {_dt.date.fromisoformat(a['bis']):%d.%m.%Y} ab und ließ sich nicht "
                f"erneuern ({a.get('erneuern_fehler') or 'ohne Angabe'}). Richte Azure unter {ORT} neu ein.")
    if s["ein"] and s["lage"] not in ("ok", "aus"):
        return ("Automatische Sicherung gescheitert", (s["fehler"].get("text") or "Die letzte geprüfte Sicherung ist älter als zwei Tage."))
    return None


def auspacken(daten: bytes, kennwort: str) -> bytes:
    """Datei der automatischen Sicherung → ZIP. Alles andere kommt unverändert zurück."""
    if not daten.startswith(sicherung.MAGIE):
        return daten
    if not kennwort:
        raise backup_manager.PasswortFehler("Diese Sicherung ist verschlüsselt. Gib ihr Kennwort ein.")
    with tempfile.TemporaryDirectory(dir=_arbeit()) as ordner:
        geheim, klar = Path(ordner) / "geheim", Path(ordner) / "klar"
        geheim.write_bytes(daten)
        try:
            sicherung.entschluesseln(geheim, klar, kennwort)
        except sicherung.SicherungFehler as exc:
            raise backup_manager.PasswortFehler(str(exc)) from exc
        return klar.read_bytes()


def pruefen(pfad: Path) -> list[str]:
    return backup_manager.validate_backup(pfad.read_bytes())
