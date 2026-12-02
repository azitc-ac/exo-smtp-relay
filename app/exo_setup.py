"""Exchange Online per PowerShell: Verbindung prüfen, Inbound-Connector anlegen.

Alles hier läuft ausserhalb des Mailpfads, auf Knopfdruck aus der Oberfläche,
und dauert Sekunden bis eine Minute (Modul laden, anmelden). Die Skripte
liegen unter `scripts/` und sind PowerShell-5.1-tauglich, weil sie unter
Windows auch in der eingebauten Shell laufen müssen.

WARUM IP ODER ZERTIFIKAT
------------------------
Ein Inbound-Connector erkennt den Absender entweder am TLS-Zertifikat
(`TlsSenderCertificateName`) oder an der Quelladresse (`SenderIPAddresses`).
Exchange Online akzeptiert für die Zertifikatsvariante nur Zertifikate einer
öffentlichen CA. Wer keines hat, nimmt
die Adressvariante; die braucht eine feste öffentliche IP. Beides ist in der
Oberfläche wählbar, und das Skript bekommt genau eines von beiden.
"""
from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import auth_cert
import config
import ps_text
import settings_store

log = logging.getLogger(__name__)

SCRIPTS = config.APP_DIR / "scripts"


ALTER_CONNECTOR = "EXO SMTP Relay - Inbound"     # bis 0.2.72 für ALLE Relays im Tenant derselbe


def connector_name() -> str:
    """Inbound-Connector DIESER Installation (Entscheidung Alex 02.12.2026, wie die App:
    setup_wizard.app_name). Bis 0.2.72 hieß er für alle Relays gleich; das „Nachziehen“ eines zweiten
    Relays überschrieb IP bzw. Zertifikatsnamen des ersten, Exchange nahm dann von ihm nichts mehr an."""
    import setup_wizard
    return f"{setup_wizard.app_name()} - Inbound"


def _voraussetzungen() -> tuple[bool, str]:
    app_id = (settings_store.get("CLIENT_ID") or "").strip()
    org = (settings_store.get("TENANT_DOMAIN") or "").strip()
    if not app_id:
        return False, "App-ID (Client-ID) fehlt"
    if not org:
        return False, "Tenant-Domäne fehlt"
    if not auth_cert.PFX_PATH.exists():
        return False, "Auth-Zertifikat fehlt — zuerst erzeugen und in Entra hochladen"
    return True, ""


def _run(args: list[str], timeout: int = 300) -> dict:
    cmd = [config.PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return {"ok": False, "output": f"PowerShell nicht gefunden: {config.PWSH}. "
                                       "Unter Linux `pwsh` installieren, unter Windows "
                                       "genügt die eingebaute PowerShell 5.1."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": f"Zeitüberschreitung nach {timeout} s"}
    except Exception as exc:                                  # noqa: BLE001
        return {"ok": False, "output": str(exc)}
    out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
    return {"ok": proc.returncode == 0, "output": out, "rc": proc.returncode}


def _run_inline(body: str, timeout: int = 300) -> dict:
    """Skripttext in eine Datei — `-Command` mit mehrzeiligem Text ist unter
    PS 5.1 unzuverlässig, und Anführungszeichen würden doppelt maskiert."""
    with tempfile.NamedTemporaryFile(suffix=".ps1", mode="w", delete=False,
                                     encoding="utf-8-sig") as f:
        f.write(body)
        pfad = f.name
    try:
        return _run(["-File", pfad], timeout=timeout)
    finally:
        try:
            Path(pfad).unlink()
        except OSError:
            pass


def _verbindung_kopf() -> str:
    app_id = settings_store.get("CLIENT_ID").strip()
    org = settings_store.get("TENANT_DOMAIN").strip()
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "Import-Module ExchangeOnlineManagement",
        "$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(",
        f"    '{ps_text.lit(auth_cert.PFX_PATH)}', [string]$null,",
        "    [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet)",
        f"Connect-ExchangeOnline -AppId '{ps_text.lit(app_id)}' -Certificate $cert -Organization '{ps_text.lit(org)}'"
        " -ShowBanner:$false -ShowProgress:$false | Out-Null",
    ])


def modul_pruefen() -> dict:
    """Ist PowerShell da, ist das Modul da? Ohne Anmeldung."""
    r = _run_inline("\n".join([
        "$m = Get-Module -ListAvailable ExchangeOnlineManagement | Sort-Object Version -Descending | Select-Object -First 1",
        "if ($null -eq $m) { Write-Output 'MODUL-FEHLT'; exit 2 }",
        "Write-Output ('ExchangeOnlineManagement ' + $m.Version.ToString() + ' / PowerShell ' + $PSVersionTable.PSVersion.ToString())",
    ]), timeout=120)
    if r["ok"]:
        return {"ok": True, "text": r["output"].splitlines()[-1] if r["output"] else "vorhanden"}
    if "MODUL-FEHLT" in r.get("output", ""):
        # Fassung wie install.ps1 ($RelayExoModul) und Dockerfile — nie ungepinnt.
        return {"ok": False, "text": "Modul ExchangeOnlineManagement fehlt — Windows: "
                                     "`windows\\install.ps1` erneut ausführen (installiert 3.10.1 "
                                     "geprüft), sonst `Install-Module ExchangeOnlineManagement "
                                     "-RequiredVersion 3.10.1 -Scope AllUsers`"}
    return {"ok": False, "text": r.get("output") or "PowerShell nicht ausführbar"}


