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
from datetime import date
from pathlib import Path

INVENTAR_DATEI = ".os-inventar.json"
FORMAT = 1
ALTER_MAX_S = 3 * 24 * 3600          # älter als das: das Inventar gilt als zu alt
REFERENZ_ORDNER = Path(__file__).resolve().parent / "os_referenz"
RPI_VERSION = re.compile(r"\+(rpt|rpi)|~(rpt|rpi)")
RPI_KERNEL = re.compile(r"rpi|rpt", re.I)


# ── Unterstützungsdauer der Debian-Fassungen (feste Tabelle, Stand 20.12.2026) ──────────────────────
# Quelle: https://www.debian.org/releases/ (Spalten „End of Life (EOL)“ und „End of LTS“),
#         https://www.debian.org/releases/trixie/, https://www.debian.org/News/2026/20260712 (bookworm).
# Debian 12: Der Release-Index nennt als Ende der regulären Unterstützung den 11.07.2026, die Ankündigung den
# 12.07.2026; hier gilt der Release-Index. Die LTS von Debian 12 gibt es nur für amd64, arm64, armhf, i386, ppc64el
# (https://wiki.debian.org/LTS/Bookworm). Für Debian 13 ist die Architekturliste der LTS noch nicht veröffentlicht.
DEBIAN = {
    "12": {"name": "bookworm", "regulaer": date(2026, 7, 11), "lts": date(2028, 6, 30),
           "lts_archs": ("amd64", "arm64", "armhf", "i386", "ppc64el")},
    "13": {"name": "trixie", "regulaer": date(2028, 8, 9), "lts": date(2030, 6, 30), "lts_archs": None},
}
WARN_PROZENT, FEHLER_PROZENT = 85.0, 95.0
VOR_ENDE_WARNEN_TAGE = 180


