"""Absender-Rechte bei „Port 587 mit OAuth“: Welche Absenderadressen der Geräte darf das Relay bei Exchange Online
verwenden? Je Adresse eine Testanmeldung; fehlende Rechte werden mit dem fertigen PowerShell-Befehl zum Kopieren
angezeigt. Das Relay setzt selbst KEINE Rechte.

Was geprüft wird:

Die App-Anmeldung: `user=` ist der Absender selbst; sie gelingt nur, wenn der Dienstprinzipal der App Vollzugriff auf
dieses Postfach hat.
"""
from __future__ import annotations

import re

import ps_text
import settings_store
import smarthost
import tls_vertrauen

# Nur Adressen, die gefahrlos in einen PowerShell-Befehl gehören (keine Anführungszeichen, Leerzeichen, Trennzeichen).
_ADRESSE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def adresse_ok(adresse: str) -> bool:
    return bool(_ADRESSE.match(adresse or ""))


def zu_pruefende(zusaetzlich: list[str] | None = None) -> list[str]:
    """Die Absenderadressen, die zu prüfen sind: die Liste des Betreibers und die Adressen der Sende-Identitäten — ohne
    Doppelte und ohne leere Einträge. Eine Liste aus dem Protokoll gibt es bewusst nicht."""
    import sende_identitaeten
    gesehen: dict[str, str] = {}
    eigene = list(zusaetzlich if zusaetzlich is not None else settings_store.get("OAUTH_ABSENDER") or [])
    eigene += [i.get("absender") or "" for i in sende_identitaeten.liste()]
    for a in eigene:
        a = (a or "").strip()
        if a:
            gesehen.setdefault(a.lower(), a)
    return sorted(gesehen.values(), key=str.lower)


def befehl(absender: str) -> str:
    """PowerShell-Befehl, der das fehlende Recht erteilt (zum Kopieren). Leer, wenn die Adresse nicht gefahrlos einsetzbar ist."""
    if not adresse_ok(absender):
        return ""
    sp = (settings_store.get("OAUTH_SP_ID") or "").strip() or "<Objekt-ID der Unternehmens-App>"
    return f"Add-MailboxPermission -Identity {ps_text.quoted(absender)} -User {ps_text.quoted(sp)} -AccessRights FullAccess"


def dienstprinzipal_befehl() -> str:
    """Einmalig nötig bei der App-Anmeldung: den Dienstprinzipal in Exchange Online bekannt machen."""
    app = (settings_store.get("OAUTH_CLIENT_ID") or "").strip() or "<App-ID>"
    sp = (settings_store.get("OAUTH_SP_ID") or "").strip() or "<Objekt-ID der Unternehmens-App>"
    return f"New-ServicePrincipal -AppId {ps_text.quoted(app)} -ObjectId {ps_text.quoted(sp)} -DisplayName 'EXO SMTP Relay'"


def _antwort_text(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def pruefen_einen(absender: str) -> dict:
    """Eine Adresse prüfen → {absender, ok, text, befehl}."""
    ergebnis = {"absender": absender, "ok": False, "text": "", "befehl": ""}
    if not adresse_ok(absender):
        ergebnis["text"] = "Das ist keine gültige Absenderadresse."
        return ergebnis
    host = (settings_store.get("SUBMIT_HOST") or "smtp.office365.com").strip()
    port = int(settings_store.get("SUBMIT_PORT") or 587)
    try:
        with smarthost.verbinden(host, port, 20) as smtp:
            smtp.ehlo()
            smtp.starttls(context=tls_vertrauen.client_kontext())
            smtp.ehlo()
            smarthost._oauth_anmelden(smtp, absender)
        ergebnis["ok"] = True
        ergebnis["text"] = "Anmeldung für diese Adresse möglich."
    except RuntimeError as exc:                               # Text der Anmeldung ist schon verständlich
        ergebnis["text"] = str(exc)
        ergebnis["befehl"] = befehl(absender)
    except Exception as exc:                                  # noqa: BLE001
        ergebnis["text"] = _antwort_text(exc)
    return ergebnis


def pruefen(adressen: list[str] | None = None) -> dict:
    """Alle Adressen prüfen → {ergebnisse: [...], fehlend: n, dienstprinzipal: Befehl}."""
    liste = adressen if adressen is not None else zu_pruefende()
    ergebnisse = [pruefen_einen(a) for a in liste]
    return {"ergebnisse": ergebnisse, "fehlend": sum(1 for e in ergebnisse if not e["ok"]),
            "dienstprinzipal": dienstprinzipal_befehl()}
