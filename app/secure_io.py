"""Schreiben von Geheimnissen — EINE Umsetzung für alle Schreibstellen.

WARUM DAS EXISTIERT
-------------------
Privatschlüssel (S/MIME, ACME-Konto, auth.pfx), die Konfiguration mit
Kennwörtern und Datenbanken mit personenbezogenen Daten (Zustimmungsbelege,
Mail-Metadaten) brauchen 600, ihre Verzeichnisse 700 — beim ersten Schreiben,
bei jedem späteren Speichern und beim Wiederherstellen aus einer Sicherung.
Ein gemeinsamer Baustein stellt das an jeder Stelle gleich sicher.

ZWEI FALLEN, DIE HIER BEHANDELT WERDEN
--------------------------------------
1. `rename()` übernimmt die Rechte der QUELLdatei. Wer atomar über eine
   Temp-Datei schreibt und danach das Ziel chmodet, verliert die Rechte beim
   nächsten Speichern. Deshalb: chmod auf der TEMP-Datei, vor dem replace.
2. Ein Verzeichnis mit 755 macht 600-Dateien nur halb sicher: der Name, die
   Existenz und die Größe bleiben lesbar, und ein einziger vergessener chmod
   im Verzeichnis liegt offen. Deshalb wird das Elternverzeichnis mitgehärtet.
"""
from __future__ import annotations

import json
import logging
import os
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

FILE_MODE = 0o600      # nur der Dienstbenutzer
DIR_MODE = 0o700

# Dateinamen-Muster, die unter DATA_DIR grundsätzlich als geheim gelten.
# Wird von harden_tree() für Bestandsdaten genutzt und ist die Grundlage der
# Prüfung in tools/driftcheck.py.
SECRET_GLOBS = (
    "*.pem", "*.key", "*.pfx", "*.p12", "*.jks",
    "settings.json", "settings.bak",
    "*.db",                      # Datenbanken der Anwendung
    "orders.json",
    # Weitere anwendungseigene Namen reicht der Aufrufer über `globs` dazu.
    "account_url_*.txt",
    # certbots ACME-Konto-Schlüssel. Certbot legt ihn selbst mit 400 ab; der
    # Eintrag dient dazu, dass sein Verzeichnis mitgehärtet wird.
    "private_key.json",
)


def ensure_dir(path: Path | str, mode: int = DIR_MODE) -> Path:
    """Verzeichnis anlegen und Rechte durchsetzen (auch wenn es schon existierte).

    Zwischenverzeichnisse, die `mkdir(parents=True)` dabei NEU anlegt, werden
    ebenfalls gehärtet — sonst trügen sie die umask (im Container 755), und eine
    600-Datei darin wäre nur halb geschützt. Nur NEU
    entstandene — ein schon vorhandenes Elternverzeichnis (etwa der Einhängepunkt
    des Datenverzeichnisses) gehört dem Betreiber und bleibt unberührt. Härten
    nimmt nur Rechte weg (`_tightened`), nie hinzu.
    """
    p = Path(path)
    neu = []
    cur = p
    while not cur.exists() and cur != cur.parent:
        neu.append(cur)
        cur = cur.parent
    p.mkdir(parents=True, exist_ok=True)
    try:
        if stat.S_IMODE(p.stat().st_mode) != mode:
            p.chmod(mode)
    except OSError as exc:                       # z.B. fremder Eigentümer
        log.warning("secure_io: chmod %o auf %s fehlgeschlagen: %s", mode, p, exc)
    for d in neu[1:]:                            # neu[0] ist p selbst
        try:
            jetzt = stat.S_IMODE(d.stat().st_mode)
            if _tightened(jetzt) != jetzt:
                d.chmod(_tightened(jetzt))
        except OSError as exc:
            log.warning("secure_io: chmod auf %s fehlgeschlagen: %s", d, exc)
    return p


def _atomic_write(path: Path, data: bytes, mode: int) -> Path:
    """Atomar schreiben, Rechte auf der TEMP-Datei setzen (siehe Kopfkommentar)."""
    path = Path(path)
    ensure_dir(path.parent)
    # EINE Temp-Datei je Aufruf: Mit festem Namen („<datei>.tmp“) überschreiben sich zwei gleichzeitige
    # Schreiber (Zeitplaner-Thread und Oberfläche) gegenseitig, und der zweite scheitert, weil der erste
    # die Datei schon umbenannt hat.
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())                 # Inhalt auf dem Datenträger, bevor die Datei den Namen bekommt
        tmp.chmod(mode)                          # ZWINGEND vor replace()
        # Schreiber auf dasselbe Ziel laufen im Prozess nacheinander: Unter Windows scheitert replace()
        # mit „Zugriff verweigert“, wenn ein anderer Thread dieselbe Zieldatei gerade ersetzt.
        with _pfad_sperre(path):
            _ersetzen(tmp, path)
        _verzeichnis_sichern(path.parent)
    except BaseException:
        tmp.unlink(missing_ok=True)              # kein Rest bei einem Fehler
        raise
    return path


