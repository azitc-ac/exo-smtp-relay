"""Verschlüsselte Ablage für Geheimnisse, die nie im Klartext auf die Platte, ins Backup oder ins Protokoll gehören
(Refresh-Token der OAuth-Anmeldung, App-Geheimnis, gesicherte Altwerte).

Aufrufer kennen nur `lesen / schreiben / loeschen / namen`. WIE verschlüsselt wird, steht hinter dem `Backend`:
Austauschen genügt (`backend_setzen`), kein Aufrufer ändert sich. Das Standard-Backend legt einen zufälligen
Schlüssel als eigene Datei AUSSERHALB des Datenordners ab (Ordner `schluessel/` neben `data/`, Dateirechte 600; in
Docker ein eigenes Volume). Der verschlüsselte Bestand liegt in `data/geheim/`. Dieses Verzeichnis ist vom Backup
ausgenommen: Ein Backup enthält weder Schlüssel noch Bestand; nach einer Wiederherstellung muss die Anmeldung einmal
neu erfolgen. Fehlt in Docker das Volume für den Schlüssel (ältere Compose-Datei), liegt der Schlüssel notgedrungen
neben dem Bestand in `data/geheim/` — `schluessel_ort()` meldet das, die Oberfläche zeigt einen Hinweis.

Format der Bestandsdatei: `G1` + Nonce (12 Byte) + AES-GCM(JSON {name: wert}) mit fester zusätzlicher Authentifizierung.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Protocol

import config
import secure_io

log = logging.getLogger("relay.geheimspeicher")

UNTERORDNER = "geheim"
BESTAND = "geheim.enc"
SCHLUESSELDATEI = "schluessel" + ".key"
_KOPF = b"G1"
_ZUSATZ = b"relay-geheimspeicher-v1"
_sperre = threading.RLock()


class GeheimFehler(RuntimeError):
    """Der Bestand lässt sich nicht lesen (Schlüssel fehlt oder passt nicht, Datei beschädigt)."""


class Backend(Protocol):
    def verschluesseln(self, klar: bytes) -> bytes: ...
    def entschluesseln(self, blob: bytes) -> bytes: ...


def ordner() -> Path:
    return Path(config.DATA_DIR) / UNTERORDNER


SCHLUESSEL_UNTERORDNER = "schluessel"


def _in_docker() -> bool:
    return Path("/.dockerenv").exists()


def schluessel_ordner() -> Path:
    """Ordner der Schlüsseldatei: `SCHLUESSEL_DIR`, sonst `schluessel/` neben dem Datenordner."""
    festgelegt = os.environ.get("SCHLUESSEL_DIR", "").strip()
    return Path(festgelegt) if festgelegt else Path(config.DATA_DIR).parent / SCHLUESSEL_UNTERORDNER


def schluessel_ort() -> str:
    """`getrennt` (eigener Ordner/Volume), `im-datenordner` (Docker ohne Volume: Notlösung)."""
    ziel = schluessel_ordner()
    if _in_docker() and not os.environ.get("SCHLUESSEL_DIR", "").strip() and not os.path.ismount(ziel):
        return "im-datenordner"
    return "getrennt"


def _schluesselpfad() -> Path:
    basis = ordner() if schluessel_ort() == "im-datenordner" else schluessel_ordner()
    return basis / SCHLUESSELDATEI


class SchluesseldateiBackend:
    """Zufälliger 256-Bit-Schlüssel als Datei außerhalb des Datenordners; entsteht beim ersten Schreiben."""

    def _schluessel(self, anlegen: bool) -> bytes | None:
        pfad = _schluesselpfad()
        if pfad.exists():
            roh = pfad.read_bytes()
            if len(roh) != 32:
                raise GeheimFehler("Die Schlüsseldatei der Geheimablage ist beschädigt.")
            return roh
        if not anlegen:
            return None
        roh = os.urandom(32)
        secure_io.write_secret_bytes(pfad, roh)
        return roh

    def verschluesseln(self, klar: bytes) -> bytes:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = os.urandom(12)
        return _KOPF + nonce + AESGCM(self._schluessel(True)).encrypt(nonce, klar, _ZUSATZ)

    def entschluesseln(self, blob: bytes) -> bytes:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        if not blob.startswith(_KOPF) or len(blob) < len(_KOPF) + 12 + 16:
            raise GeheimFehler("Die Geheimablage hat ein unbekanntes Format.")
        schluessel = self._schluessel(False)
        if schluessel is None:
            raise GeheimFehler("Der Schlüssel der Geheimablage fehlt (Ordner schluessel neben data). "
                               "Die Anmeldung muss einmal neu erfolgen.")
        try:
            return AESGCM(schluessel).decrypt(blob[2:14], blob[14:], _ZUSATZ)
        except InvalidTag as exc:
            raise GeheimFehler("Der Schlüssel passt nicht zur Geheimablage. "
                               "Die Anmeldung muss einmal neu erfolgen.") from exc


_backend: Backend = SchluesseldateiBackend()


def backend_setzen(neu: Backend) -> Backend:
    """Anderes Verfahren einsetzen (z. B. Schlüssel aus Umgebung oder Passphrase); liefert das bisherige zurück."""
    global _backend
    alt, _backend = _backend, neu
    return alt


def _lesen_alle() -> dict:
    pfad = ordner() / BESTAND
    if not pfad.exists():
        return {}
    try:
        return json.loads(_backend.entschluesseln(pfad.read_bytes()).decode("utf-8"))
    except GeheimFehler:
        raise
    except Exception as exc:                                  # noqa: BLE001
        raise GeheimFehler("Die Geheimablage ist beschädigt.") from exc


def _schreiben_alle(daten: dict) -> None:
    blob = _backend.verschluesseln(json.dumps(daten, ensure_ascii=False).encode("utf-8"))
    secure_io.write_secret_bytes(ordner() / BESTAND, blob)


def lesen(name: str) -> str | None:
    with _sperre:
        return _lesen_alle().get(name)


def schreiben(name: str, wert: str) -> None:
    if not name or not isinstance(wert, str):
        raise ValueError("Name und Wert (Text) sind nötig")
    with _sperre:
        daten = _lesen_alle()
        daten[name] = wert
        _schreiben_alle(daten)
    log.info("Geheimablage: %s gespeichert", name)             # nie der Wert


def loeschen(name: str) -> bool:
    with _sperre:
        daten = _lesen_alle()
        if name not in daten:
            return False
        del daten[name]
        _schreiben_alle(daten)
    log.info("Geheimablage: %s gelöscht", name)
    return True


def namen() -> list[str]:
    with _sperre:
        return sorted(_lesen_alle())
