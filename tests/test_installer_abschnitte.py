"""Der Job „Installer echt“ läuft verteilt auf parallele Jobs (`-Abschnitte`).

Ginge bei der Aufteilung ein Abschnitt oder eine Gegenprobe verloren, bliebe der Lauf grün und
prüfte nichts mehr. Deshalb: jeder Abschnitt steht in genau einer Gruppe des Workflows, jede
Gegenprobe-Angabe des Skripts wird dem Skript übergeben, und Abschnitte, die Variablen eines anderen
Abschnitts lesen (StrictMode: sonst bricht das Skript ab), stehen in derselben Gruppe."""
import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
SKRIPT = WURZEL / "tests" / "installer_echt.ps1"
CI = WURZEL / ".github" / "workflows" / "ci.yml"

# Zeichenketten im Skript, keine Variablen (der Text eines erzeugten uninstall-Skripts)
KEINE_VARIABLEN = {"Ort", "InstallDir"}


def _skript() -> str:
    return SKRIPT.read_text(encoding="utf-8").lstrip("﻿")


def _gruppen(ci: str | None = None) -> list[list[str]]:
    text = CI.read_text(encoding="utf-8") if ci is None else ci
    job = text[text.index("\n  installer:"):]
    job = job[:job.index("\n  offline-bau:")] if "\n  offline-bau:" in job else job
    return [[x.strip() for x in g.split(",")] for g in re.findall(r'abschnitte: "([^"]+)"', job)]


def _bloecke(text: str | None = None) -> dict[str, str]:
    zeilen = (text or _skript()).split("\n")
    tore = [(i, re.match(r'if \(Soll "([^"]+)"\) \{', z).group(1))
            for i, z in enumerate(zeilen) if re.match(r'if \(Soll "([^"]+)"\) \{', z)]
    ende = next(i for i, z in enumerate(zeilen) if z.startswith('Write-Host "`nAlle'))
    return {k: "\n".join(zeilen[i:(tore[n + 1][0] if n + 1 < len(tore) else ende)]) for n, (i, k) in enumerate(tore)}


def _zugewiesen(t: str) -> set[str]:
    return (set(re.findall(r"\$(\w+)\s*(?:=|\+=)", t)) | set(re.findall(r"foreach \(\$(\w+) in", t))
            | set(re.findall(r"for \(\$(\w+) =", t)))


def test_jeder_abschnitt_steht_in_genau_einer_gruppe():
    tore = sorted(_bloecke())
    gruppen = [a for g in _gruppen() for a in g]
    assert len(tore) >= 15, "die Abschnitte des Skripts werden gefunden"
    assert sorted(gruppen) == tore, (
        f"Abschnitte im Skript {tore}, in den Gruppen {sorted(gruppen)}: fehlend "
        f"{sorted(set(tore) - set(gruppen))}, doppelt oder unbekannt "
        f"{sorted(a for a in set(gruppen) if gruppen.count(a) > 1 or a not in tore)}")


def test_gegenproben_stehen_nur_in_abschnitten_und_werden_alle_uebergeben():
    s = _skript()
    parameter = set(re.findall(r"\[string\]\$((?:Gegenprobe\w*|Stand054))\s*=", s))
    assert len(parameter) >= 7, parameter
    vorspann = s[:s.index('if (Soll "1b") {')]
    gemeinsam = vorspann[vorspann.index("\nparam("):]
    gemeinsam = gemeinsam[gemeinsam.index("\n)") + 2:]          # nach der Parameterliste
    for p in parameter:
        assert f"${p}" not in gemeinsam, f"{p} im gemeinsamen Aufbau: liefe in JEDEM Job, nicht einmal"
    ci = CI.read_text(encoding="utf-8")
    aufruf = re.search(r"run: \.\\tests\\installer_echt\.ps1 (.*)", ci).group(1)
    for p in parameter:
        assert f"-{p} " in aufruf, f"-{p} wird dem Skript im Workflow nicht übergeben"
    benutzt = {p for p in parameter if any(f"${p}" in b for b in _bloecke().values())}
    assert benutzt == parameter - {p for p in parameter if p not in benutzt}, "jede Gegenprobe gehört zu einem Abschnitt"


def test_abschnitte_die_variablen_teilen_stehen_in_einer_gruppe():
    bloecke = _bloecke()
    gemeinsam = _zugewiesen(_skript()[:_skript().index('if (Soll "1b") {')])
    ueberall = gemeinsam | KEINE_VARIABLEN | {
        "Quelle", "Gegenprobe", "Gegenprobe046", "Gegenprobe048", "Gegenprobe049", "Gegenprobe050",
        "Gegenprobe051", "Stand054", "Abschnitte", "ziel", "arbeit", "version", "true", "false", "null", "_",
        "PID", "LASTEXITCODE", "env", "ErrorActionPreference", "Matches", "args", "PSScriptRoot", "this"}
    gruppe_von = {a: i for i, g in enumerate(_gruppen()) for a in g}
    abhaengig = []
    for k, t in bloecke.items():
        gelesen = set(re.findall(r"\$(\w+)", t))
        for v in sorted(v for v in gelesen if v not in _zugewiesen(t) and v not in ueberall):
            for k2, t2 in bloecke.items():
                if k2 != k and v in _zugewiesen(t2):
                    abhaengig.append((k, k2, v))
    assert abhaengig, "bekannt: Abschnitt 15 liest $waechter aus 14 — die Prüfung findet Abhängigkeiten"
    for k, k2, v in abhaengig:
        assert gruppe_von[k] == gruppe_von[k2], f"Abschnitt {k} liest ${v} aus Abschnitt {k2}, steht aber in einer anderen Gruppe"


def test_gegenprobe_der_pruefungen_ein_vergessener_oder_doppelter_abschnitt_faellt_auf():
    ci = CI.read_text(encoding="utf-8")
    ohne = ci.replace('abschnitte: "12"', 'abschnitte: "13"')
    gr = [a for g in _gruppen(ohne) for a in g]
    assert sorted(gr) != sorted(_bloecke()), "ein fehlender (12) und doppelter (13) Abschnitt muss auffallen"


def test_ohne_abschnitte_laeuft_alles_wie_bisher():
    s = _skript()
    assert 'function Soll([string]$Nr) { return (-not $Abschnitte)' in s, "leer = alle Abschnitte"
    assert s.count("exit 0") >= 1 and "Alle Pruefungen bestanden." in s