def _datum(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def unterstuetzung(os_: dict, arch: str, heute: date) -> dict | None:
    """Zeile zur Unterstützungsdauer der Debian-Fassung: {"ebene", "text"} oder None (unbekannte Fassung)."""
    d = DEBIAN.get(str(os_.get("version_id", "")))
    if not d or os_.get("id") != "debian":
        return None
    nr = f"Debian {os_['version_id']} ({d['name']})"
    if heute <= d["regulaer"]:
        ebene = "warn" if (d["regulaer"] - heute).days <= VOR_ENDE_WARNEN_TAGE else "info"
        return {"ebene": ebene, "text": f"{nr}: reguläre Unterstützung bis {_datum(d['regulaer'])}, "
                                          f"danach Langzeitunterstützung (LTS) bis {_datum(d['lts'])}."}
    if heute <= d["lts"] and (d["lts_archs"] is None or arch in d["lts_archs"]):
        return {"ebene": "warn", "text": f"{nr}: in Langzeitunterstützung (LTS) bis {_datum(d['lts'])} – "
                                          "Umstieg auf Debian 13 empfohlen."}
    return {"ebene": "error", "text": f"{nr}: Unterstützung abgelaufen bzw. für diese Architektur ({arch or '?'}) nicht "
                                       "vorgesehen – es gibt keine Sicherheitsupdates mehr; Umstieg auf Debian 13 nötig."}


def _neustart_text(pakete: list[str], seit) -> str:
    """Debian legt /run/reboot-required an, NACHDEM ein Paket aktualisiert wurde: installiert ist es also schon."""
    text = "Neustart des Hosts nötig. Updates des Betriebssystems sind bereits installiert, wirken aber erst danach."
    if pakete:
        text += f" Betroffen: {', '.join(pakete)}."
    try:
        text += f" Der Neustart steht seit {_datum(date.fromisoformat(seit))} aus."
    except (TypeError, ValueError):                 # älterer Dienst nennt kein Datum
        pass
    return text


def _auto_updates_text(a: dict) -> str:
    """Nur die Schritte, die hier fehlen (Debian-Wiki „PeriodicUpdates“)."""
    befehle = []
    if not a.get("installiert"):
        grund = "unattended-upgrades ist nicht installiert"
        befehle.append("sudo apt install unattended-upgrades")
    else:
        grund = "unattended-upgrades ist installiert, aber nicht aktiv"
    if not a.get("periodic"):
        befehle.append("sudo dpkg-reconfigure unattended-upgrades")
    if not a.get("timer"):
        befehle.append("sudo systemctl enable --now apt-daily.timer apt-daily-upgrade.timer")
    return (f"Automatische Sicherheitsupdates: aus ({grund}). Der Host bekommt sie nur, wenn du sie selbst einspielst. "
            f"Einschalten auf dem Host: {' && '.join(befehle)}"
            + (" (die Frage nach automatischen Updates mit Ja beantworten)" if not a.get("periodic") else "") + ".")


PLATTE_RAT = {
    "data": "Verkürze in den Einstellungen die Aufbewahrung der Protokolle oder vergrößere die Platte.",
    "docker": "Nicht mehr benutzte Docker-Abbilder entfernt auf dem Host: sudo docker image prune -a. Reicht das nicht, "
              "vergrößere die Platte.",
}


def zusatz_hinweise(inv: dict, heute: date | None = None) -> list[dict]:
    """Zeilen {"ebene": info|warn|error, "text"} zu Neustart, Sicherheitsupdates, Debian-Fassung und Platte.
    Fehlende Angaben (alter Dienst) ergeben keine Zeile — nie eine erfundene."""
    heute = heute or date.today()
    z = inv.get("zusatz") if isinstance(inv.get("zusatz"), dict) else {}
    zeilen: list[dict] = []
    n = z.get("neustart")
    if isinstance(n, dict) and n.get("noetig"):
        pk = [p for p in n.get("pakete", []) if isinstance(p, str)][:8]
        zeilen.append({"ebene": "warn", "text": _neustart_text(pk, n.get("seit"))})
    a = z.get("auto_updates")
    if isinstance(a, dict):
        if not (a.get("installiert") and a.get("timer") and a.get("periodic")):
            zeilen.append({"ebene": "warn", "text": _auto_updates_text(a)})
        else:
            rk = {e["id"]: e for e in rechner_komponenten(inv)}
            umfang = {"nur_sicherheit": "nur Sicherheitsupdates",
                      "an": "nach den Regeln von unattended-upgrades (ab Werk: Sicherheitsupdates und Punktversionen von Debian)"}
            zeilen.append({"ebene": "info", "text": "Automatische Updates des Betriebssystems: an, "
                                                     + umfang.get(rk["auto_updates"].get("ist"), "Umfang nicht lesbar") + "."})
            d = rk.get("docker")
            if d and d.get("automatisch") is False:
                zeilen.append({"ebene": "warn", "text": (
                    f"Die Docker-Engine ({d.get('paket')} aus {d.get('herkunft')}) erfassen die automatischen Updates nicht. "
                    "Ihre Updates spielst du selbst ein: sudo apt update && sudo apt upgrade.")})
    u = unterstuetzung(inv.get("os") or {}, str(inv.get("arch", "")), heute)
    if u:
        zeilen.append(u)
    platten = [p for p in z.get("platte", []) if isinstance(p, dict) and isinstance(p.get("prozent"), (int, float))] \
        if isinstance(z.get("platte"), list) else []
    for p in platten:
        pct = float(p["prozent"])
        ebene = "error" if pct >= FEHLER_PROZENT else "warn" if pct >= WARN_PROZENT else "info"
        wo = {"data": "Datenordner", "docker": "Docker-Ordner"}.get(p.get("name"), str(p.get("name")))
        rat = f" {PLATTE_RAT[p['name']]}" if ebene != "info" and p.get("name") in PLATTE_RAT else ""
        zeilen.append({"ebene": ebene, "text": f"Platte ({wo}): {pct:.0f} % voll." + rat})
    return zeilen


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


def anzeige(daten: Path, *, helfer_lebt: bool, referenz_ordner: Path | None = None, heute: date | None = None) -> dict:
    """Zustand für die Oberfläche. `zustand`: ok | abweichung | ohne_referenz | veraltet | dienst_alt | keine_daten.
    `text`: eine Zeile für die Karte; `punkte`: Einzelheiten; `hinweise`: Zeilen mit Ebene info|warn|error."""
    inv = inventar_lesen(daten)
    if inv is None:
        if helfer_lebt:
            return {"zustand": "dienst_alt", "text": "Betriebssystem: noch kein Inventar vom Update-Dienst. "
                    "Der Dienst auf dem Host ist älter als diese Fassung und liefert es nicht.", "punkte": []}
        return {"zustand": "keine_daten", "text": "Betriebssystem: Der Update-Dienst auf dem Host läuft nicht, "
                "daher gibt es kein Inventar.", "punkte": []}
    alter = inventar_alter(daten)
    os_ = inv.get("os") or {}
    kopf = ", ".join(x for x in (os_.get("pretty") or os_.get("id", "?"), inv.get("arch", "")) if x)
    punkte = [f"Kernel {inv['kernel']}", f"Docker {inv['docker']}", f"{len(inv['pakete'])} Pakete installiert"]
    hinweise = zusatz_hinweise(inv, heute)
    if alter is not None and alter > ALTER_MAX_S:
        return {"zustand": "veraltet", "hinweise": [], "text": f"Betriebssystem {kopf}: Inventar ist älter als 3 Tage — "
                "der Update-Dienst liefert nicht mehr.", "punkte": punkte}
    name = referenz_name(inv)
    ref = referenz_laden(name, referenz_ordner) if name else None
    if ref is None:
        return {"zustand": "ohne_referenz", "hinweise": hinweise, "text": f"Betriebssystem {kopf}: keine Referenz für "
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
        text = f"Betriebssystem {kopf}: " + ", ".join(teile) + "."
        zustand = "abweichung"
    else:
        text = f"Betriebssystem {kopf}: entspricht dem erprobten Stand ({v['verglichen']} Pakete verglichen)."
        zustand = "ok"
    if v["neuer"]:
        punkte.append(f"{v['neuer']} Pakete neuer als die Referenz (zum Beispiel Sicherheitsupdates)")
    if v["nicht_in_referenz"]:
        punkte.append(f"{v['nicht_in_referenz']} Pakete nicht in der Referenz (zählen nicht als Abweichung)")
    if v["rpi_nicht_verglichen"] or not v["kernel_verglichen"]:
        punkte.append("Raspberry-Pi-Pakete und -Kernel werden nicht verglichen")
    if v["aelter"]:
        punkte.append("Ältere Pakete: " + ", ".join(v["aelter"][:15]) + (" …" if len(v["aelter"]) > 15 else ""))
    return {"zustand": zustand, "text": text, "punkte": punkte, "hinweise": hinweise, "vergleich": v, "referenz": name}


# ── Ist/Soll der Rechner-Klasse (Format siehe komponenten.py) ─────────────────────────────────────────────
# Rohangaben schreibt der Update-Dienst unter "apt" ins Inventar (os_inventar_host.apt_stand); hier nur Auswertung.
# Gemessen an Debian 13 (debian:trixie mit der Docker-Quelle aus deploy/azure, 02.01.2027):
#   Simulation:  Inst docker-ce-cli [5:29.10.1-1~debian.13~trixie] (5:29.10.2-1~debian.13~trixie Docker CE:trixie [arm64])
#   Quelle:      500 https://download.docker.com/linux/debian trixie/stable arm64 Packages
#                    release o=Docker,a=trixie,l=Docker CE,c=stable,b=arm64
#   Vorgabe von unattended-upgrades: origin=Debian,codename=${distro_codename},label=Debian und …label=Debian-Security,
#   dazu codename=${distro_codename}-security. Die Docker-Quelle passt auf keines: unattended-upgrade markiert sie
#   „not allowed“ und hält docker-ce-cli auf der installierten Fassung.
LISTEN_ALTER_MAX_S = 3 * 24 * 3600
# Nach der Klammer mit Kandidat und Quellen können weitere folgen: „[]“, die ersetzten Pakete, Abhängigkeiten („[a on b]“).
_INST = re.compile(r"^Inst (\S+) \[([^\]]+)\] \((\S+) (.*?)(?: \[[^\]]*\])?\)(?: \[[^\]]*\])*\s*$")
_INST_ALT = re.compile(r"^Inst \S+ \[")           # jede Anhebung eines installierten Pakets, ob erkannt oder nicht
_QUELLE = re.compile(r"^\s*-?\d+ (\S+ \S+(?: \S+)?) Packages\s*$")
_RELEASE = re.compile(r"^\s*release (.*)$")
_FASSUNG = re.compile(r"^\s*(?:\*\*\* )?(\S+) -?\d+\s*$")       # Zeile der Versionstabelle: Fassung, Priorität
_MUSTER = re.compile(r'^Unattended-Upgrade::(Origins-Pattern|Allowed-Origins):: "(.*)";$')
_KURZ = {"o": "origin", "a": "archive", "n": "codename", "l": "label", "c": "component", "v": "version"}


def unerkannte_anhebungen(simulation: str) -> list[str]:
    """Zeilen „Inst <paket> [<alt>] …“, die _INST nicht liest. Nicht leer heißt: Die Zählung ist unvollständig."""
    return [z for z in simulation.splitlines() if _INST_ALT.match(z) and not _INST.match(z)]


def pakete_veraltet(simulation: str) -> list[dict]:
    """`apt-get -s dist-upgrade` → [{name, ist, soll, herkunft, sicherheit}]. Neu hinzukommende Pakete (ohne [alt])
    sind keine veralteten und fehlen."""
    aus = []
    for zeile in simulation.splitlines():
        m = _INST.match(zeile)
        if not m:
            continue
        quellen = [q.strip() for q in m.group(4).split(",") if q.strip()]
        aus.append({"name": m.group(1), "ist": m.group(2), "soll": m.group(3),
                    "herkunft": quellen[0].split(":")[0] if quellen else "",
                    "sicherheit": any("security" in q.lower() for q in quellen)})
    return aus


def quellen(policy: str) -> dict[str, dict]:
    """`apt-cache policy` (ohne Paket) → {"<url> <suite/komponente> <arch>": {origin, archive, codename, label, …}}."""
    aus, letzte = {}, None
    for zeile in policy.splitlines():
        m = _QUELLE.match(zeile)
        if m:
            letzte = m.group(1)
            continue
        r = _RELEASE.match(zeile)
        if r and letzte:
            werte = {}
            for teil in r.group(1).split(","):
                k, _, v = teil.partition("=")
                if k in _KURZ:
                    werte[_KURZ[k]] = v
            aus[letzte] = werte
            letzte = None
    return aus


def muster(origins: str, codename: str) -> list[dict]:
    """Regeln von unattended-upgrades → [{schlüssel: wert}]. Allowed-Origins („Origin:Archiv“) wie Origins-Pattern."""
    aus = []
    for zeile in origins.splitlines():
        m = _MUSTER.match(zeile.strip())
        if not m or not m.group(2):
            continue
        text = m.group(2).replace("${distro_codename}", codename)
        if m.group(1) == "Allowed-Origins":
            o, _, a = text.rpartition(":")
            aus.append({"origin": o, "archive": a})
            continue
        regel = {}
        for teil in text.split(","):
            k, _, v = teil.partition("=")
            k = _KURZ.get(k, k)
            regel[k] = v
        aus.append(regel)
    return aus


def erfasst(release: dict, regeln: list[dict]) -> bool:
    """Passt eine Quelle auf eine Regel? Alle Angaben der Regel müssen gleich sein (ohne Platzhalter *)."""
    def passt(regel):
        return all(k == "site" or release.get(k) == v or (v.endswith("*") and release.get(k, "").startswith(v[:-1]))
                   for k, v in regel.items())
    return any(passt(r) for r in regeln)


def _docker_pakete(text: str) -> list[dict]:
    """`apt-cache policy docker-ce …` → [{name, ist, soll, quelle}] für installierte Pakete. quelle = Quellzeile der
    installierten Fassung in der Versionstabelle (Schlüssel wie in quellen())."""
    aus, akt, fassung = [], None, ""
    for zeile in text.splitlines():
        if zeile and not zeile.startswith(" ") and zeile.endswith(":"):
            akt, fassung = {"name": zeile[:-1], "ist": "", "soll": "", "quelle": ""}, ""
            aus.append(akt)
            continue
        if akt is None:
            continue
        s = zeile.strip()
        if s.startswith("Installed:"):
            akt["ist"] = "" if "(none)" in s else s.split(":", 1)[1].strip()
        elif s.startswith("Candidate:"):
            akt["soll"] = "" if "(none)" in s else s.split(":", 1)[1].strip()
        elif s.startswith("Version table:") or not s:
            continue
        else:
            m = _QUELLE.match(zeile)
            if m:
                if fassung == akt["ist"] and not akt["quelle"]:
                    akt["quelle"] = m.group(1)
            else:
                v = _FASSUNG.match(zeile)
                if v:
                    fassung = v.group(1)
    return [p for p in aus if p["ist"]]


def _jetzt_z() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _alter_s(stempel: str) -> float | None:
    try:
        return time.time() - time.mktime(time.strptime(stempel, "%Y-%m-%dT%H:%M:%SZ")) + time.timezone
    except (TypeError, ValueError):
        return None


def _lauf_ergebnis(protokoll: list) -> str:
    """Letzte aussagekräftige Zeile aus unattended-upgrades.log."""
    for zeile in reversed([z for z in protokoll if isinstance(z, str)]):
        if " ERROR " in zeile:
            return "Fehler: " + zeile.split(" ERROR ", 1)[1].strip()[:200]
        if "All upgrades installed" in zeile:
            return "alles eingespielt"
        if "No packages found that can be upgraded unattended" in zeile:
            return "nichts einzuspielen"
        if "Packages that will be upgraded:" in zeile:
            return "eingespielt: " + zeile.split(":", 3)[-1].strip()[:200]
    return ""


def rechner_komponenten(inv: dict | None) -> list[dict]:
    """Einträge der Klasse „rechner“: os_pakete, docker, auto_updates, neustart. Fehlt etwas: „unbekannt“, nie „aktuell“."""
    def eintrag(id_, name, **w):
        e = {"id": id_, "klasse": "rechner", "name": name, "linie": None, "ist": None, "soll": None,
             "zustand": "unbekannt", "quelle": "Update-Dienst auf dem Host", "fehler": ""}
        e.update(w)
        return e
    if not inv:
        f = "Kein Inventar vom Update-Dienst"
        return [eintrag("os_pakete", "Pakete des Betriebssystems", fehler=f, veraltet=[]),
                eintrag("docker", "Docker-Engine", fehler=f, herkunft=None, automatisch=None),
                eintrag("auto_updates", "Automatische Updates", fehler=f, letzter_lauf=None, ergebnis=None),
                eintrag("neustart", "Neustart nötig", fehler=f, grund=[])]
    apt = inv.get("apt") if isinstance(inv.get("apt"), dict) else None
    z = inv.get("zusatz") if isinstance(inv.get("zusatz"), dict) else {}
    codename = str((inv.get("os") or {}).get("codename", ""))
    regeln = muster(apt.get("origins", ""), codename) if apt else []
    qu = quellen(apt.get("policy", "")) if apt else {}
    aus = []

    # Pakete: installiert gegen apt-Kandidat
    pakete = inv.get("pakete") if isinstance(inv.get("pakete"), dict) else {}
    e = eintrag("os_pakete", "Pakete des Betriebssystems", ist=len(pakete) or None, veraltet=[],
                listen_stand=apt.get("listen_stand") if apt else None)
    if not apt:
        e["fehler"] = "Der Update-Dienst liefert noch keine Paketkandidaten (älterer Dienst)"
    elif not apt.get("simulation"):
        # Ein gelungener Lauf ist nie leer („Reading package lists…“). Leer heißt: apt-get -s ist gescheitert.
        e["fehler"] = "Paketkandidaten nicht lesbar (apt-get -s auf dem Host ohne Ausgabe)"
    else:
        # Maßgeblich ist das Jüngere aus letztem Abruf (Stempel des täglichen Laufs) und jüngster Release-Datei (Serverzeit):
        # Ein Abruf von Hand setzt den Stempel nicht, frischt aber die Release-Dateien auf. Beides UTC mit Z, daher vergleichbar.
        stand = max(apt.get("listen_abruf") or "", apt.get("listen_stand") or "")
        alt = _alter_s(stand)
        veraltet = pakete_veraltet(apt.get("simulation", ""))
        unerkannt = unerkannte_anhebungen(apt.get("simulation", ""))
        e["veraltet"] = veraltet
        e["soll"] = len(veraltet)
        e["listen_abruf"] = apt.get("listen_abruf") or None
        if unerkannt:
            e["fehler"] = (f"{len(unerkannt)} von {len(veraltet) + len(unerkannt)} Anhebungen nicht lesbar, etwa: "
                           + unerkannt[0][:160])
        elif alt is None or alt > LISTEN_ALTER_MAX_S:
            e["fehler"] = ("Paketlisten des Hosts " + (f"vom {stand[:10]}" if alt is not None else "ohne Datum")
                           + ", älter als 3 Tage: Die Kandidaten sind nicht aktuell. Auf dem Host: sudo apt update")
        else:
            e["zustand"] = "veraltet" if veraltet else "aktuell"
    aus.append(e)

    # Docker-Engine: Herkunft und ob unattended-upgrades sie erfasst
    d = eintrag("docker", "Docker-Engine", ist=inv.get("docker") or None, herkunft=None, automatisch=None)
    # ist = Fassung der laufenden Engine (docker version); fehlt sie, die des Pakets. soll = apt-Kandidat des Pakets.
    dp = _docker_pakete(apt.get("docker_policy", "")) if apt else []
    haupt = next((p for p in dp if p["name"] in ("docker-ce", "docker.io")), None)
    if haupt:
        rel = qu.get(haupt["quelle"], {})
        d["herkunft"] = haupt["quelle"].split(" ")[0] if haupt["quelle"] else None
        d["paket"] = haupt["name"]
        d["ist_paket"] = haupt["ist"]
        d["ist"] = d["ist"] or haupt["ist"]
        d["soll"] = haupt["soll"] or None
        au = z.get("auto_updates") if isinstance(z.get("auto_updates"), dict) else {}
        an = bool(au.get("installiert") and au.get("timer") and au.get("periodic"))
        d["automatisch"] = (an and erfasst(rel, regeln)) if rel else None
        if haupt["soll"]:
            d["zustand"] = "veraltet" if version_vergleich(haupt["ist"], haupt["soll"]) < 0 else "aktuell"
        if not rel:
            d["fehler"] = "Paketquelle der Docker-Engine nicht lesbar"
    elif apt:
        d["fehler"] = "Docker-Engine nicht als Debian-Paket installiert (keine Paketquelle zuzuordnen)"
    else:
        d["fehler"] = "Der Update-Dienst liefert noch keine Paketquellen (älterer Dienst)"
    aus.append(d)

    # Automatische Updates
    a = z.get("auto_updates") if isinstance(z.get("auto_updates"), dict) else None
    u = eintrag("auto_updates", "Automatische Updates", letzter_lauf=(apt or {}).get("letzter_lauf") or None,
                ergebnis=_lauf_ergebnis((apt or {}).get("protokoll") or []) or None)
    if a is None:
        u["fehler"] = "Der Update-Dienst liefert den Zustand nicht (älterer Dienst)"
    elif not (a.get("installiert") and a.get("timer") and a.get("periodic")):
        u["ist"], u["zustand"] = "aus", "veraltet"          # Handlungsbedarf, kein Lesefehler
    else:
        nur_sicherheit = bool(regeln) and all("security" in (r.get("label", "") + r.get("archive", "")
                                                             + r.get("codename", "")).lower() for r in regeln)
        u["ist"], u["zustand"] = ("nur_sicherheit" if nur_sicherheit else "an"), "aktuell"
        u["regeln"] = [",".join(f"{k}={v}" for k, v in r.items()) for r in regeln]
    aus.append(u)

    # Neustart
    n = z.get("neustart") if isinstance(z.get("neustart"), dict) else None
    ne = eintrag("neustart", "Neustart nötig", grund=[])
    if n is None:
        ne["fehler"] = "Der Update-Dienst liefert den Zustand nicht (älterer Dienst)"
    else:
        ne["ist"] = "noetig" if n.get("noetig") else "nicht_noetig"
        ne["grund"] = [p for p in n.get("pakete", []) if isinstance(p, str)][:20]
        ne["zustand"] = "veraltet" if n.get("noetig") else "aktuell"
    aus.append(ne)
    return aus
