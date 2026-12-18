"""Feste Betriebsparameter — aus der Umgebung, mit plattformneutralen Vorgaben.

Der Dienst läuft an zwei Orten: im Container (Linux, amd64/arm64) und als
Windows-Dienst. Die Pfade dürfen deshalb nirgends als
Literal stehen — ein fester Containerpfad gälte sonst auch dort, wo es ihn
nicht gibt.

VORGABE FÜR DAS DATENVERZEICHNIS
--------------------------------
Ohne `DATA_DIR` liegt es NEBEN dem Anwendungsverzeichnis (`../data`). Das ist
der Ort, den der Windows-Installer anlegt; der Container
setzt `DATA_DIR=/app/data` ausdrücklich. Ein Vorgabewert wie `/app/data` liefe
unter Windows ins Leere und legte im besten Fall `C:\\app\\data` an.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


def _optional(name: str, default: str = "") -> str:
    # Ein GESETZTES, aber leeres Env-Var (docker-compose `${VAR:-}`) muss wie
    # „nicht gesetzt" gelten — sonst wird aus `int("")` ein Absturz beim Start.
    return os.environ.get(name) or default


DATA_DIR = _optional("DATA_DIR", str(APP_DIR.parent / "data"))

# ── Listener ──────────────────────────────────────────────────────────────────
SMTP_PORT = int(_optional("SMTP_PORT", "25"))
SMTP_BIND = _optional("SMTP_BIND", "0.0.0.0")
SUBMISSION_PORT = int(_optional("SUBMISSION_PORT", "587"))   # Einlieferung mit Login (Sende-Identitäten)
WEBUI_PORT = int(_optional("WEBUI_PORT", "8080"))
WEBUI_BIND = _optional("WEBUI_BIND", "0.0.0.0")

# TLS-Zertifikat des Dienstes (Let's Encrypt oder PFX-Import, nie selbstsigniert). Fehlt es,
# läuft die Oberfläche über HTTP und SMTP ohne STARTTLS (tls_cert-Docstring).
SMTP_TLS_CERT = _optional("SMTP_TLS_CERT", str(Path(DATA_DIR) / "certs" / "cert.pem"))
SMTP_TLS_KEY = _optional("SMTP_TLS_KEY", str(Path(DATA_DIR) / "certs" / "key.pem"))

# ── Web-UI ────────────────────────────────────────────────────────────────────
WEBUI_PASSWORD = _optional("WEBUI_PASSWORD", "admin")

# ── PowerShell ────────────────────────────────────────────────────────────────
# Das Exchange-Online-Modul läuft unter PowerShell 7 (`pwsh`, Container und
# Linux) UND unter Windows PowerShell 5.1 (`powershell.exe`). Bevorzugt wird
# pwsh; fehlt es, greift unter Windows die eingebaute 5.1. `PWSH` in der
# Umgebung schlägt beides.
def _powershell() -> str:
    eigen = _optional("PWSH")
    if eigen:
        return eigen
    if shutil.which("pwsh"):
        return "pwsh"
    if sys.platform == "win32" and shutil.which("powershell"):
        return "powershell"
    return "pwsh"                      # fehlt es, sagt es der Aufruf deutlich


PWSH = _powershell()


def pwsh_aufruf() -> list[str]:
    """DER Anfang jedes PowerShell-Aufrufs des Relays (exo_setup, exo_mailboxes) — eine Stelle.

    Unter Linux protokolliert pwsh „verdächtige“ Skriptblöcke selbsttätig nach syslog. Beim Laden des
    Exchange-Moduls landet so dessen kompletter Quelltext im Journal (mehrere MB je Abruf).
    Eine eigene Einstellungsdatei schaltet das Skriptblock-Logging
    AUSDRÜCKLICH ab (laut Microsoft unterbleibt dann auch das automatische Protokollieren) und lässt
    nur Fehler ins Log. Windows PowerShell 5.1 kennt -SettingsFile nicht — dort unverändert."""
    basis = [PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    if sys.platform == "win32" or Path(PWSH).name.lower().startswith("powershell"):
        return basis
    datei = Path(DATA_DIR) / "powershell.config.json"
    inhalt = ('{"LogLevel": "Error", "PowerShellPolicies": {"ScriptBlockLogging": '
              '{"EnableScriptBlockLogging": false, "EnableScriptBlockInvocationLogging": false}}}\n')
    try:
        if not datei.exists() or datei.read_text(encoding="utf-8") != inhalt:
            datei.parent.mkdir(parents=True, exist_ok=True)
            datei.write_text(inhalt, encoding="utf-8")
        return [PWSH, "-SettingsFile", str(datei), *basis[1:]]
    except OSError:
        return basis

# ── Startwerte für settings.json (nur beim allerersten Start) ─────────────────
_ENV_SEEDS: dict = {
    "LOG_LEVEL": _optional("LOG_LEVEL", "INFO").upper(),
    "WEBUI_USERNAME": _optional("WEBUI_USERNAME", "admin"),
    "EXO_SMARTHOST": _optional("EXO_SMARTHOST", ""),
    "TENANT_DOMAIN": _optional("TENANT_DOMAIN", ""),
    "CLIENT_ID": _optional("CLIENT_ID", ""),
}


# ── Version ───────────────────────────────────────────────────────────────────
def _read_version() -> str:
    for path in (APP_DIR / "VERSION", APP_DIR.parent / "VERSION"):
        try:
            return path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            continue
    return "dev"


VERSION = _read_version()



def _dns_app_basisname() -> str:
    """Name der DNS-App in Entra ohne Zusatz (azure_dns_app.basisname): der Name der Haupt-App, wie
    sie angelegt wurde (APP_NAME), sonst wie sie heißen würde (setup_wizard.app_name)."""
    import settings_store
    import setup_wizard
    return settings_store.get("APP_NAME") or setup_wizard.app_name()


DNS_APP_BASISNAME = _dns_app_basisname
