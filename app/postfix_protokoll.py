"""Postfix-Protokoll des Direktversands: lesen und durchsuchen.

Der Postfix-Container schreibt es nach `data/mta/log/postfix.log` (täglich rotiert, Aufbewahrung =
Einstellung „Aufbewahrung (Tage)“, die das Relay als `data/mta/log_tage` ablegt). Außerhalb von Docker
gibt es die Dateien nicht; dann bleibt alles leer."""
from __future__ import annotations

import re
from pathlib import Path

import config
import secure_io
import settings_store

AKTUELL = "postfix.log"
_ROTIERT = re.compile(r"^postfix\.log\.[\w.-]+$")
MAX_ZEILEN = 500
MAX_LESEN = 20 * 1024 * 1024      # je Datei höchstens so viel von hinten lesen


def mta_verzeichnis() -> Path:
    """Gemeinsames Verzeichnis mit dem Postfix-Container (wie direktversand.mta_verzeichnis; dieses Modul
    importiert den Direktversand bewusst nicht — er ist nur in der Docker-Variante zugelassen)."""
    return Path(config.DATA_DIR) / "mta"


def verzeichnis() -> Path:
    return mta_verzeichnis() / "log"


def tage() -> int:
    """Aufbewahrung in Tagen (Einstellung „Aufbewahrung (Tage)“); 0 = Postfix schreibt nicht dauerhaft."""
    try:
        return max(0, int(settings_store.get("LOG_RETENTION_DAYS") or 0))
    except (TypeError, ValueError):
        return 0


def tage_schreiben(ziel: Path | None = None) -> None:
    """Dem Postfix-Container die Aufbewahrung mitteilen (`data/mta/log_tage`, übernimmt er bei der Rotation).
    Ohne `ziel` nur, wenn das Verzeichnis schon da ist (also nicht ausserhalb von Docker)."""
    if ziel is None:
        ziel = mta_verzeichnis()
        if not ziel.is_dir():
            return
    secure_io.write_secret_text(secure_io.ensure_dir(ziel) / "log_tage", f"{tage()}\n")


def dateien() -> list[Path]:
    """Neueste zuerst: aktuelle Datei, dann die rotierten nach Änderungszeit."""
    d = verzeichnis()
    if not d.is_dir():
        return []
    rot = sorted((p for p in d.iterdir() if p.is_file() and _ROTIERT.match(p.name)),
                 key=lambda p: p.stat().st_mtime, reverse=True)
    aktuell = d / AKTUELL
    return ([aktuell] if aktuell.is_file() else []) + rot


def _zeilen(p: Path) -> list[str]:
    try:
        with p.open("rb") as f:
            f.seek(0, 2)
            groesse = f.tell()
            f.seek(max(0, groesse - MAX_LESEN))
            roh = f.read()
    except OSError:
        return []
    return roh.decode("utf-8", "replace").splitlines()


def lesen(suche: str = "", max_zeilen: int = MAX_ZEILEN) -> dict:
    """→ {zeilen, dateien, gekuerzt}: die jüngsten Treffer (älteste zuerst); ohne Suchbegriff das Ende."""
    suche = (suche or "").strip().lower()
    max_zeilen = max(1, min(int(max_zeilen), MAX_ZEILEN))
    liste = dateien()
    treffer: list[str] = []
    for p in liste:                                  # neueste Datei zuerst
        z = _zeilen(p)
        if suche:
            z = [x for x in z if suche in x.lower()]
        treffer = z + treffer
        if len(treffer) >= max_zeilen:
            break
    return {"zeilen": treffer[-max_zeilen:], "dateien": len(liste), "gekuerzt": len(treffer) > max_zeilen}
