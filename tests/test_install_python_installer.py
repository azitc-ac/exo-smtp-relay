"""install.ps1 auf einem frisch aufgesetzten Server: Beim ersten Start läuft die Windows-Wartung und hält den
Windows Installer (Mutex Global\\_MSIExecute). Der Python-Installer scheiterte dann mit Exit 1603 („Failed to grab
execution mutex“). Jetzt wartet install.ps1, solange der Installer belegt ist (mit Obergrenze und Fortschrittszeile),
wiederholt bei 1618 bzw. 1603 mit Mutex-Meldung genau einmal, und nutzt ein vorhandenes Python nur, wenn auch pip
läuft. Die Funktionen laufen hier in PowerShell mit nachgebauten Bausteinen; der echte Durchlauf auf Windows steht im
CI-Job „Installer echt“."""
import re
import shutil
import subprocess

import pytest

from conftest import WURZEL
from ps_lauf import ps_run

INSTALL = WURZEL / "windows" / "install.ps1"


def _ps() -> str | None:
    return shutil.which("powershell") or shutil.which("pwsh")


pytestmark = pytest.mark.skipif(_ps() is None, reason="PowerShell fehlt")


def _code() -> str:
    return INSTALL.read_text(encoding="utf-8-sig")


def _funktion(name: str, code: str | None = None) -> str:
    m = re.search(rf"^function {re.escape(name)}\b.*?^\}}", code if code is not None else _code(), re.S | re.M)
    assert m, f"{name} fehlt in install.ps1"
    return m.group(0)


