"""Windows-Installer: Ports vor der Installation prüfen, Ausweichport erfragen.

Die ECHTEN Funktionen aus windows/install.ps1 laufen gegen Nachbauten von Get-NetTCPConnection, Get-Process, Read-Host.
Diese Tests MÜSSEN fehlschlagen, wenn:
  - ein belegter Port nicht gemeldet wird (mit dem Namen des belegenden Prozesses),
  - unbeaufsichtigt still ein anderer Port vergeben statt abgebrochen wird,
  - der eigene laufende Dienst als Belegung gilt,
  - die Wahl nicht in Dienst-Umgebung und Firewall-Regeln ankommt.
"""
import re
import shutil

import pytest

from conftest import WURZEL
from ps_lauf import ps_run

INSTALL = WURZEL / "windows" / "install.ps1"
_PS = shutil.which("pwsh") or shutil.which("powershell")

MOCKS = r'''
function Write-Warn($t) { Write-Host "WARN: $t" }
function Write-Ok($t) { Write-Host "OK: $t" }
$global:Belegt = @{}      # Port -> @{Pid; Name}
$global:Antworten = New-Object System.Collections.Queue
function Get-NetTCPConnection {
    param([int]$LocalPort, $State, $ErrorAction)
    if ($global:Belegt.ContainsKey($LocalPort)) { [pscustomobject]@{ LocalPort = $LocalPort; OwningProcess = $global:Belegt[$LocalPort].Pid } }
}
function Get-Process {
    param([int]$Id, $ErrorAction)
    foreach ($v in $global:Belegt.Values) { if ($v.Pid -eq $Id) { return [pscustomobject]@{ ProcessName = $v.Name; Path = $(if ($v.ContainsKey('Path')) { $v.Path } else { '' }) } } }
}
$global:Prozesse = @{}     # PID -> @{Eltern; Befehl}
function Get-CimInstance {
    param($ClassName, $Filter, $ErrorAction)
    $id = [int]($Filter -replace '\D', '')
    if ($global:Prozesse.ContainsKey($id)) { [pscustomobject]@{ ProcessId = $id; ParentProcessId = $global:Prozesse[$id].Eltern; CommandLine = $global:Prozesse[$id].Befehl } }
}
function Read-Host($p) { if ($global:Antworten.Count -eq 0) { return "" } return $global:Antworten.Dequeue() }
'''


def _ps():
    return shutil.which("pwsh") or shutil.which("powershell")


def _funktion(name):
    m = re.search(rf"^function {re.escape(name)}\b.*?^\}}", INSTALL.read_text(encoding="utf-8-sig"), re.S | re.M)
    assert m, f"{name} fehlt in install.ps1"
    return m.group(0)


