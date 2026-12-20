"""Docker-Update per Knopf — die Seite der Oberfläche im Dateiprotokoll mit dem Host-Dienst.

Der Container tauscht sich nicht selbst aus. Ein kleiner Dienst auf dem Host
(linux/docker-update/) wartet auf einen Auftrag in `data/`, holt das neue Abbild
nach seinem SIGNIERTEN Digest und startet neu. Verständigt wird nur über drei Dateien —
dieselben Namen und Felder wie im EXO Signature Gateway:

  data/.update-trigger    Auftrag (JSON): requested_by, requested_at (ISO, UTC),
                          current_version, channel, optional target_version.
                          Modus 644: Der Dienst liest ihn als anderer Benutzer.
  data/.update-status     Stand (JSON) vom Dienst: state = idle | running | success | error,
                          dazu log, version_before, version_after, finished, rolled_back.
                          Fehlt oder unlesbar → {"state": "idle"}.
  data/.update-heartbeat  Lebenszeichen des Dienstes; gezählt wird die mtime, nicht der Inhalt.
                          Jünger als HEARTBEAT_MAX_AGE_S → Dienst bereit.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

TRIGGER = ".update-trigger"
STATUS = ".update-status"
HEARTBEAT = ".update-heartbeat"
HEARTBEAT_MAX_AGE_S = 300
HELFER_MARKE = ".update-helfer"    # schreibt der Host-Dienst mit jedem Lebenszeichen: seine Stufe (Ganzzahl)
HELFER_STUFE_MIN = 2               # Stufe, die diese Fassung vom Host-Dienst verlangt (1 = Fassungen vor dem Marker)
TRIGGER_MODUS = 0o644


class AuftragAbgelehnt(RuntimeError):
    """Ein Auftrag wird nicht angenommen — der Text ist für die Oberfläche."""


def _jetzt() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def status_lesen(daten: Path) -> dict:
    """Stand des Dienstes; ohne lesbare Datei {"state": "idle"}."""
    try:
        d = json.loads((Path(daten) / STATUS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "idle"}
    return d if isinstance(d, dict) and d.get("state") else {"state": "idle"}


def herzschlag_alter(daten: Path) -> float | None:
    """Sekunden seit dem letzten Lebenszeichen, None ohne Datei."""
    try:
        return max(0.0, time.time() - (Path(daten) / HEARTBEAT).stat().st_mtime)
    except OSError:
        return None


def herzschlag_frisch(daten: Path) -> bool:
    alter = herzschlag_alter(daten)
    return alter is not None and alter < HEARTBEAT_MAX_AGE_S


def helfer_stufe(daten: Path) -> int | None:
    """Stufe des Host-Dienstes aus seiner Markerdatei; None ohne Datei oder bei unlesbarem Inhalt."""
    try:
        return int((Path(daten) / HELFER_MARKE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def helfer_veraltet(daten: Path) -> bool:
    """Lebt ein Host-Dienst (frisches Lebenszeichen), der älter ist, als diese Fassung ihn braucht? Ein Dienst ohne
    Markerdatei (alle Fassungen davor) zählt als veraltet. Ohne lebenden Dienst — Neuinstallation, noch nicht
    eingerichtet — gibt es nichts zu bewerten (dafür gilt der Hinweis „Update-Dienst läuft nicht“)."""
    if not herzschlag_frisch(daten):
        return False
    stufe = helfer_stufe(daten)
    return stufe is None or stufe < HELFER_STUFE_MIN


def laeuft(daten: Path) -> bool:
    """Läuft ein Update? Ein „running“, dessen Dienst kein Lebenszeichen mehr gibt, zählt nicht —
    der Dienst räumt es beim nächsten Start selbst weg (abgestürzter Lauf)."""
    return status_lesen(daten).get("state") == "running" and herzschlag_frisch(daten)


def haengt(daten: Path) -> bool:
    """„running“ ohne frisches Lebenszeichen: Der Dienst ist mitten im Lauf verstummt."""
    return status_lesen(daten).get("state") == "running" and not herzschlag_frisch(daten)


def auftrag_schreiben(daten: Path, *, angefordert_von: str, aktuell: str, kanal: str,
                      zielversion: str = "") -> dict:
    """Auftrag für den Host-Dienst ablegen. Wirft AuftragAbgelehnt, wenn schon einer läuft oder
    der Dienst nicht da ist. → der geschriebene Auftrag."""
    daten = Path(daten)
    if not herzschlag_frisch(daten):
        raise AuftragAbgelehnt("Der Update-Dienst auf dem Host antwortet nicht.")
    if laeuft(daten) or (daten / TRIGGER).exists():
        raise AuftragAbgelehnt("Eine Aktualisierung läuft bereits.")
    auftrag = {"requested_by": angefordert_von, "requested_at": _jetzt(),
               "current_version": aktuell, "channel": kanal}
    if zielversion:
        auftrag["target_version"] = zielversion
    tmp = daten / (TRIGGER + ".tmp")
    tmp.write_text(json.dumps(auftrag), encoding="utf-8")
    os.chmod(tmp, TRIGGER_MODUS)
    os.replace(tmp, daten / TRIGGER)
    return auftrag
