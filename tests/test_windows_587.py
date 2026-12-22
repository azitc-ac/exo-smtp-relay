"""Windows: Port 587 (Sende-Identitäten) und der Schlüsselordner `schluessel\\`.

Die ECHTEN Funktionen aus windows/install.ps1 laufen gegen Nachbauten der Cmdlets (pwsh, auch unter Linux/macOS).
Diese Tests MÜSSEN fehlschlagen, wenn:
  - die Firewall-Regel für Port 587 fehlt oder bei der Installation nicht angelegt wird,
  - eine vorhandene, eingeschränkte Regel für 587 überschrieben würde,
  - der Ordner `schluessel\\` nicht angelegt und gehärtet wird (Installation UND Updater-Aufruf `-NurDatenRechte`),
  - die Härtung für `schluessel\\` eine andere wäre als die für `data\\` (nur SYSTEM und Administratoren).
"""
import json
import re
import shutil

import pytest

from conftest import WURZEL
from test_windows_data_acl import _alle_funktionen, _MOCKS as _ACL_MOCKS, _MOCK_HILFEN, _BESTAND as _ACL_BESTAND, _AUSGABE
from test_windows_upgrade_meldungen import _MOCKS as _FW_MOCKS
from ps_lauf import ps_run

INSTALL = WURZEL / "windows" / "install.ps1"


def _ps() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def _funktion(name: str) -> str:
    m = re.search(rf"^function {re.escape(name)}\b.*?^\}}", INSTALL.read_text(encoding="utf-8-sig"), re.S | re.M)
    assert m, f"{name} fehlt in install.ps1"
    return m.group(0)


def _ps_lauf(tmp_path, text: str) -> str:
    skript = tmp_path / "t.ps1"
    skript.write_text("Set-StrictMode -Version Latest\n$ErrorActionPreference = 'Stop'\n" + text, encoding="utf-8-sig")
    r = ps_run([_ps(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(skript)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr + r.stdout
    return r.stdout.strip().splitlines()[-1]


def _firewall587(tmp_path, bestand: str = "", aufruf: str = "Sync-RelayFirewall587") -> list[dict]:
    aus = _ps_lauf(tmp_path, _FW_MOCKS + _funktion("Rename-RelayFirewallRegel") + _funktion("Sync-RelayFirewall587")
                   + "\n" + bestand + aufruf + "\nConvertTo-Json -Compress -InputObject @($global:Regeln | "
                     "Select-Object DisplayName, LocalPort, RemoteAddress, Profile, Enabled)\n")
    return json.loads(aus)


@pytest.mark.skipif(not _ps(), reason="keine PowerShell (pwsh/powershell) vorhanden")
def test_erstinstallation_legt_die_regel_fuer_587_an(tmp_path):
    assert _firewall587(tmp_path) == [{"DisplayName": "EXO SMTP Relay - SMTP 587", "LocalPort": "587",
                                       "RemoteAddress": "Any", "Profile": "Any", "Enabled": "True"}]


@pytest.mark.skipif(not _ps(), reason="keine PowerShell (pwsh/powershell) vorhanden")
def test_vorhandene_regel_fuer_587_bleibt_unveraendert(tmp_path):
    bestand = 'Regel "s587" "EXO SMTP Relay - SMTP 587" 587 "10.0.0.0/8" "Domain" "False"\n'
    assert _firewall587(tmp_path, bestand) == [{"DisplayName": "EXO SMTP Relay - SMTP 587", "LocalPort": "587",
                                                "RemoteAddress": "10.0.0.0/8", "Profile": "Domain", "Enabled": "False"}]


def test_installer_ruft_die_regel_im_firewall_schritt_auf():
    code = INSTALL.read_text(encoding="utf-8-sig")
    block = code.split('Write-Step "Firewall-Regeln"', 1)[1].split("# -- Ports frei?", 1)[0]
    assert "Sync-RelayFirewall -WebPort $WebPort" in block and "Sync-RelayFirewall587" in block
    assert "-not $SkipFirewall" in code.split('Write-Step "Firewall-Regeln"', 1)[0][-200:]


@pytest.mark.skipif(not _ps(), reason="keine PowerShell (pwsh/powershell) vorhanden")
def test_schluesselordner_bekommt_dieselbe_haertung_wie_data(tmp_path):
    funktionen = _alle_funktionen()
    skript = (funktionen + _ACL_MOCKS + _MOCK_HILFEN + _ACL_BESTAND["fremd"]
              + 'Set-RelayDataAcl -Pfad "C:\\d" -Bezeichnung "schluessel"\n' + _AUSGABE)
    e = json.loads(_ps_lauf(tmp_path, skript))
    assert e["Acls"]["C:\\d"] == {"Geschuetzt": True, "Explizit": ["S-1-5-18 Allow FullControl", "S-1-5-32-544 Allow FullControl"], "Geerbt": 0}
    assert e["Meldungen"][-1].startswith("OK: schluessel\\ nur für SYSTEM und Administratoren lesbar"), e["Meldungen"]


def test_installer_und_updater_haerten_schluessel_wie_data():
    code = INSTALL.read_text(encoding="utf-8-sig")
    funktion = _funktion("Set-RelaySchluesselAcl")
    assert 'Join-Path $InstallDir "schluessel"' in funktion and "New-Item -ItemType Directory" in funktion
    assert 'Set-RelayDataAcl -Pfad $pfad -Bezeichnung "schluessel"' in funktion
    rest = code.replace(funktion, "")
    assert rest.count("Set-RelaySchluesselAcl -InstallDir $InstallDir") == 2, "Installation UND -NurDatenRechte (Updater)"
    nur = rest.split("if ($NurDatenRechte) {", 1)[1].split("exit 0", 1)[0]
    assert "Set-RelaySchluesselAcl" in nur
    inst = rest.split('Write-Step "Setze Rechte auf data\\"\n', 1)[1].split("ExchangeOnlineManagement", 1)[0]
    assert "Set-RelayDataAcl -Pfad $dataDir" in inst and "Set-RelaySchluesselAcl" in inst
    assert inst.index("Set-RelayDataAcl -Pfad $dataDir") < inst.index("Set-RelaySchluesselAcl")


@pytest.mark.skipif(not _ps(), reason="keine PowerShell (pwsh/powershell) vorhanden")
def test_ausweichport_587_benennt_die_regel_nach_dem_port_und_ersetzt_die_alte(tmp_path):
    bestand = 'Regel "s587" "EXO SMTP Relay - SMTP 587" 587 "10.0.0.0/8" "Domain" "False"\n'
    assert _firewall587(tmp_path, bestand, "Sync-RelayFirewall587 -Port 2587 -AltPort 587") == [
        {"DisplayName": "EXO SMTP Relay - SMTP 2587", "LocalPort": "2587", "RemoteAddress": "10.0.0.0/8",
         "Profile": "Domain", "Enabled": "False"}]
