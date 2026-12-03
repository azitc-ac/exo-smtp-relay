"""Eintrag unter „Einstellungen → Apps“, damit Betreiber das Relay dort finden und entfernen können.

install.ps1 legt ihn an, uninstall.ps1 entfernt ihn — derselbe Schlüssel; der Dienst führt die
Version nach einem Update nach (das läuft nicht über install.ps1). Echt geprüft in
tests/installer_echt.ps1 (Abschnitt 16).
"""
import sys
import types
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

SCHLUESSEL_PS = r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ExoSmtpRelay"


def _ps(name: str) -> str:
    return (WURZEL / "windows" / name).read_text(encoding="utf-8-sig")


def test_anlegen_und_entfernen_derselbe_schluessel():
    import apps_eintrag
    install, uninstall = _ps("install.ps1"), _ps("uninstall.ps1")
    assert f'$appsSchluessel = "{SCHLUESSEL_PS}"' in install
    assert f'Remove-Item -Path "{SCHLUESSEL_PS}" -Recurse' in uninstall
    assert SCHLUESSEL_PS.split(":\\", 1)[1] == apps_eintrag.SCHLUESSEL, "Dienst schreibt einen anderen Schlüssel"


def test_deinstallieren_ueber_apps_fragt_nach_den_daten_und_wartet():
    install, uninstall = _ps("install.ps1"), _ps("uninstall.ps1")
    zeile = next(z for z in install.splitlines() if "UninstallString =" in z)
    assert "$deinstSkript" in zeile and "-AusApps" in zeile and "Read-Host" in zeile
    assert '$deinstSkript = Join-Path $InstallDir "windows\\uninstall.ps1"' in install
    assert "[switch]$AusApps" in uninstall
    frage = uninstall.split("if ($AusApps -and -not $RemoveData) {", 1)[1].split("}", 1)[0]
    assert "Read-Host" in frage and "$RemoveData = $true" in frage
    for n in ("NoModify", "NoRepair"):
        assert f'"{n}"' in install


class _Reg(types.SimpleNamespace):
    pass


def _winreg(werte: dict, vorhanden=True):
    w = types.ModuleType("winreg")
    w.HKEY_LOCAL_MACHINE, w.KEY_READ, w.KEY_SET_VALUE, w.REG_SZ = 1, 2, 4, 1

    class _K:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def oeffnen(*a):
        if not vorhanden:
            raise FileNotFoundError
        return _K()

    def lesen(_k, name):
        if name not in werte:
            raise FileNotFoundError
        return werte[name], 1
    w.OpenKey, w.QueryValueEx = oeffnen, lesen
    w.SetValueEx = lambda _k, name, _r, _t, wert: werte.__setitem__(name, wert)
    return w


def test_version_wird_nach_einem_update_nachgefuehrt(monkeypatch):
    import apps_eintrag
    import config
    werte = {"DisplayVersion": "0.2.66-beta"}
    monkeypatch.setitem(sys.modules, "winreg", _winreg(werte))
    monkeypatch.setattr(apps_eintrag.sys, "platform", "win32")
    monkeypatch.setattr(config, "VERSION", "0.2.67-beta")
    assert apps_eintrag.version_nachfuehren() is True and werte["DisplayVersion"] == "0.2.67-beta"
    assert apps_eintrag.version_nachfuehren() is False, "unverändert: nicht schreiben"


def test_ohne_installer_eintrag_wird_nichts_angelegt(monkeypatch):
    import apps_eintrag
    monkeypatch.setitem(sys.modules, "winreg", _winreg({}, vorhanden=False))
    monkeypatch.setattr(apps_eintrag.sys, "platform", "win32")
    assert apps_eintrag.version_nachfuehren() is False


def test_dienst_fuehrt_beim_start_nach():
    main_py = (WURZEL / "app" / "main.py").read_text(encoding="utf-8")
    assert "apps_eintrag.version_nachfuehren()" in main_py


def test_installer_nennt_deinstaller_mit_vollem_pfad_und_fremdadresse():
    """Die Ausgabe am Ende des Installers muss stimmen: „Entfernen: .\\uninstall.ps1“ führte ins Leere
    (im Paketordner gibt es das nicht), und nur http://localhost hilft anderen Rechnern nicht."""
    install = _ps("install.ps1")
    ende = "\n".join(z for z in install[install.rindex('Write-Host ""'):].splitlines() if not z.lstrip().startswith("#"))
    assert ".\\uninstall.ps1" not in ende
    assert "Join-Path $InstallDir 'windows\\uninstall.ps1'" in ende
    # Voller DNS-Name statt NetBIOS (Domäne, sonst PTR der eigenen Adresse, sonst Suffix).
    assert '"//$(Get-RechnerName)"' in ende and '"//$env:COMPUTERNAME"' not in ende
    funktion = install[install.index("function Get-RechnerName"):install.index('"//$(Get-RechnerName)"')]
    for teil in ("IPGlobalProperties", "DomainName", "GetHostEntry($adr)", "GetHostAddresses($ptr)",
                 "ConnectionSpecificSuffix", "return $kurz"):
        assert teil in funktion, teil
    assert "Get-NetIPConfiguration" not in funktion.split("#")[-1], "Get-NetIPConfiguration braucht unter PS 5.1 rund 8 s"
