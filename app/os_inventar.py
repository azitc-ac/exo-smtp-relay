"""Betriebssystem des Docker-Hosts: Ist-Inventar gegen den erprobten Stand anzeigen (nur lesen).

Der Update-Dienst auf dem Host (root) schreibt mit `os_inventar_host.py` alle paar Stunden
`data/.os-inventar.json`. Diese Datei liest die Oberfläche; verglichen wird gegen eine Referenz, die im
Release liegt (`app/os_referenz/<distro>-<arch>.json`, Format wie das Inventar). Es gibt noch keinen
Manifest-Stand (Snapshot-Datum); die Referenz stammt vorläufig aus einem erprobten System.

Verglichen werden NUR Pakete, die auf dem Host UND in der Referenz vorkommen. Zusätzliche Pakete des Hosts
zählen getrennt („nicht in der Referenz“) und sind keine Abweichung. Neuere Pakete (Sicherheitsupdates)
zählen getrennt von älteren. Raspberry-Pi-Pakete (`+rpt`/`+rpi` in der Version) und ein Raspberry-Pi-Kernel
werden angezeigt, aber nie verglichen.

Nur Standardbibliothek.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

INVENTAR_DATEI = ".os-inventar.json"
FORMAT = 1
ALTER_MAX_S = 3 * 24 * 3600          # älter → „Inventar veraltet“
REFERENZ_ORDNER = Path(__file__).resolve().parent / "os_referenz"
RPI_VERSION = re.compile(r"\+(rpt|rpi)|~(rpt|rpi)")
RPI_KERNEL = re.compile(r"rpi|rpt", re.I)


# ── Versionen nach dpkg-Regeln (Debian Policy 5.6.12) ─────────────────────────
def _ordnung(c: str) -> int:
    if c == "~":
        return -1
    if c == "":
        return 0
    if c.isalpha():
        return ord(c)
    return ord(c) + 256


def _teil_vergleich(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) or j < len(b):
        erster = 0
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ca = _ordnung(a[i]) if i < len(a) and not a[i].isdigit() else 0
            cb = _ordnung(b[j]) if j < len(b) and not b[j].isdigit() else 0
            if ca != cb:
                return -1 if ca < cb else 1
            if i < len(a) and not a[i].isdigit():
                i += 1
            if j < len(b) and not b[j].isdigit():
                j += 1
        ma = re.match(r"\d*", a[i:]).group()
        mb = re.match(r"\d*", b[j:]).group()
        i += len(ma)
        j += len(mb)
        na, nb = int(ma or 0), int(mb or 0)
        if na != nb:
            return -1 if na < nb else 1
        erster += 1
    return 0


def _zerlegen(v: str) -> tuple[int, str, str]:
    epoche = 0
    if ":" in v:
        e, v = v.split(":", 1)
        epoche = int(e) if e.isdigit() else 0
    if "-" in v:
        oben, rev = v.rsplit("-", 1)
    else:
        oben, rev = v, ""
    return epoche, oben, rev


def version_vergleich(a: str, b: str) -> int:
    """-1, 0, 1 wie dpkg --compare-versions."""
    ea, oa, ra = _zerlegen(a)
    eb, ob, rb = _zerlegen(b)
    if ea != eb:
        return -1 if ea < eb else 1
    r = _teil_vergleich(oa, ob)
    return r if r else _teil_vergleich(ra, rb)


# ── Inventar und Referenz ────────────────────────────────────────────────────
def pakete_aus_dpkg(text: str) -> dict[str, str]:
    """Ausgabe von `dpkg-query -W -f='${db:Status-Abbrev}\\t${Package}\\t${Version}\\n'` → {Paket: Version}.
    Nur installierte Pakete („ii“)."""
    pakete: dict[str, str] = {}
    for zeile in text.splitlines():
        teile = zeile.split("\t")
        if len(teile) == 3 and teile[0].strip() == "ii" and teile[1] and teile[2]:
            pakete[teile[1]] = teile[2]
    return pakete


def _gueltig(d) -> bool:
    return (isinstance(d, dict) and d.get("format") == FORMAT and isinstance(d.get("pakete"), dict)
            and isinstance(d.get("kernel"), str) and isinstance(d.get("docker"), str))


def inventar_lesen(daten: Path) -> dict | None:
    try:
        d = json.loads((Path(daten) / INVENTAR_DATEI).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if _gueltig(d) else None


def inventar_alter(daten: Path) -> float | None:
    try:
        return max(0.0, time.time() - (Path(daten) / INVENTAR_DATEI).stat().st_mtime)
    except OSError:
        return None


def referenz_name(inv: dict) -> str:
    """z. B. debian13-arm64; unbekanntes Betriebssystem → leer."""
    os_ = inv.get("os") or {}
    if os_.get("id") != "debian" or not str(os_.get("version_id", "")).isdigit():
        return ""
    arch = str(inv.get("arch", ""))
    return f"debian{os_['version_id']}-{arch}" if re.fullmatch(r"[a-z0-9]+", arch) else ""


def referenz_laden(name: str, ordner: Path | None = None) -> dict | None:
    if not re.fullmatch(r"debian\d+-[a-z0-9]+", name or ""):
        return None
    try:
        d = json.loads(((ordner or REFERENZ_ORDNER) / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if _gueltig(d) else None


def vergleichen(inv: dict, ref: dict) -> dict:
    aelter, neuer, gleich, rpi = [], 0, 0, 0
    nicht_in_ref = 0
    for name, ver in inv["pakete"].items():
        sollwert = ref["pakete"].get(name)
        if sollwert is None:
            nicht_in_ref += 1
            continue
        if RPI_VERSION.search(ver) or RPI_VERSION.search(sollwert):
            rpi += 1
            continue
        c = version_vergleich(ver, sollwert)
        if c == 0:
            gleich += 1
        elif c < 0:
            aelter.append(name)
        else:
            neuer += 1
    kern_rpi = bool(RPI_KERNEL.search(inv["kernel"]) or RPI_KERNEL.search(ref["kernel"]))
    return {
        "verglichen": gleich + len(aelter) + neuer, "gleich": gleich, "aelter": sorted(aelter), "neuer": neuer,
        "nicht_in_referenz": nicht_in_ref, "rpi_nicht_verglichen": rpi,
        "kernel": inv["kernel"], "kernel_soll": ref["kernel"], "kernel_verglichen": not kern_rpi,
        "kernel_gleich": inv["kernel"] == ref["kernel"],
        "docker": inv["docker"], "docker_soll": ref["docker"], "docker_gleich": inv["docker"] == ref["docker"],
    }


def anzeige(daten: Path, *, helfer_lebt: bool, referenz_ordner: Path | None = None) -> dict:
    """Zustand für die Oberfläche. `zustand`: ok | abweichung | ohne_referenz | veraltet | dienst_alt | keine_daten.
    `text`: eine Zeile für die Karte; `punkte`: Einzelheiten."""
    inv = inventar_lesen(daten)
    if inv is None:
        if helfer_lebt:
            return {"zustand": "dienst_alt", "text": "Betriebssystem: noch kein Inventar vom Update-Dienst. "
                    "Der Dienst auf dem Host ist älter als diese Fassung und liefert es nicht.", "punkte": []}
        return {"zustand": "keine_daten", "text": "Betriebssystem: Der Update-Dienst auf dem Host läuft nicht, "
                "daher gibt es kein Inventar.", "punkte": []}
    alter = inventar_alter(daten)
    os_ = inv.get("os") or {}
    kopf = f"{os_.get('pretty') or os_.get('id', '?')} {inv.get('arch', '')}".strip()
    punkte = [f"Kernel {inv['kernel']}", f"Docker {inv['docker']}", f"{len(inv['pakete'])} Pakete installiert"]
    if alter is not None and alter > ALTER_MAX_S:
        return {"zustand": "veraltet", "text": f"Betriebssystem ({kopf}): Inventar ist älter als 3 Tage — "
                "der Update-Dienst liefert nicht mehr.", "punkte": punkte}
    name = referenz_name(inv)
    ref = referenz_laden(name, referenz_ordner) if name else None
    if ref is None:
        return {"zustand": "ohne_referenz", "text": f"Betriebssystem ({kopf}): keine Referenz für "
                f"{name or 'dieses System'}. Nur das Inventar wird angezeigt.", "punkte": punkte}
    v = vergleichen(inv, ref)
    teile = []
    if v["aelter"]:
        teile.append(f"{len(v['aelter'])} Pakete älter als der erprobte Stand")
    if v["kernel_verglichen"] and not v["kernel_gleich"]:
        teile.append(f"Kernel {v['kernel']} statt {v['kernel_soll']}")
    if not v["docker_gleich"]:
        teile.append(f"Docker {v['docker']} statt {v['docker_soll']}")
    if teile:
        text = f"Betriebssystem ({kopf}): " + ", ".join(teile) + "."
        zustand = "abweichung"
    else:
        text = f"Betriebssystem ({kopf}): entspricht dem erprobten Stand ({v['verglichen']} Pakete verglichen)."
        zustand = "ok"
    if v["neuer"]:
        punkte.append(f"{v['neuer']} Pakete neuer als die Referenz (zum Beispiel Sicherheitsupdates)")
    if v["nicht_in_referenz"]:
        punkte.append(f"{v['nicht_in_referenz']} Pakete nicht in der Referenz (zählen nicht als Abweichung)")
    if v["rpi_nicht_verglichen"] or not v["kernel_verglichen"]:
        punkte.append("Raspberry-Pi-Pakete und -Kernel werden nicht verglichen")
    if v["aelter"]:
        punkte.append("Ältere Pakete: " + ", ".join(v["aelter"][:15]) + (" …" if len(v["aelter"]) > 15 else ""))
    return {"zustand": zustand, "text": text, "punkte": punkte, "vergleich": v, "referenz": name}
