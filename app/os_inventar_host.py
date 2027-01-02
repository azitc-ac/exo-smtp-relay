#!/usr/bin/env python3
"""Inventar des Docker-Hosts schreiben — läuft als root im Update-Dienst, nur lesende, feste Befehle.

    python3 -I os_inventar_host.py <data-Ordner>

Schreibt <data>/.os-inventar.json (Modus 644, enthält keine Geheimnisse): Betriebssystem, Architektur, Kernel,
Docker-Version, installierte Pakete. Die Oberfläche (app/os_inventar.py) liest die Datei und vergleicht sie mit der
Referenz im Release. Mit `--stdout` wird statt der Datei das JSON ausgegeben (für die Referenz-Erzeugung).

Es gibt keinen Weg, Befehle von außen zu übergeben: Die Befehle stehen unten fest, alle nur lesend. Die Simulation
(`apt-get -s`) rechnet gegen die vorhandenen Paketlisten; dieses Skript lädt sie nicht neu, es meldet nur ihr Alter.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import time

FORMAT = 1
BEFEHLE = {
    "pakete": ["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${Package}\t${Version}\n"],
    "kernel": ["uname", "-r"],
    "arch": ["dpkg", "--print-architecture"],
    "docker": ["docker", "version", "--format", "{{.Server.Version}}"],
    "docker_ordner": ["docker", "info", "--format", "{{.DockerRootDir}}"],
    "update_timer": ["systemctl", "is-enabled", "apt-daily-upgrade.timer"],
    "update_periodic": ["apt-config", "dump", "APT::Periodic::Unattended-Upgrade"],
    "apt_sim": ["apt-get", "-s", "-o", "Debug::NoLocking=1", "dist-upgrade"],
    "apt_policy": ["apt-cache", "policy"],
    "docker_policy": ["apt-cache", "policy", "docker-ce", "docker-ce-cli", "containerd.io", "docker-compose-plugin",
                      "docker.io"],
    "origins": ["apt-config", "dump", "Unattended-Upgrade::Origins-Pattern", "Unattended-Upgrade::Allowed-Origins"],
}
LISTEN_ORDNER = "/var/lib/apt/lists"
LAUF_STEMPEL = "/var/lib/apt/periodic/upgrade-stamp"      # apt.systemd.daily nach jedem unattended-upgrade
# Zeitpunkt des letzten erfolgreichen Abrufs der Paketlisten. update-stamp setzt apt.systemd.daily (Debian 12 und 13) nur,
# wenn sein `apt-get update` gelang; ein Abruf von Hand setzt ihn nicht. update-success-stamp kommt von einer
# apt.conf.d-Regel, die Debian nicht ab Werk mitbringt (Ubuntu schon). Genommen wird der jüngere.
ABRUF_STEMPEL = ("/var/lib/apt/periodic/update-stamp", "/var/lib/apt/periodic/update-success-stamp")
LAUF_PROTOKOLL = "/var/log/unattended-upgrades/unattended-upgrades.log"
NEUSTART_DATEI = "/run/reboot-required"          # /var/run ist ein Verweis darauf
NEUSTART_PAKETE = "/run/reboot-required.pkgs"


def _lauf(schluessel: str) -> str:
    try:
        # LC_ALL=C: Ausgewertet werden englische Texte („Installed:“, „Candidate:“, „Inst“). Der Dienst erbt sonst die
        # Sprache des Hosts, und auf einem deutschen Host stünde dort „Installiert:“.
        r = subprocess.run(BEFEHLE[schluessel], capture_output=True, text=True, timeout=60, check=False,
                           env={**os.environ, "LC_ALL": "C", "LANGUAGE": "C"})
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip("\n") if r.returncode == 0 else ""


def os_release() -> dict:
    werte = {}
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            for zeile in f:
                if "=" in zeile:
                    k, v = zeile.rstrip("\n").split("=", 1)
                    werte[k] = v.strip('"')
    except OSError:
        pass
    return {"id": werte.get("ID", ""), "version_id": werte.get("VERSION_ID", ""),
            "codename": werte.get("VERSION_CODENAME", ""), "pretty": werte.get("PRETTY_NAME", "")}


def _prozent(pfad: str):
    try:
        du = shutil.disk_usage(pfad)
    except OSError:
        return None
    return round(du.used / du.total * 100, 1) if du.total else None


def _neustart() -> dict:
    noetig = os.path.exists(NEUSTART_DATEI)
    pakete, seit = [], ""
    if noetig:
        try:
            seit = time.strftime("%Y-%m-%d", time.localtime(os.stat(NEUSTART_DATEI).st_mtime))
        except OSError:
            pass
        try:
            with open(NEUSTART_PAKETE, encoding="utf-8") as f:
                pakete = sorted({z.strip() for z in f if z.strip()})[:20]
        except OSError:
            pass
    return {"noetig": noetig, "pakete": pakete, "seit": seit}


def zusatz(pakete: dict, daten: str) -> dict:
    """Neustart nötig, automatische Sicherheitsupdates, Plattenbelegung — nur lesend."""
    periodic = _lauf("update_periodic")
    wert = periodic.split('"')[1] if periodic.count('"') >= 2 else ""
    platten = []
    for name, pfad in (("data", daten), ("docker", _lauf("docker_ordner"))):
        if pfad and os.path.isdir(pfad):
            p = _prozent(pfad)
            if p is not None:
                platten.append({"name": name, "prozent": p})
    return {"neustart": _neustart(),
            "auto_updates": {"installiert": "unattended-upgrades" in pakete,
                             "timer": _lauf("update_timer") == "enabled",
                             "periodic": wert.isdigit() and int(wert) > 0},
            "platte": platten}


def _zeit(pfad: str) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.stat(pfad).st_mtime))
    except OSError:
        return ""


def _listen_stand() -> str:
    """Jüngste Release-Datei der Paketlisten. Das ist die Änderungszeit auf dem SERVER (apt übernimmt sie), nicht der
    Zeitpunkt des Abrufs: Eine Quelle, die selten etwas veröffentlicht, trägt ein altes Datum, auch wenn sie gestern
    geladen wurde. Der Abruf selbst steht in ABRUF_STEMPEL (listen_abruf)."""
    try:
        namen = [n for n in os.listdir(LISTEN_ORDNER) if n.endswith(("_InRelease", "_Release"))]
    except OSError:
        return ""
    zeiten = [_zeit(os.path.join(LISTEN_ORDNER, n)) for n in namen]
    return max([z for z in zeiten if z], default="")


def _protokoll_ende(zeilen: int = 40) -> list:
    try:
        with open(LAUF_PROTOKOLL, encoding="utf-8", errors="replace") as f:
            return [z.rstrip("\n") for z in f.readlines()[-zeilen:]]
    except OSError:
        return []


def apt_stand() -> dict:
    """Rohangaben für Ist/Soll der Pakete; ausgewertet wird in app/os_inventar.py. Leere Zeichenkette = nicht lesbar."""
    return {"simulation": _lauf("apt_sim"), "policy": _lauf("apt_policy"), "docker_policy": _lauf("docker_policy"),
            "origins": _lauf("origins"), "listen_stand": _listen_stand(), "listen_abruf": max((_zeit(p) for p in ABRUF_STEMPEL), default=""), "letzter_lauf": _zeit(LAUF_STEMPEL),
            "protokoll": _protokoll_ende()}


def inventar(daten: str = "") -> dict:
    pakete = {}
    for zeile in _lauf("pakete").splitlines():
        t = zeile.split("\t")
        if len(t) == 3 and t[0].strip() == "ii" and t[1] and t[2]:
            pakete[t[1]] = t[2]
    return {"format": FORMAT, "erzeugt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "os": os_release(), "arch": _lauf("arch"), "kernel": _lauf("kernel"),
            "docker": _lauf("docker"), "pakete": pakete, "zusatz": zusatz(pakete, daten), "apt": apt_stand()}


def main(argv: list) -> int:
    inv = inventar(argv[1] if len(argv) == 2 and argv[1] != "--stdout" else "")
    if not inv["pakete"] or not inv["kernel"]:
        print("Inventar unvollständig (dpkg-query/uname ohne Ausgabe) — nichts geschrieben", file=sys.stderr)
        return 1
    if argv[1:] == ["--stdout"]:
        print(json.dumps(inv, indent=1, sort_keys=True))
        return 0
    if len(argv) != 2 or not os.path.isdir(argv[1]):
        print("Aufruf: os_inventar_host.py <data-Ordner> | --stdout", file=sys.stderr)
        return 2
    ziel = os.path.join(argv[1], ".os-inventar.json")
    # Der Ordner gehört dem Container, dieses Skript läuft als root: keinem Verweis folgen, Rechte am Deskriptor setzen.
    tmp = f"{ziel}.{secrets.token_hex(8)}"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w", encoding="utf-8") as f:
        json.dump(inv, f)
        f.flush()
        os.fchmod(f.fileno(), 0o644)
        try:
            os.fchown(f.fileno(), 1000, 1000)
        except OSError:
            pass
    os.replace(tmp, ziel)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
