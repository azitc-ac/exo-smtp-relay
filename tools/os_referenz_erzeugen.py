#!/usr/bin/env python3
"""Referenz für die Betriebssystem-Anzeige erzeugen (app/os_referenz/<distro>-<arch>.json).

    python3 tools/os_referenz_erzeugen.py <paketliste.tsv> <info> [<ausgabeordner>]

<paketliste.tsv>  Ausgabe von  dpkg-query -W -f='${Package}\\t${Version}\\t${Architecture}\\n'  (nur installierte Pakete)
<info>            Textdatei: Zeile 1 `uname -r`, Zeile 2 `uname -m`, Zeile 3 Docker-Serverversion,
                  danach der Inhalt von /etc/os-release

Die Referenz ist ein vorläufiger „erprobter Stand“: das Inventar eines Systems, das erprobt ist. Ein neuer Stand
braucht eine neue Fassung (die Datei liegt im signierten Abbild).
"""
import json
import re
import sys
import time
from pathlib import Path

ARCH = {"aarch64": "arm64", "x86_64": "amd64", "armv7l": "armhf"}


def main(argv):
    if len(argv) not in (3, 4):
        print(__doc__)
        return 2
    tsv, info = Path(argv[1]), Path(argv[2])
    ziel = Path(argv[3]) if len(argv) == 4 else Path(__file__).resolve().parent.parent / "app" / "os_referenz"
    zeilen = info.read_text(encoding="utf-8").splitlines()
    kernel, maschine, docker = zeilen[0].strip(), zeilen[1].strip(), zeilen[2].strip()
    os_ = {}
    for z in zeilen[3:]:
        if "=" in z:
            k, v = z.split("=", 1)
            os_[k] = v.strip('"')
    arch = ARCH.get(maschine, "")
    if not arch or os_.get("ID") != "debian" or not os_.get("VERSION_ID", "").isdigit() or not kernel or not docker:
        print(f"FEHLER: Info unvollständig oder kein Debian (Arch '{maschine}', ID '{os_.get('ID')}')", file=sys.stderr)
        return 1
    pakete = {}
    for z in tsv.read_text(encoding="utf-8").splitlines():
        t = z.split("\t")
        if len(t) == 3 and t[0] and t[1]:
            pakete.setdefault(t[0], t[1])
    if len(pakete) < 100:
        print(f"FEHLER: nur {len(pakete)} Pakete — Liste unvollständig", file=sys.stderr)
        return 1
    name = f"debian{os_['VERSION_ID']}-{arch}"
    d = {"format": 1, "erzeugt": time.strftime("%Y-%m-%d", time.gmtime()),
         "os": {"id": "debian", "version_id": os_["VERSION_ID"], "codename": os_.get("VERSION_CODENAME", ""),
                "pretty": os_.get("PRETTY_NAME", "")},
         "arch": arch, "kernel": kernel, "docker": docker, "pakete": dict(sorted(pakete.items()))}
    ziel.mkdir(parents=True, exist_ok=True)
    (ziel / f"{name}.json").write_text(json.dumps(d, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{name}: {len(pakete)} Pakete, Kernel {kernel}, Docker {docker}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
