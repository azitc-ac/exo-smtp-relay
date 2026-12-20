#!/usr/bin/env python3
"""Inventar des Docker-Hosts schreiben — läuft als root im Update-Dienst, nur lesende, feste Befehle.

    python3 -I os_inventar_host.py <data-Ordner>

Schreibt <data>/.os-inventar.json (Modus 644, enthält keine Geheimnisse): Betriebssystem, Architektur, Kernel,
Docker-Version, installierte Pakete. Die Oberfläche (app/os_inventar.py) liest die Datei und vergleicht sie mit der
Referenz im Release. Mit `--stdout` wird statt der Datei das JSON ausgegeben (für die Referenz-Erzeugung).

Es gibt keinen Weg, Befehle von außen zu übergeben: Die vier Befehle stehen unten fest.
"""
import json
import os
import subprocess
import sys
import time

FORMAT = 1
BEFEHLE = {
    "pakete": ["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${Package}\t${Version}\n"],
    "kernel": ["uname", "-r"],
    "arch": ["dpkg", "--print-architecture"],
    "docker": ["docker", "version", "--format", "{{.Server.Version}}"],
}


def _lauf(schluessel: str) -> str:
    try:
        r = subprocess.run(BEFEHLE[schluessel], capture_output=True, text=True, timeout=60, check=False)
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


def inventar() -> dict:
    pakete = {}
    for zeile in _lauf("pakete").splitlines():
        t = zeile.split("\t")
        if len(t) == 3 and t[0].strip() == "ii" and t[1] and t[2]:
            pakete[t[1]] = t[2]
    return {"format": FORMAT, "erzeugt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "os": os_release(), "arch": _lauf("arch"), "kernel": _lauf("kernel"),
            "docker": _lauf("docker"), "pakete": pakete}


def main(argv: list) -> int:
    inv = inventar()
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
    tmp = ziel + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(inv, f)
    os.chmod(tmp, 0o644)
    try:
        os.chown(tmp, 1000, 1000)
    except OSError:
        pass
    os.replace(tmp, ziel)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
