"""Abnahme 0.2.65-beta (Alex): `.\\uninstall.ps1 -RemoveData` aus dem Installationsordner heraus
(…\\exo-smtp-relay\\windows) scheiterte an „Cannot remove the item … because it is in use“ —
PowerShell löscht keinen Ordner, in dem die eigene Sitzung steht. Jetzt verlässt das Skript den
Ordner vorher (Exit-RelayOrdner) und meldet einen Rest verständlich statt mit roter Ausnahme.

Hier mit den ECHTEN Funktionen aus uninstall.ps1. Unter Windows (CI-Job „Tests unter Windows“)
scheitert das Löschen ohne den Wechsel genau wie bei Alex; der komplette Lauf mit Dienst steht
in tests/installer_echt.ps1 (Schritt 16, samt Gegenprobe mit dem alten Skript).
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from conftest import WURZEL

UNINSTALL = WURZEL / "windows" / "uninstall.ps1"


def _ps() -> str | None:
    return shutil.which("powershell") or shutil.which("pwsh")


def _code() -> str:
    return UNINSTALL.read_text(encoding="utf-8-sig")


def _funktion(name: str) -> str:
    m = re.search(rf"^function {re.escape(name)}\b.*?^\}}", _code(), re.S | re.M)
    assert m, f"{name} fehlt in uninstall.ps1"
    return m.group(0)


def _lauf(tmp_path, rumpf: str) -> dict:
    skript = tmp_path / "t.ps1"
    skript.write_text(
        "Set-StrictMode -Version Latest\n$ErrorActionPreference = 'Stop'\n"
        + _funktion("Test-RelayUnter") + "\n" + _funktion("Exit-RelayOrdner") + "\n" + rumpf,
        encoding="utf-8-sig")
    umgebung = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    r = subprocess.run([_ps(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(skript)],
                       capture_output=True, text=True, timeout=120, env=umgebung, cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr + r.stdout
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not _ps(), reason="keine PowerShell vorhanden")
def test_verlaesst_installationsordner_und_loescht(tmp_path):
    inst = tmp_path / "exo-smtp-relay"
    (inst / "windows").mkdir(parents=True)
    (inst / "windows" / "uninstall.ps1").write_text("x")
    (inst / "data").mkdir()
    (inst / "data" / "settings.json").write_text("{}")
    e = _lauf(tmp_path, f'''
Set-Location -LiteralPath "{inst / 'windows'}"
[Environment]::CurrentDirectory = "{inst / 'windows'}"
$aus = Exit-RelayOrdner "{inst}"
$ort = (Get-Location).ProviderPath
$prozess = [Environment]::CurrentDirectory
Remove-Item -LiteralPath "{inst}" -Recurse -Force
ConvertTo-Json -Compress -InputObject ([ordered]@{{ Aus = $aus; Ort = $ort; Prozess = $prozess;
    Weg = -not (Test-Path -LiteralPath "{inst}") }})
''')
    assert os.path.normcase(e["Aus"].rstrip("\\/")) == os.path.normcase(str(tmp_path)), e
    assert os.path.normcase(e["Ort"].rstrip("\\/")) == os.path.normcase(str(tmp_path)), e
    assert os.path.normcase(e["Prozess"].rstrip("\\/")) == os.path.normcase(str(tmp_path)), e
    assert e["Weg"] is True, e


@pytest.mark.skipif(not _ps(), reason="keine PowerShell vorhanden")
def test_ausserhalb_bleibt_alles_wie_es_ist(tmp_path):
    """Kein Wechsel, wenn die Sitzung woanders steht — auch nicht im Nachbarn mit gleichem Präfix."""
    inst, nachbar = tmp_path / "exo-smtp-relay", tmp_path / "exo-smtp-relay-alt"
    inst.mkdir()
    nachbar.mkdir()
    e = _lauf(tmp_path, f'''
Set-Location -LiteralPath "{nachbar}"
[Environment]::CurrentDirectory = "{nachbar}"
$aus = Exit-RelayOrdner "{inst}"
ConvertTo-Json -Compress -InputObject ([ordered]@{{ Aus = $aus; Ort = (Get-Location).ProviderPath;
    Prozess = [Environment]::CurrentDirectory;
    Gross = (Test-RelayUnter "{str(inst).upper()}{os.sep}windows" "{inst}") }})
''')
    assert e["Aus"] == "", e
    assert os.path.normcase(e["Ort"]) == os.path.normcase(str(nachbar)), e
    assert os.path.normcase(e["Prozess"]) == os.path.normcase(str(nachbar)), e
    assert e["Gross"] is True, e          # Windows-Pfade: Groß/klein egal


def test_loeschen_nur_nach_dem_wechsel_und_ohne_rote_ausnahme():
    """Die Remove-Item-Aufrufe auf $InstallDir (der Hinweistext zählt nicht) stehen hinter Exit-RelayOrdner, laufen ohne beendenden
    Fehler, und ein Rest endet in einer Meldung mit eigenem Exit-Code statt in einer Ausnahme."""
    code = _code()
    loeschen = [m.start() for m in re.finditer(r"^\s*Remove-Item[^\n]*\$InstallDir", code, re.M)]
    # Zwei seit 0.2.67: der Versuch und der zweite nach dem Wegschieben geladener Programmdateien.
    assert len(loeschen) == 2, "Remove-Item auf $InstallDir: Versuch und Wiederholung erwartet"
    for pos in loeschen:
        zeile = code[pos:code.index("\n", pos)]
        assert "-ErrorAction SilentlyContinue" in zeile, zeile
    wechsel = code.find("Exit-RelayOrdner $InstallDir")
    assert 0 <= wechsel < loeschen[0], "Exit-RelayOrdner fehlt vor dem Löschen"
    rest = code[loeschen[-1]:]
    assert re.search(r"if \(Test-Path -LiteralPath \$InstallDir\) \{.*?noch in Benutzung.*?exit 3", rest, re.S), \
        "Rest nach dem Löschen wird nicht verständlich gemeldet"


def test_install_ps1_weist_lauf_aus_der_installation_ab():
    """Geschwister: install.ps1 aus der Installation selbst (Quelle = Ziel) verschöbe die eigene
    Quelle nach .install-alt\\. Die Abweisung steht NACH -NurDatenRechte (das ruft der Updater aus
    der Installation heraus auf) und VOR der Sicherung; echt geprüft in installer_echt.ps1 (16)."""
    code = (WURZEL / "windows" / "install.ps1").read_text(encoding="utf-8-sig")
    waechter = code.find("$quelleVoll.Equals($zielVoll, [StringComparison]::OrdinalIgnoreCase)")
    assert waechter > 0, "Abweisung Quelle = Ziel fehlt in install.ps1"
    assert code.find("if ($NurDatenRechte) {") < waechter < code.find("Backup-RelayFassung -Ziel $InstallDir"), \
        "Abweisung muss nach -NurDatenRechte und vor der Sicherung stehen"
    assert "laeuft aus der Installation selbst" in code[waechter:waechter + 400]


def test_prozesse_werden_auch_ohne_registrierten_dienst_beendet():
    """Abnahme 0.2.66-beta: Dienst schon entfernt, ein Python-Prozess hielt servicemanager.pyd →
    „Access denied“. Der Prozess-Schritt steht deshalb AUSSERHALB von `if ($dienst)` und VOR dem
    Löschen; Kriterium sind die geladenen Module (venv-python startet den Basis-Interpreter)."""
    from pathlib import Path
    ps = (Path(__file__).resolve().parent.parent / "windows" / "uninstall.ps1").read_text(encoding="utf-8-sig")
    schritt = ps.index('Write-Step "Prozesse aus $InstallDir"')
    dienst_ende = ps.index('Write-Ok "Kein Dienst ExoSmtpRelay registriert"')
    assert dienst_ende < schritt < ps.index('Write-Step "Loesche $InstallDir"') if 'Write-Step "Loesche $InstallDir"' in ps \
        else dienst_ende < schritt
    funktion = ps.split("function Get-RelayProzesse", 1)[1].split("\n}\n", 1)[0]
    assert "$p.Modules" in funktion and "$PID" in funktion


def test_geladene_programmdatei_wird_weggeschoben_nicht_der_halter_beendet():
    """Abnahme 0.2.66-beta: servicemanager.pyd blieb geladen (vermutlich Ereignisprotokoll). Ein
    Systemprozess darf nie beendet werden — nur Python; die Datei wird umbenannt (geht bei einer
    geladenen DLL) und beim Neustart gelöscht."""
    from pathlib import Path
    ps = (Path(__file__).resolve().parent.parent / "windows" / "uninstall.ps1").read_text(encoding="utf-8-sig")
    funktion = ps.split("function Get-RelayProzesse", 1)[1].split("\n}\n", 1)[0]
    assert '$p.ProcessName -notlike "python*"' in funktion
    block = ps.split("$geladen = ", 1)[1].split("exit 3", 1)[0]
    assert '".pyd", ".dll", ".exe"' in block and "Move-Item" in block and "MoveFileEx" in block
    assert block.index("Move-Item") < block.index("Remove-Item -LiteralPath $InstallDir")