def _lauf(tmp_path, text):
    skript = tmp_path / "t.ps1"
    funcs = _funktion("Test-RelayEigenerProzess") + "\n" + _funktion("Get-RelayPortBelegung") + "\n" + _funktion("Resolve-RelayPort") + "\n"
    skript.write_text("Set-StrictMode -Version Latest\n$ErrorActionPreference = 'Stop'\n" + MOCKS + funcs + text,
                      encoding="utf-8-sig")
    r = ps_run([_ps(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(skript)],
                       capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


pytestmark = pytest.mark.skipif(not _ps(), reason="keine PowerShell (pwsh/powershell) vorhanden")


def test_freier_port_bleibt_ohne_nachfrage(tmp_path):
    rc, aus = _lauf(tmp_path, 'Write-Output "ERG: $(Resolve-RelayPort "SMTP" 25 25 @() 0 $null $true)"')
    assert rc == 0 and "ERG: 25" in aus and "WARN" not in aus


def test_belegter_port_nennt_den_prozess_und_fragt_nach_ausweichport(tmp_path):
    rc, aus = _lauf(tmp_path, '$global:Belegt[25] = @{Pid=4321; Name="exim"}\n$global:Antworten.Enqueue("2525")\n'
                              'Write-Output "ERG: $(Resolve-RelayPort "SMTP" 25 25 @() 0 $null $false)"')
    assert rc == 0, aus
    assert "belegt von: exim (PID 4321)" in aus
    assert "Weiche oder einen Proxy" in aus
    assert "ERG: 2525" in aus


def test_ausweichport_der_selbst_belegt_ist_wird_abgelehnt_und_nochmal_gefragt(tmp_path):
    rc, aus = _lauf(tmp_path, '$global:Belegt[25] = @{Pid=1; Name="a"}\n$global:Belegt[2525] = @{Pid=2; Name="b"}\n'
                              '$global:Antworten.Enqueue("2525"); $global:Antworten.Enqueue("2526")\n'
                              'Write-Output "ERG: $(Resolve-RelayPort "SMTP" 25 25 @() 0 $null $false)"')
    assert rc == 0 and "Port 2525 ist ebenfalls belegt von: b" in aus and "ERG: 2526" in aus


def test_unbeaufsichtigt_bricht_ab_statt_still_auszuweichen(tmp_path):
    rc, aus = _lauf(tmp_path, '$global:Belegt[25] = @{Pid=4321; Name="exim"}\n$global:Antworten.Enqueue("2525")\n'
                              'try { Resolve-RelayPort "SMTP" 25 25 @() 0 $null $true } catch { Write-Host "FEHLER: $($_.Exception.Message)"; exit 3 }')
    assert rc == 3
    assert "belegt von exim" in aus and "vergibt der Installer keinen Ausweichport" in aus


def test_leere_antwort_bricht_ab(tmp_path):
    rc, aus = _lauf(tmp_path, '$global:Belegt[25] = @{Pid=4321; Name="exim"}\nResolve-RelayPort "SMTP" 25 25 @() 0 $null $false')
    assert rc != 0 and "Abgebrochen" in aus


def test_der_eigene_dienst_gilt_nicht_als_belegung(tmp_path):
    rc, aus = _lauf(tmp_path, '$global:Belegt[25] = @{Pid=777; Name="pythonservice"}\n'
                              'Write-Output "ERG: $(Resolve-RelayPort "SMTP" 25 25 @() 777 '' $true)"')
    assert rc == 0 and "ERG: 25" in aus


def test_ausweichport_darf_kein_anderer_port_des_relays_sein(tmp_path):
    rc, aus = _lauf(tmp_path, '$global:Belegt[587] = @{Pid=9; Name="x"}\n$global:Antworten.Enqueue("25"); $global:Antworten.Enqueue("1587")\n'
                              'Write-Output "ERG: $(Resolve-RelayPort "Login" 587 587 @(25) 0 $null $false)"')
    assert rc == 0 and "schon für einen anderen Zweck" in aus and "ERG: 1587" in aus


def test_wahl_kommt_in_dienstumgebung_und_firewall_an():
    code = INSTALL.read_text(encoding="utf-8-sig")
    assert '"SMTP_PORT=$SmtpPort"' in code and '"SUBMISSION_PORT=$SubmissionPort"' in code
    assert "Sync-RelayFirewall -WebPort $WebPort -SmtpPort $SmtpPort" in code
    assert "Sync-RelayFirewall587 -Port $SubmissionPort" in code
    # Die Prüfung läuft VOR dem Anhalten des Dienstes.
    assert code.index("Resolve-RelayPort \"SMTP-Einlieferung\"") < code.index('Write-Step "Halte laufenden Dienst an"')


def test_relay_prozess_unter_installdir_gilt_nicht_als_belegung(tmp_path):
    """Der Dienst startet das Relay als eigenen python.exe unter InstallDir (andere PID als der Dienst selbst)."""
    rc, aus = _lauf(tmp_path, r"""$global:Belegt[25] = @{Pid=7376; Name="python"; Path="C:\ProgramData\exo-smtp-relay\venv\Scripts\python.exe"}
Write-Output "ERG: $(Resolve-RelayPort "SMTP" 25 25 @() 0 'C:\ProgramData\exo-smtp-relay' $true)" """)
    assert rc == 0 and "ERG: 25" in aus and "WARN" not in aus


def test_fremdes_python_ausserhalb_installdir_ist_eine_belegung(tmp_path):
    rc, aus = _lauf(tmp_path, r"""$global:Belegt[25] = @{Pid=7376; Name="python"; Path="C:\Python312\python.exe"}
try { Resolve-RelayPort "SMTP" 25 25 @() 0 'C:\ProgramData\exo-smtp-relay' $true } catch { Write-Host "FEHLER: $($_.Exception.Message)"; exit 3 }""")
    assert rc == 3 and "belegt von python (PID 7376)" in aus


def test_aehnlicher_ordnername_zaehlt_nicht_als_installdir(tmp_path):
    rc, aus = _lauf(tmp_path, r"""$global:Belegt[25] = @{Pid=7376; Name="python"; Path="C:\ProgramData\exo-smtp-relay-fremd\python.exe"}
try { Resolve-RelayPort "SMTP" 25 25 @() 0 'C:\ProgramData\exo-smtp-relay' $true } catch { Write-Host "FEHLER: $($_.Exception.Message)"; exit 3 }""")
    assert rc == 3


def test_kindprozess_des_dienstes_gilt_nicht_als_belegung(tmp_path):
    """Das venv-python.exe startet den Basis-Interpreter als Kind: anderer Pfad, andere PID, Nachkomme des Dienstes."""
    rc, aus = _lauf(tmp_path, r"""$global:Belegt[25] = @{Pid=6852; Name="python"; Path="C:\hostedtoolcache\Python\python.exe"}
$global:Prozesse[6852] = @{Eltern=6000; Befehl="python.exe -X utf8 x.py"}
$global:Prozesse[6000] = @{Eltern=700; Befehl="python.exe"}
Write-Output "ERG: $(Resolve-RelayPort "SMTP" 25 25 @() 700 'C:\ProgramData\exo-smtp-relay' $true)" """.replace("\\\\", "\\"))
    assert rc == 0 and "ERG: 25" in aus and "WARN" not in aus


def test_installdir_in_der_befehlszeile_gilt_als_eigen(tmp_path):
    rc, aus = _lauf(tmp_path, r"""$global:Belegt[25] = @{Pid=6852; Name="python"; Path="C:\hostedtoolcache\Python\python.exe"}
$global:Prozesse[6852] = @{Eltern=1; Befehl='"C:\hostedtoolcache\Python\python.exe" "C:\ProgramData\exo-smtp-relay\app\main.py"'}
Write-Output "ERG: $(Resolve-RelayPort "SMTP" 25 25 @() 0 'C:\ProgramData\exo-smtp-relay' $true)" """.replace("\\\\", "\\"))
    assert rc == 0 and "ERG: 25" in aus


def test_fremder_prozess_mit_anderem_elternprozess_ist_eine_belegung(tmp_path):
    rc, aus = _lauf(tmp_path, r"""$global:Belegt[25] = @{Pid=6852; Name="python"; Path="C:\Python\python.exe"}
$global:Prozesse[6852] = @{Eltern=4; Befehl="python.exe mail.py"}
$global:Prozesse[4] = @{Eltern=0; Befehl=""}
try { Resolve-RelayPort "SMTP" 25 25 @() 700 'C:\ProgramData\exo-smtp-relay' $true } catch { Write-Host "FEHLER: $($_.Exception.Message)"; exit 3 }""".replace("\\\\", "\\"))
    assert rc == 3 and "belegt von python (PID 6852)" in aus


# -- Firewall-Regelname folgt dem tatsächlichen Port ------------------------------------------------
def _fw_smtp(tmp_path, bestand: str, aufruf: str) -> list[dict]:
    import json as _json
    from test_windows_587 import _funktion as _fn, _ps_lauf
    from test_windows_upgrade_meldungen import _MOCKS as _FW
    aus = _ps_lauf(tmp_path, _FW + _fn("Rename-RelayFirewallRegel") + _fn("Sync-RelayFirewall") + "\n" + bestand
                   + aufruf + "\nConvertTo-Json -Compress -InputObject @($global:Regeln | Sort-Object DisplayName | "
                     "Select-Object DisplayName, LocalPort, RemoteAddress, Profile, Enabled)\n")
    return _json.loads(aus)


@pytest.mark.skipif(not _PS, reason="keine PowerShell")
def test_ausweichport_benennt_smtp_regel_nach_dem_port(tmp_path):
    erg = _fw_smtp(tmp_path, "", "Sync-RelayFirewall -WebPort 8443 -SmtpPort 2525")
    assert [r["DisplayName"] for r in erg] == ["EXO SMTP Relay - SMTP 2525", "EXO SMTP Relay - Web 8443"]
    assert erg[0]["LocalPort"] == "2525"


@pytest.mark.skipif(not _PS, reason="keine PowerShell")
def test_upgrade_benennt_alte_smtp_regel_um_und_behaelt_einschraenkung(tmp_path):
    bestand = ('Regel "s25" "EXO SMTP Relay - SMTP 25" 25 "10.0.0.0/8" "Domain" "True"\n'
               'Regel "w" "EXO SMTP Relay - Web 8443" 8443 "Any" "Any" "True"\n')
    erg = _fw_smtp(tmp_path, bestand, "Sync-RelayFirewall -WebPort 8443 -SmtpPort 2525 -AltSmtpPort 25")
    smtp = [r for r in erg if " - SMTP " in r["DisplayName"]]
    assert smtp == [{"DisplayName": "EXO SMTP Relay - SMTP 2525", "LocalPort": "2525",
                     "RemoteAddress": "10.0.0.0/8", "Profile": "Domain", "Enabled": "True"}]


@pytest.mark.skipif(not _PS, reason="keine PowerShell")
def test_rueckkehr_auf_port_25_findet_die_regel_unter_dem_alten_port_namen(tmp_path):
    bestand = 'Regel "s" "EXO SMTP Relay - SMTP 2525" 2525 "Any" "Any" "True"\n'
    erg = _fw_smtp(tmp_path, bestand, "Sync-RelayFirewall -WebPort 8443 -SmtpPort 25 -AltSmtpPort 2525")
    assert [r["DisplayName"] for r in erg if " - SMTP " in r["DisplayName"]] == ["EXO SMTP Relay - SMTP 25"]


def test_registry_zugriff_prueft_den_dienstschluessel_vorher():
    code = INSTALL.read_text(encoding="utf-8-sig")
    assert code.count('Get-ItemProperty "HKLM:\\SYSTEM\\CurrentControlSet\\Services\\ExoSmtpRelay"') == 2
    for m in re.finditer(r'Get-ItemProperty "HKLM:\\SYSTEM\\CurrentControlSet\\Services\\ExoSmtpRelay"', code):
        assert "Test-Path \"HKLM:\\SYSTEM\\CurrentControlSet\\Services\\ExoSmtpRelay\"" in code[max(0, m.start() - 260):m.start()]
