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
    secure_io.write_secret_text(ziel / "zeitzone", f"{zone()}\n")


def zone() -> str:
    """Zeitzone der Oberfläche (`LOG_TIMEZONE`) als Name; ungültig oder leer → UTC. Der Postfix-Container schreibt
    seine Zeilen damit in derselben Ortszeit wie das Protokoll der Anwendung."""
    from zoneinfo import ZoneInfo
    name = str(settings_store.get("LOG_TIMEZONE") or "").strip()
    try:
        ZoneInfo(name)
    except Exception:
        return "UTC"
    return name


def dateien() -> list[Path]:
    """Neueste zuerst: aktuelle Datei, dann die rotierten nach Änderungszeit."""
    d = verzeichnis()
    if not d.is_dir():
        return []
    rot = sorted((p for p in d.iterdir() if p.is_file() and _ROTIERT.match(p.name) and not p.name.endswith(".tmp")),
                 key=lambda p: p.stat().st_mtime, reverse=True)
    aktuell = d / AKTUELL
    return ([aktuell] if aktuell.is_file() else []) + rot


def lesen(suche: str = "", max_zeilen: int = MAX_ZEILEN) -> dict:
    """→ {zeilen, dateien, gekuerzt, unvollstaendig}: die jüngsten Treffer (älteste zuerst); ohne
    Suchbegriff das Ende. `unvollstaendig`: eine Grenze (Menge/Zeit) hat die Suche beendet, ältere Treffer
    können fehlen (postfix_suche)."""
    import postfix_suche
    liste = dateien()
    r = postfix_suche.suchen(liste, suche, max(1, min(int(max_zeilen), MAX_ZEILEN)))
    return {"zeilen": r["zeilen"], "dateien": len(liste), "gekuerzt": r["gekuerzt"],
            "unvollstaendig": r["unvollstaendig"]}