_SPERREN: dict[str, threading.Lock] = {}
_SPERREN_LOCK = threading.Lock()
ERSETZEN_PAUSEN_S: tuple[float, ...] = (0.05, 0.1, 0.2, 0.4, 0.8)   # nur Windows, ≈ 1,5 s
_WINDOWS = os.name == "nt"


def _pfad_sperre(path: Path) -> threading.Lock:
    schluessel = os.path.normcase(os.path.abspath(path))
    with _SPERREN_LOCK:
        return _SPERREN.setdefault(schluessel, threading.Lock())


def _ersetzen(tmp: Path, path: Path) -> None:
    """replace(); unter Windows bei PermissionError kurz wiederholen — ein fremder Leser (Virenscanner,
    Suchindex) hält die Zieldatei für einen Augenblick offen."""
    for i, pause in enumerate((0.0,) + ERSETZEN_PAUSEN_S):
        if pause:
            time.sleep(pause)
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if not _WINDOWS or i == len(ERSETZEN_PAUSEN_S):
                raise


def _verzeichnis_sichern(verzeichnis: Path) -> None:
    """Das Umbenennen selbst auf den Datenträger bringen (POSIX). Unter Windows lässt sich ein Verzeichnis nicht
    so öffnen; dort entfällt der Schritt. Ein Fehler hier ist keiner der Datei: sie ist geschrieben."""
    if _WINDOWS:
        return
    try:
        fd = os.open(str(verzeichnis), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_secret_bytes(path: Path | str, data: bytes) -> Path:
    """Privatschlüssel, PFX, Datenbanken — 600, Verzeichnis 700, atomar."""
    return _atomic_write(Path(path), data, FILE_MODE)


def write_public_bytes(path: Path | str, data: bytes) -> Path:
    """Öffentliches (Zertifikat) — 644, atomar über dieselbe eindeutige Temp-Datei wie die Geheimnisse."""
    return _atomic_write(Path(path), data, 0o644)


def write_secret_text(path: Path | str, text: str, encoding: str = "utf-8") -> Path:
    return write_secret_bytes(path, text.encode(encoding))


def write_secret_json(path: Path | str, obj, indent: int = 2) -> Path:
    return write_secret_bytes(
        path, json.dumps(obj, indent=indent, ensure_ascii=False).encode("utf-8"))


def _tightened(current: int) -> int:
    """Nur die Rechte für Gruppe und Andere entfernen, Eigentümer-Bits behalten.

    ZWINGEND so und nicht als absoluter Modus: certbot legt
    `le-config/accounts/.../private_key.json` mit **400** ab. Ein pauschales
    chmod(0o600) würde diese Rechte ERWEITERN. Härten darf nur einschränken —
    sonst verschlechtert die Sicherheitsmaßnahme punktuell die Sicherheit.
    """
    return current & ~0o077


def harden_file(path: Path | str) -> bool:
    """Group/Other-Rechte einer bestehenden Datei entfernen. True, wenn geändert.

    Für `harden_tree()` UND für Dateien, die eine fremde Bibliothek selbst
    anlegt. SQLite legt seine Datenbankdatei mit der umask
    des Prozesses an — im Container 022, also 644. `harden_tree()` räumt das
    auf, läuft aber nur beim Start; eine Datenbank, die zur LAUFZEIT entsteht,
    bliebe bis zum nächsten Neustart für jeden Systembenutzer lesbar. Deshalb
    steht der Aufruf direkt nach jedem `sqlite3.connect`. Die Rechte gehören
    dorthin gesetzt, wo die Datei ENTSTEHT, nicht dorthin, wo man später hinsieht.

    Nur einschränkend (`_tightened`): Ein fester Modus 600 würde certbots
    400er-Datei ERWEITERN.

    Idempotent und leise: Eine fehlende Datei ist kein Fehler (der erste
    `_conn()` ruft vor dem Anlegen), ein fehlgeschlagenes `chmod` (fremder
    Eigentümer, nur lesbar eingehängt) wird protokolliert, nicht geworfen.
    """
    p = Path(path)
    try:
        if not p.is_file():
            return False
        cur = stat.S_IMODE(p.stat().st_mode)
        new = _tightened(cur)
        if new == cur:
            return False
        p.chmod(new)
        return True
    except OSError as exc:
        log.warning("secure_io: chmod auf %s fehlgeschlagen: %s", p, exc)
        return False


def harden_tree(root: Path | str, globs: tuple[str, ...] = SECRET_GLOBS) -> dict:
    """Bestandsdaten nachträglich härten — beim Start aufzurufen.

    Ohne diesen Schritt blieben vorhandene Dateien mit zu offenen Rechten
    (etwa 644) so stehen: neue Schreibvorgänge wären korrekt, die
    vorhandenen Schlüssel aber weiter lesbar. Idempotent und still, wenn nichts
    zu tun ist.
    """
    root = Path(root)
    if not root.is_dir():
        return {"files": 0, "dirs": 0}
    if sys.platform == "win32":
        # NTFS kennt keine Unix-Modi: st_mode meldet immer "offen", chmod aendert nichts. Den Schutz
        # liefern die ACLs auf data\ (install.ps1: nur SYSTEM und Administratoren). Ohne diese
        # Abkuerzung meldete der Dienst bei jedem Start zu offene Rechte, die keine sind.
        return {"files": 0, "dirs": 0}
    changed_files = 0
    # Elternverzeichnis JEDER gefundenen Geheimnisdatei, nicht nur der geänderten.
    # Sonst bliebe ein Ordner mit einem bereits korrekten 600er-Schlüssel auf 755
    # stehen — wir würden Änderungen nachziehen statt die Invariante zu erzwingen.
    secret_dirs: set[Path] = set()
    for pattern in globs:
        for f in root.rglob(pattern):
            if not f.is_file():
                continue
            secret_dirs.add(f.parent)
            if harden_file(f):
                changed_files += 1
                # Nur der Name (relativ zu root), nie der Inhalt: Ohne ihn ist die
                # Sammelwarnung unten nicht nachzuverfolgen — welche Stelle hat die
                # Datei zu offen geschrieben?
                log.info("secure_io: Rechte korrigiert: %s", f.relative_to(root))
    touched_dirs = secret_dirs
    # Elternkette bis (exklusive) root einsammeln: eine 600-Datei in einem
    # 755-Verzeichnis ist nur halb geschützt. `root` selbst bleibt absichtlich
    # unangetastet — es ist der Einhängepunkt des Bind-Mounts, und seine Rechte
    # gehören dem Betreiber, nicht uns.
    to_harden: set[Path] = set()
    for d in touched_dirs:
        cur = d
        while cur != root and root in cur.parents:
            to_harden.add(cur)
            cur = cur.parent
    changed_dirs = 0
    for d in sorted(to_harden):
        try:
            cur = stat.S_IMODE(d.stat().st_mode)
            new = _tightened(cur)
            if new != cur:
                d.chmod(new)
                changed_dirs += 1
                log.info("secure_io: Rechte korrigiert: %s/", d.relative_to(root))
        except OSError as exc:
            log.warning("secure_io: chmod auf %s fehlgeschlagen: %s", d, exc)
    if changed_files or changed_dirs:
        log.warning("secure_io: %d Datei(en) und %d Verzeichnis(se) unter %s auf "
                    "600/700 korrigiert (waren zu offen)",
                    changed_files, changed_dirs, root)
    return {"files": changed_files, "dirs": changed_dirs}


def audit_tree(root: Path | str, globs: tuple[str, ...] = SECRET_GLOBS) -> list[tuple[str, str]]:
    """Nur melden, nicht ändern — für Diagnoseseiten und Tests.
    Liefert [(pfad, "644"), …] für alles, was zu offen ist."""
    root = Path(root)
    out: list[tuple[str, str]] = []
    if not root.is_dir():
        return out
    for pattern in globs:
        for f in root.rglob(pattern):
            try:
                m = stat.S_IMODE(f.stat().st_mode)
            except OSError:
                continue
            if m & 0o077:                        # irgendein Recht für group/other
                out.append((str(f), oct(m)[-3:]))
    return sorted(set(out))


def safe_join(base: Path | str, relative: str) -> Path | None:
    """Zielpfad innerhalb von `base` auflösen — oder None, wenn er ausbricht.

    Für das Auspacken von Archiven (Backup-Wiederherstellung, Zip-Slip).
    `is_relative_to()` vergleicht Pfadbestandteile statt Zeichen. Ein
    Präfixvergleich auf Zeichenketten
        str(target).startswith(str(base.resolve()))
    ließe Geschwisterpfade durch, die zufällig denselben Anfang haben:
        (/app/data / "../data-evil/x").resolve() == /app/data-evil/x
        startswith("/app/data") -> True, obwohl ausserhalb.
    """
    base_r = Path(base).resolve()
    target = (base_r / relative).resolve()
    return target if target.is_relative_to(base_r) else None