def verbindung_testen() -> dict:
    ok, grund = _voraussetzungen()
    if not ok:
        return {"ok": False, "text": grund}
    r = _run_inline(_verbindung_kopf() + "\n" + "\n".join([
        "$o = Get-OrganizationConfig",
        "Write-Output ('VERBUNDEN ' + $o.DisplayName)",
        "Disconnect-ExchangeOnline -Confirm:$false -ErrorAction SilentlyContinue | Out-Null",
    ]))
    if r["ok"] and "VERBUNDEN" in r["output"]:
        zeile = [z for z in r["output"].splitlines() if z.startswith("VERBUNDEN")][-1]
        return {"ok": True, "text": "Angemeldet als Anwendung — Organisation: " + zeile[10:].strip()}
    return {"ok": False, "text": (r.get("output") or "unbekannter Fehler")[-600:]}


def connector_einrichten(hostname: str, sender_ips: list[str] | None = None) -> dict:
    """Inbound-Connector anlegen oder nachziehen (idempotent)."""
    ok, grund = _voraussetzungen()
    if not ok:
        return {"ok": False, "output": grund}
    ips = [i.strip() for i in (sender_ips or []) if i.strip()]
    # Zertifikatsvariante nur mit einem Zertifikat einer CA (Quelle im Modulkopf
    # von tls_cert.py: Microsoft verlangt ein CA-signiertes). Ohne entstünde ein
    # Connector, der das Relay nicht erkennt.
    # Hier und nicht in den Routen: Assistent und Einstellungen rufen beide hierher.
    # Ein Zertifikat von Let's Encrypt ist CA-signiert und zählt (seit 0.2.38) —
    # eines aus dessen Testumgebung nicht (`tls_cert.info`, Modulkopf).
    import tls_cert
    tls = tls_cert.info()
    if not ips and not tls.get("ca_signiert"):
        art = ("stammt aus der Testumgebung von Let's Encrypt (Staging)" if tls.get("staging")
               else "fehlt oder ist nicht lesbar")
        return {"ok": False, "output": (
            f"Das TLS-Zertifikat {art}. Exchange Online erkennt das Relay "
            "am Zertifikat nur mit einem Zertifikat einer öffentlichen CA. Trage die "
            "öffentliche IP ein, hole unter Einstellungen → TLS ein Zertifikat von "
            "Let's Encrypt oder importiere ein CA-Zertifikat.")}
    skript = SCRIPTS / "setup_relay_connector.ps1"
    if not skript.exists():
        return {"ok": False, "output": f"Skript fehlt: {skript}"}
    args = ["-File", str(skript),
            "-AppId", settings_store.get("CLIENT_ID").strip(),
            "-Organization", settings_store.get("TENANT_DOMAIN").strip(),
            "-CertPath", str(auth_cert.PFX_PATH),
            "-RelayHostname", hostname.strip(),
            "-ConnectorName", connector_name()]
    if ips:
        args += ["-SenderIPAddresses", ",".join(ips)]
    r = _run(args)
    if r["ok"]:
        # Zeitpunkt und Variante bleiben stehen: Schritt 4 zeigt sie dauerhaft an (0.2.61-beta),
        # statt nur einer kurzen Meldung am Knopf.
        settings_store.update({"EXO_CONNECTOR_CREATED": True, "EXO_CONNECTOR_LAUF": {
            "zeit": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "hostname": hostname.strip(), "ips": list(ips or [])}})
        log.info("Inbound-Connector eingerichtet")
    else:
        log.error("Inbound-Connector fehlgeschlagen: %s", r.get("output", "")[-400:])
    return r


def connector_pruefen() -> dict:
    ok, grund = _voraussetzungen()
    if not ok:
        return {"ok": False, "text": grund}
    # Erst der eigene Connector, sonst (Bestand bis 0.2.72) der alte gemeinsame — nur lesend.
    r = _run_inline(_verbindung_kopf() + "\n" + "\n".join([
        f"$c = Get-InboundConnector -Identity '{ps_text.lit(connector_name())}' -ErrorAction SilentlyContinue",
        f"if ($null -eq $c) {{ $c = Get-InboundConnector -Identity '{ps_text.lit(ALTER_CONNECTOR)}' -ErrorAction SilentlyContinue }}",
        "if ($null -eq $c) { Write-Output 'CONNECTOR-FEHLT' } else {",
        "  $o = [ordered]@{ Name=$c.Name; Enabled=$c.Enabled; RequireTls=$c.RequireTls;",
        "    TlsSenderCertificateName=\"$($c.TlsSenderCertificateName)\";",
        "    SenderIPAddresses=@($c.SenderIPAddresses | ForEach-Object { \"$_\" });",
        "    SenderDomains=@($c.SenderDomains | ForEach-Object { \"$_\" }) }",
        "  Write-Output ('CONNECTOR ' + ($o | ConvertTo-Json -Compress)) }",
        "Disconnect-ExchangeOnline -Confirm:$false -ErrorAction SilentlyContinue | Out-Null",
    ]))
    out = r.get("output") or ""
    if "CONNECTOR-FEHLT" in out:
        return {"ok": True, "vorhanden": False, "text": "Kein Inbound-Connector für dieses Relay"}
    for zeile in out.splitlines():
        if zeile.startswith("CONNECTOR "):
            try:
                return {"ok": True, "vorhanden": True, "connector": json.loads(zeile[10:])}
            except ValueError:
                break
    return {"ok": False, "text": out[-600:] or "unbekannter Fehler"}
