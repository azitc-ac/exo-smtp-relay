"""Absender-Rechte bei „Port 587 mit OAuth“: Welche Absenderadressen der Geräte darf das Relay bei Exchange Online
verwenden? Je Adresse eine Testanmeldung; fehlende Rechte werden mit dem fertigen PowerShell-Befehl zum Kopieren
angezeigt. Das Relay setzt selbst KEINE Rechte.

Was geprüft wird:

* App-Anmeldung (clientcredentials): `user=` ist der Absender selbst; die Anmeldung gelingt nur, wenn der
  Dienstprinzipal der App Vollzugriff auf dieses Postfach hat.
* Anmeldung mit Benutzer (authcode/devicecode): der Benutzer meldet sich an; „Senden als“ für die Absenderadresse
  prüft Exchange beim Absender der Nachricht (`MAIL FROM`). Das Relay fragt genau das ab (ohne Nachricht, danach `RSET`).
"""
from __future__ import annotations

import re
import smtplib

import oauth_rueckweg
import ps_text
import settings_store
import smarthost
import tls_vertrauen

# Nur Adressen, die gefahrlos in einen PowerShell-Befehl gehören (keine Anführungszeichen, Leerzeichen, Trennzeichen).
_ADRESSE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def adresse_ok(adresse: str) -> bool:
    return bool(_ADRESSE.match(adresse or ""))


def zu_pruefende(zusaetzlich: list[str] | None = None) -> list[str]:
    """Die Absenderadressen, die der Betreiber gepflegt hat — ohne Doppelte und ohne leere Einträge.
    Eine Liste aus dem Protokoll gibt es bewusst nicht: Geprüft wird nur, was der Betreiber eingetragen hat."""
    gesehen: dict[str, str] = {}
    for a in list(zusaetzlich if zusaetzlich is not None else settings_store.get("OAUTH_ABSENDER") or []):
        a = (a or "").strip()
        if a:
            gesehen.setdefault(a.lower(), a)
    return sorted(gesehen.values(), key=str.lower)


def befehl(flow: str, absender: str) -> str:
    """PowerShell-Befehl, der das fehlende Recht erteilt (zum Kopieren). Leer, wenn die Adresse nicht gefahrlos einsetzbar ist."""
    if not adresse_ok(absender):
        return ""
    if flow == "clientcredentials":
        sp = (settings_store.get("OAUTH_SP_ID") or "").strip() or "<Objekt-ID der Unternehmens-App>"
        return (f"Add-MailboxPermission -Identity {ps_text.quoted(absender)} -User {ps_text.quoted(sp)} -AccessRights FullAccess")
    benutzer = (settings_store.get("OAUTH_USER") or "").strip()
    benutzer = benutzer if adresse_ok(benutzer) else "<Anmelde-Benutzer>"
    return f"Add-RecipientPermission -Identity {ps_text.quoted(absender)} -Trustee {ps_text.quoted(benutzer)} -AccessRights SendAs"


def dienstprinzipal_befehl() -> str:
    """Einmalig nötig bei der App-Anmeldung: den Dienstprinzipal in Exchange Online bekannt machen."""
    app = (settings_store.get("OAUTH_CLIENT_ID") or "").strip() or "<App-ID>"
    sp = (settings_store.get("OAUTH_SP_ID") or "").strip() or "<Objekt-ID der Unternehmens-App>"
    return f"New-ServicePrincipal -AppId {ps_text.quoted(app)} -ObjectId {ps_text.quoted(sp)} -DisplayName 'EXO SMTP Relay'"


def _antwort_text(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def pruefen_einen(absender: str, flow: str | None = None) -> dict:
    """Eine Adresse prüfen → {absender, ok, text, befehl}."""
    flow = flow or smarthost.oauth_flow()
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
            if flow != "clientcredentials":
                code, antwort = smtp.mail(absender)
                smtp.rset()
                if code >= 400:
                    text = antwort.decode(errors="replace") if isinstance(antwort, bytes) else str(antwort)
                    ergebnis["text"] = oauth_rueckweg.smtp_text(code, text)
                    ergebnis["befehl"] = befehl(flow, absender)
                    return ergebnis
        ergebnis["ok"] = True
        ergebnis["text"] = "Anmeldung für diese Adresse möglich."
    except smtplib.SMTPSenderRefused as exc:
        ergebnis["text"] = oauth_rueckweg.smtp_text(exc.smtp_code, exc.smtp_error.decode(errors="replace")
                                                    if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error))
        ergebnis["befehl"] = befehl(flow, absender)
    except RuntimeError as exc:                               # Text der Anmeldung ist schon verständlich
        ergebnis["text"] = str(exc)
        ergebnis["befehl"] = befehl(flow, absender)
    except Exception as exc:                                  # noqa: BLE001
        ergebnis["text"] = _antwort_text(exc)
    return ergebnis


def pruefen(adressen: list[str] | None = None, flow: str | None = None) -> dict:
    """Alle Adressen prüfen → {ergebnisse: [...], fehlend: n, dienstprinzipal: Befehl (nur App-Anmeldung)}."""
    flow = flow or smarthost.oauth_flow()
    liste = adressen if adressen is not None else zu_pruefende()
    ergebnisse = [pruefen_einen(a, flow) for a in liste]
    aus = {"ergebnisse": ergebnisse, "fehlend": sum(1 for e in ergebnisse if not e["ok"]), "flow": flow,
           "dienstprinzipal": dienstprinzipal_befehl() if flow == "clientcredentials" else ""}
    return aus
