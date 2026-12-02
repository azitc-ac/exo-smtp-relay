#!/usr/bin/env python3
"""Gegenprobe: Fehler zurückbauen, Tests laufen lassen, sie MÜSSEN rot werden.

    python tools/gegenprobe.py app/main.py "tls_umschalten.pruefen()" "pass" \\
        -- tests/test_tls_umschalten.py -k wache
    python tools/gegenprobe.py --reste      vor dem Commit: Reste abgestürzter Läufe? (rc 1 = ja)

Ablauf: erst ohne Mutation (muss grün sein), dann mit (muss rot sein), danach die Datei
zurück — auch bei Abbruch, Strg+C oder Zeitüberschreitung (finally).

Warum es dieses Werkzeug gibt (01./02.12.2026): Zwei Sessions mutierten von Hand. Ein Test, der
time.sleep durch list.append ersetzte, lief mit der Mutation in eine endlose Schleife; der
OOM-Killer beendete die Session, der NUC (3,3 GB) hing eine Stunde im Swap, und die Mutation
blieb im Arbeitsbaum stehen. Deshalb erzwingt das Werkzeug selbst, statt es zu verabreden:
  * Speichergrenze: Läuft es unter Linux nicht schon in einer Gruppe mit memory.max, startet es
    sich unter `systemd-run --user --scope -p MemoryMax=1G -p MemorySwapMax=0` neu. Ist auch
    danach keine Grenze da, bricht es ab, statt ungeschützt zu laufen.
  * Zeitgrenze je Testlauf (--timeout, Standard 300 s).
  * Sicherung neben der Datei (<datei>.gegenprobe). Liegt eine von einem abgestürzten Lauf
    herum, stellt das Werkzeug die Datei daraus wieder her und bricht ab.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys

GRENZE = "1G"
ENDUNG = ".gegenprobe"
_UMGEBUNG = "GEGENPROBE_IM_SCOPE"


def speicher_grenze(proc_cgroup: str = "/proc/self/cgroup",
                    wurzel: str = "/sys/fs/cgroup") -> str | None:
    """memory.max der eigenen cgroup (v2) oder einer übergeordneten; None = unbegrenzt/unbekannt."""
    try:
        zeilen = pathlib.Path(proc_cgroup).read_text().splitlines()
    except OSError:
        return None
    pfad = next((z.split(":", 2)[2] for z in zeilen if z.startswith("0::")), None)
    if pfad is None:
        return None
    teil = pathlib.PurePosixPath(pfad)
    while True:
        datei = pathlib.Path(wurzel, *teil.parts[1:], "memory.max")
        try:
            wert = datei.read_text().strip()
        except OSError:
            wert = "max"
        if wert != "max":
            return wert
        if teil == teil.parent:
            return None
        teil = teil.parent


def _absichern() -> None:
    if not sys.platform.startswith("linux"):
        print("gegenprobe: kein Linux — ohne Speichergrenze (nur Zeitgrenze)", file=sys.stderr)
        return
    grenze = speicher_grenze()
    if grenze is not None:
        print(f"gegenprobe: Speichergrenze {grenze} Byte aktiv")
        return
    if os.environ.get(_UMGEBUNG):
        sys.exit("gegenprobe: ABBRUCH — auch im Scope keine Speichergrenze (memory.max)")
    if not shutil.which("systemd-run"):
        sys.exit("gegenprobe: ABBRUCH — keine Speichergrenze und kein systemd-run")
    befehl = ["systemd-run", "--user", "--scope", "--quiet", "-p", f"MemoryMax={GRENZE}",
              "-p", "MemorySwapMax=0", "--setenv", f"{_UMGEBUNG}=1",
              sys.executable, os.path.abspath(__file__), *sys.argv[1:]]
    os.execvp(befehl[0], befehl)


def _pytest(args: list[str], timeout: int) -> int:
    try:
        return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                               *args], timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        print(f"gegenprobe: Zeitgrenze {timeout} s überschritten", file=sys.stderr)
        return -1


def gegenprobe(datei: pathlib.Path, alt: str, neu: str, pytest_args: list[str],
               timeout: int = 300, lauf=None) -> int:
    """0 = Mutation wird erkannt (rot), sonst 1/2. `lauf` ersetzt pytest (Tests)."""
    lauf = lauf or _pytest
    sicherung = datei.with_name(datei.name + ENDUNG)
    if sicherung.exists():
        shutil.copyfile(sicherung, datei)
        sicherung.unlink()
        print(f"gegenprobe: ABBRUCH — Rest eines abgestürzten Laufs: {datei} aus {sicherung} "
              "wiederhergestellt. Bitte `git diff` prüfen und neu starten.", file=sys.stderr)
        return 2
    original = datei.read_text(encoding="utf-8")
    if original.count(alt) != 1:
        print(f"gegenprobe: {alt!r} kommt {original.count(alt)}× in {datei} vor (muss 1× sein)",
              file=sys.stderr)
        return 2
    if lauf(pytest_args, timeout) != 0:
        print("gegenprobe: schon OHNE Mutation rot — erst das reparieren", file=sys.stderr)
        return 2
    shutil.copyfile(datei, sicherung)
    try:
        datei.write_text(original.replace(alt, neu), encoding="utf-8")
        rc = lauf(pytest_args, timeout)
    finally:
        shutil.copyfile(sicherung, datei)
        sicherung.unlink()
    if datei.read_text(encoding="utf-8") != original:
        print(f"gegenprobe: {datei} nicht wiederhergestellt!", file=sys.stderr)
        return 2
    if rc == 0:
        print(f"gegenprobe: MUTATION ÜBERLEBT — {alt!r} → {neu!r} bleibt grün; der Test ist wertlos")
        return 1
    print(f"gegenprobe: ok — {alt!r} → {neu!r} macht die Tests rot (rc={rc}); Datei wiederhergestellt")
    return 0


def reste(wurzel: pathlib.Path) -> list[pathlib.Path]:
    """Sicherungen abgestürzter Läufe unter `wurzel` — daneben steht dann noch die Mutation."""
    return sorted(x for x in wurzel.rglob("*" + ENDUNG)
                  if not any(t in x.parts for t in (".git", ".venv", "venv", "node_modules")))


def main() -> int:
    if sys.argv[1:] == ["--reste"]:
        gefunden = reste(pathlib.Path(__file__).resolve().parents[1])
        for x in gefunden:
            print(f"gegenprobe: REST {x} — daneben steht vermutlich noch die Mutation")
        print(f"gegenprobe: {len(gefunden)} Rest(e) abgestürzter Läufe")
        return 1 if gefunden else 0
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("datei")
    p.add_argument("alt")
    p.add_argument("neu")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("pytest_args", nargs="*")
    a = p.parse_args()
    _absichern()
    return gegenprobe(pathlib.Path(a.datei), a.alt, a.neu, a.pytest_args, a.timeout)


if __name__ == "__main__":
    sys.exit(main())