def _lauf(skript: str, code: str | None = None) -> list[str]:
    """Führt die Funktionen aus install.ps1 mit den Bausteinen aus `skript` aus; liefert die Ausgabezeilen."""
    teile = "\n".join(_funktion(n, code) for n in (
        "Wait-RelayInstallerFrei", "Test-RelayInstallerMutexFehler", "Install-RelayPython", "Test-RelayPythonHeil"))
    r = ps_run([_ps(), "-NoProfile", "-NonInteractive", "-Command", teile + "\n" + skript],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return [z for z in r.stdout.splitlines() if z.strip()]


STUBS = r'''
$ErrorActionPreference = "Stop"
$script:schlaf = 0; $script:meldungen = @()
function Start-Sleep { param([int]$Seconds) $script:schlaf += $Seconds }
function Write-Warn($m) { $script:meldungen += "WARN: $m" }
function Write-Ok($m)   { $script:meldungen += "OK: $m" }
function Write-Host { param([Parameter(ValueFromRemainingArguments)]$x, $ForegroundColor) $script:meldungen += "HOST: $x" }
'''


def test_wartet_bis_der_windows_installer_frei_ist_und_meldet_fortschritt():
    aus = _lauf(STUBS + r'''
$script:n = 0
function Test-RelayInstallerBelegt { $script:n++; return ($script:n -le 8) }   # belegt bis zur 8. Abfrage
$r = Wait-RelayInstallerFrei -MaxSekunden 600 -TaktSekunden 5
"ERGEBNIS=$r SCHLAF=$($script:schlaf)"
$script:meldungen
''')
    assert "ERGEBNIS=True SCHLAF=40" in aus, aus       # 8 Pausen à 5 s
    assert any("ist belegt" in z for z in aus), aus
    assert any("noch belegt (30 s von 600 s)" in z for z in aus), "Fortschrittszeile alle 30 s"
    assert any("ist frei" in z for z in aus)


def test_obergrenze_der_wartezeit_dann_wird_es_trotzdem_versucht():
    aus = _lauf(STUBS + r'''
function Test-RelayInstallerBelegt { return $true }
$r = Wait-RelayInstallerFrei -MaxSekunden 20 -TaktSekunden 5
"ERGEBNIS=$r SCHLAF=$($script:schlaf)"
$script:meldungen
''')
    assert "ERGEBNIS=False SCHLAF=20" in aus, aus
    assert any("versuche es trotzdem" in z for z in aus)


def test_ohne_belegung_wird_nicht_gewartet():
    aus = _lauf(STUBS + r'''
function Test-RelayInstallerBelegt { return $false }
$r = Wait-RelayInstallerFrei
"ERGEBNIS=$r SCHLAF=$($script:schlaf)"
''')
    assert "ERGEBNIS=True SCHLAF=0" in aus, aus


INSTALLER_STUBS = STUBS + r'''
$RelayPythonInstaller = @{ Datei = "python.exe"; Signierer = "Python Software Foundation" }
function Test-RelayDatei { }
function Wait-RelayInstallerFrei { param($MaxSekunden, $TaktSekunden) $script:gewartet++; return $true }
$script:gewartet = 0; $script:starts = 0
function Start-Process {
    param($FilePath, [switch]$Wait, [switch]$PassThru, $ArgumentList)
    $script:starts++
    $logpfad = ($ArgumentList[($ArgumentList.IndexOf("/log") + 1)]).Trim('"')
    $code, $text = $script:antworten[$script:starts - 1]
    if ($text) { Set-Content -LiteralPath $logpfad -Value $text }
    return [pscustomobject]@{ ExitCode = $code }
}
function Probe([object[]]$antworten) {
    $script:antworten = $antworten; $script:starts = 0; $script:gewartet = 0
    try { Install-RelayPython "x.exe"; $ausgang = "ok" } catch { $ausgang = "FEHLER: $($_.Exception.Message)" }
    "$ausgang STARTS=$($script:starts) WARTEN=$($script:gewartet)"
}
'''
MUTEX = "MSI (s) Failed to grab execution mutex. System error 258"


@pytest.mark.parametrize("antworten, erwartet", [
    ('@(,@(0,""))', "ok STARTS=1 WARTEN=1"),
    ('@(,@(3010,""))', "ok STARTS=1 WARTEN=1"),
    (f'@(@(1603,"{MUTEX}"),@(0,""))', "ok STARTS=2 WARTEN=2"),                       # Mutex-Meldung: einmal wiederholt
    ('@(@(1603,"Error 0x80070652: Another installation is in progress"),@(0,""))', "ok STARTS=2 WARTEN=2"),
    ('@(@(1618,""),@(0,""))', "ok STARTS=2 WARTEN=2"),                                # 1618: andere Installation läuft
    ('@(,@(1603,"irgendein anderer Fehler"))', "FEHLER: Python-Installer: Exit 1603 STARTS=1 WARTEN=1"),   # nicht wiederholt
    ('@(,@(1,""))', "FEHLER: Python-Installer: Exit 1 STARTS=1 WARTEN=1"),
    (f'@(@(1603,"{MUTEX}"),@(1603,"{MUTEX}"))', "FEHLER: Python-Installer: Exit 1603 STARTS=2 WARTEN=2"),  # nur einmal
])
def test_python_installer_wiederholt_nur_bei_belegtem_windows_installer_und_nur_einmal(antworten, erwartet):
    aus = _lauf(INSTALLER_STUBS + f"Probe {antworten}\n")
    assert erwartet in aus, aus


def test_gegenprobe_ohne_wiederholung_scheitert_der_erste_lauf_wie_auf_dem_frischen_server():
    """Baut man die Wiederholung zurück, endet der Mutex-Fall mit Exit 1603 — der Fehler vom frisch aufgesetzten
    Server."""
    alt = _code().replace("if ($versuch -lt 2 -and $belegt) {", "if ($false) {")
    assert alt != _code()
    aus = _lauf(INSTALLER_STUBS + f'Probe @(@(1603,"{MUTEX}"),@(0,""))\n', code=alt)
    assert any(z.startswith("FEHLER: Python-Installer: Exit 1603") for z in aus), aus


def test_installer_wird_mit_protokolldatei_gestartet_und_der_pfad_ist_in_anfuehrungszeichen():
    # Ohne Protokoll ließe sich der Mutex-Fall (1603) nicht von anderen Fehlern unterscheiden; Pfade können Leerzeichen haben.
    f = _funktion("Install-RelayPython")
    assert '"/log", "`"$log`""' in f, f


def _echtes_python_mit_pip() -> str:
    """Das Python dieses Testlaufs. Ein nachgebautes Skript ginge unter Windows nicht (kein ausführbares Programm ohne
    Endung); mit dem echten Python prüft der Test dort wirklich `python -m pip --version`."""
    import sys
    r = subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        pytest.skip("pip fehlt im Python dieses Testlaufs")
    return sys.executable


def test_python_mit_funktionierendem_pip_ist_heil():
    exe = _echtes_python_mit_pip()
    aus = _lauf(f"$r = Test-RelayPythonHeil '{exe}' @()\n\"HEIL=$r\"\n")
    assert "HEIL=True" in aus, aus


def test_python_ohne_funktionierendes_pip_ist_nicht_heil():
    """Der Zusatz lässt das echte Python mit Exit 1 enden, wie es ein Python mit kaputtem pip täte."""
    exe = _echtes_python_mit_pip()
    aus = _lauf(f"$r = Test-RelayPythonHeil '{exe}' @('-c', 'import sys; sys.exit(1)')\n\"HEIL=$r\"\n")
    assert "HEIL=False" in aus, aus


def test_die_pruefung_ruft_pip_mit_der_versionsabfrage_auf():
    f = _funktion("Test-RelayPythonHeil")
    assert '@("-m", "pip", "--version")' in f, f


def test_die_suche_und_die_installation_nehmen_nur_ein_heiles_python():
    code = _code()
    suche = code[code.index("# -- Python finden oder installieren"):code.index('Write-Ok "Python: $PythonExe"')]
    assert "Test-RelayPythonHeil $k.Exe $k.Args" in suche, "gefundenes Python: pip muss laufen"
    assert "-not (Test-RelayPythonHeil $PythonExe @())" in suche, "frisch installiertes Python: pip muss laufen"
    assert "In 'Apps und Features' Python reparieren" in suche


def test_der_python_installer_wird_erst_nach_dem_warten_gestartet():
    f = _funktion("Install-RelayPython")
    assert f.index("Wait-RelayInstallerFrei") < f.index("Start-Process")
