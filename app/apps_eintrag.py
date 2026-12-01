"""Eintrag unter „Einstellungen → Apps“ (nur Windows): Version nachführen.

`install.ps1` legt HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\ExoSmtpRelay an,
`uninstall.ps1` entfernt ihn (Wunsch Alex, Abnahme 0.2.66-beta: deinstallieren wie jedes Programm).
Ein Update über die Oberfläche läuft NICHT über install.ps1 — ohne diesen Nachtrag zeigte „Apps“
weiter die alte Fassung. Der Dienst läuft als SYSTEM und darf den Schlüssel schreiben. Fehlt er
(kein Windows-Installer), passiert nichts: Angelegt wird er nur vom Installer.
"""
from __future__ import annotations

import logging
import sys

import config

log = logging.getLogger(__name__)

SCHLUESSEL = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\ExoSmtpRelay"


def version_nachfuehren() -> bool:
    """DisplayVersion = laufende Fassung. True, wenn geändert."""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SCHLUESSEL, 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            try:
                alt = winreg.QueryValueEx(k, "DisplayVersion")[0]
            except FileNotFoundError:
                alt = ""
            if alt == config.VERSION:
                return False
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, config.VERSION)
    except FileNotFoundError:
        return False
    except OSError as exc:
        log.warning("Eintrag unter Apps nicht nachgeführt: %s", exc)
        return False
    log.info("Eintrag unter Apps: Version %s → %s", alt or "–", config.VERSION)
    return True
