"""Das Postfach einer Sende-Identität in Exchange Online anlegen und freigeben.

Eine Sende-Identität (`sende_identitaeten`) sendet als EIN Postfach: `login@domäne`, eine Shared Mailbox ohne Lizenz. Damit das
Relay beim Rückweg „Port 587 mit OAuth“ als dieses Postfach senden darf, braucht es in Exchange Online vier Dinge, die dieses
Modul in einem Durchgang herstellt (mit der Exchange-App der Einrichtung, per Zertifikat, wie `exo_setup`):

1. die Shared Mailbox selbst (nur, wenn es die Adresse noch nicht gibt),
2. SMTP AUTH am Postfach (`SmtpClientAuthenticationDisabled` = false),
3. den Dienstprinzipal der OAuth-App in Exchange (nur, wenn er fehlt),
4. Vollzugriff dieses Dienstprinzipals auf das Postfach.

Alles ist wiederholbar: Was schon da ist, wird nicht noch einmal angelegt. Gelöscht wird nie etwas — auch nicht, wenn die Identität
im Relay entfernt wird.
"""
from __future__ import annotations

import json
import logging

import exo_setup
import oauth_absender
import ps_text
import settings_store

log = logging.getLogger(__name__)


HERABGESTUFT_TEXT = ("Die Exchange-Rechte dieser App sind herabgestuft; zum Anlegen des Postfachs braucht sie Schreibrechte. "
                     "Erst heraufstufen (Einrichtung → Schritt 4 → „Admin-Recht für Änderungen holen“), dann erneut versuchen "
                     "und danach wieder herabstufen.")


def rechte_herabgestuft() -> bool:
    """Hat das Relay seine Exchange-Rechte herabgestuft (nur lesen)? Dann geht weder Postfach noch FullAccess."""
    return bool((settings_store.get("RECHTE_HERABGESTUFT") or "").strip())


def voraussetzungen(adresse: str, alias: str) -> tuple[bool, str]:
    """Reicht, was eingetragen ist? (ja/nein, Grund in einem Satz)"""
    ok, grund = exo_setup._voraussetzungen()
    if not ok:
        return False, grund
    if rechte_herabgestuft():
        return False, HERABGESTUFT_TEXT
    if not oauth_absender.adresse_ok(adresse):
        return False, "Die Adresse der Identität ist nicht gültig (Domäne fehlt?)."
    if not alias or not oauth_absender.adresse_ok(f"{alias}@example.com"):
        return False, "Der Login ist kein gültiger Alias."
    return True, ""


def skript(alias: str, anzeigename: str, adresse: str) -> str:
    """Der PowerShell-Text. Jeder eingesetzte Wert läuft durch `ps_text.lit` (nie roh)."""
    app = (settings_store.get("OAUTH_CLIENT_ID") or "").strip()
    sp = (settings_store.get("OAUTH_SP_ID") or "").strip()
    zeilen = [
        exo_setup._verbindung_kopf(),
        f"$adresse = '{ps_text.lit(adresse)}'",
        "$angelegt = $false",
        "$mbx = Get-Mailbox -Identity $adresse -ErrorAction SilentlyContinue",
        "if (-not $mbx) {",
        f"    $mbx = New-Mailbox -Shared -Name '{ps_text.lit(alias)}' -DisplayName '{ps_text.lit(anzeigename or alias)}'"
        f" -Alias '{ps_text.lit(alias)}' -PrimarySmtpAddress $adresse -ErrorAction Stop",
        "    $angelegt = $true",
        "}",
        "Set-Mailbox -Identity $adresse -HiddenFromAddressListsEnabled $true -ErrorAction SilentlyContinue",
        "Set-CASMailbox -Identity $adresse -SmtpClientAuthenticationDisabled $false -ErrorAction Stop",
    ]
    if app and sp:
        zeilen += [
            f"$sp = Get-ServicePrincipal -Identity '{ps_text.lit(sp)}' -ErrorAction SilentlyContinue",
            "if (-not $sp) {",
            f"    New-ServicePrincipal -AppId '{ps_text.lit(app)}' -ObjectId '{ps_text.lit(sp)}' -DisplayName 'EXO SMTP Relay' -ErrorAction Stop | Out-Null",
            "}",
            f"$recht = Get-MailboxPermission -Identity $adresse -User '{ps_text.lit(sp)}' -ErrorAction SilentlyContinue |"
            " Where-Object { $_.AccessRights -contains 'FullAccess' -and -not $_.Deny }",
            "if (-not $recht) {",
            f"    Add-MailboxPermission -Identity $adresse -User '{ps_text.lit(sp)}' -AccessRights FullAccess"
            " -AutoMapping $false -ErrorAction Stop | Out-Null",
            "}",
        ]
    zeilen += [
        "Write-Output ('ERGEBNIS ' + (@{ok=$true; angelegt=$angelegt; email=\"$($mbx.PrimarySmtpAddress)\"} | ConvertTo-Json -Compress))",
        "Disconnect-ExchangeOnline -Confirm:$false -ErrorAction SilentlyContinue | Out-Null",
    ]
    return "\n".join(zeilen)


def einrichten(alias: str, anzeigename: str, adresse: str) -> dict:
    """Postfach anlegen und freigeben → {ok, angelegt, text}. Wirft nie; `text` ist für die Oberfläche."""
    ok, grund = voraussetzungen(adresse, alias)
    if not ok:
        return {"ok": False, "angelegt": False, "text": grund}
    r = exo_setup._run_inline(skript(alias, anzeigename, adresse), timeout=300)
    if r["ok"]:
        for zeile in reversed((r.get("output") or "").splitlines()):
            if zeile.startswith("ERGEBNIS "):
                try:
                    erg = json.loads(zeile[len("ERGEBNIS "):])
                except ValueError:
                    break
                log.info("Postfach der Sende-Identität %s: %s", adresse, "angelegt" if erg.get("angelegt") else "vorhanden")
                return {"ok": True, "angelegt": bool(erg.get("angelegt")),
                        "text": ("Postfach angelegt" if erg.get("angelegt") else "Postfach war schon vorhanden")
                                + " und für das Relay freigegeben."}
    meldung = r.get("meldung") or "Die Antwort von Exchange Online war nicht auswertbar."
    log.error("Postfach der Sende-Identität %s nicht eingerichtet: %s", adresse, (r.get("output") or "")[-600:])
    return {"ok": False, "angelegt": False, "text": meldung}
