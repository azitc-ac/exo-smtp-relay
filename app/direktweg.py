"""Direktversand im Relay: externe Empfänger über den eigenen Postfix statt über Exchange Online.

`direktversand.py` erzeugt die Postfix-Konfiguration und stellt zu. Dieses Modul
schließt es (und die DKIM-Verwaltung aus `dkim_signatur`) ans Relay an und ist der EINZIGE Weg dorthin (nur_docker.ZUGELASSEN).

Regeln des Relays für den Direktversand:

  * Nur in der Docker-Variante, mit dem Postfix-Container `mta` (nur_docker). Windows-Dienst und
    systemd haben keinen Direktversand.
  * HELO ist der Hostname des Relays (PUBLIC_HOSTNAME, Einstellungen → Relay). Ohne Hostname ist
    der Direktversand gesperrt — kein Rückfall auf localhost.localdomain. `DIREKT_HELO` steht
    deshalb im Relay fest auf leer (settings_store.FIXED_KEYS).
  * Welche Post direkt geht (`aufteilen`): mit der Route für externe Empfänger
    auf `direkt` (domain_routing.route_fuer_extern) — Empfänger außerhalb der Domänen des
    Tenants gehen direkt, alle anderen über Exchange Online. Ist die Postfachliste unbekannt,
    gilt niemand als extern. Ist der Direktversand an, aber gesperrt (kein Docker, kein
    Hostname), bleibt die Post auf dem Weg über Exchange Online, statt in der Warteschlange von
    Postfix liegen zu bleiben (wie domain_routing.route_fuer: ungültiges Ziel → Exchange).

Naht zum gespiegelten Modul: Es holt seinen HELO-Namen an genau einer Stelle,
`direktversand._helo()` — in der Quelle über `aussenadresse` mit Rückfall auf localhost.localdomain.
Das Relay hat kein `aussenadresse` und will keinen Rückfall; beim Import dieses Moduls zeigt
`_helo` deshalb auf `helo()` (Hostname des Relays, sonst None). Damit schreiben `schreiben`,
`speichern`, `kopf_bereinigen` und `dns_pruefen` des gespiegelten Moduls ohne Änderung das Richtige, und
`postconf_zeilen` sperrt ohne Hostname selbst (4.3.5, nichts geht hinaus).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import nur_docker
import settings_store

import direktversand

log = logging.getLogger(__name__)

HINWEIS_HOSTNAME = ("Der Direktversand braucht den Hostnamen des Relays (Einstellungen → Relay → "
                    "Hostname). Er ist der HELO-Name, mit dem Postfix sich bei den Empfängern meldet.")


def _hostname() -> str | None:
    return (settings_store.get("PUBLIC_HOSTNAME") or "").strip() or None


def helo() -> str | None:
    """HELO-Name des Direktversands: Hostname des Relays, sonst None (= gesperrt)."""
    return direktversand.helo_name(_hostname, None)


# Die Naht (siehe Modulkopf). tests/test_direktweg.py prüft, dass sie sitzt.
direktversand._helo = helo


def sperre() -> str:
    """Warum der Direktversand hier nicht geht — leer, wenn nichts dagegen spricht."""
    if not nur_docker.aktiv():
        return nur_docker.MELDUNG
    if helo() is None:
        return HINWEIS_HOSTNAME
    return ""


def bereit() -> bool:
    """Geht Post jetzt direkt? Eingeschaltet und nicht gesperrt."""
    return direktversand.aktiv() and not sperre()


def ist_extern(adresse: str) -> bool:
    """Liegt der Empfänger außerhalb des Tenants? Maßgeblich ist die Domäne, nicht die einzelne
    Adresse — eine Adresse der eigenen Domäne, die es nicht gibt, bleibt bei Exchange (das dann den Unzustellbarkeitsbericht
    schreibt), statt über den MX als Post von außen zurückzukommen. Ohne Postfachliste gilt
    niemand als extern."""
    import exo_mailboxes
    import smtp_relay
    a = (adresse or "").strip().lower()
    if "@" not in a:
        return False
    bekannt = exo_mailboxes.known_addresses()
    if not bekannt or smtp_relay.ist_intern(a, bekannt):
        return False
    return a.rsplit("@", 1)[-1] not in smtp_relay._eigene_domaenen()


def aufteilen(empfaenger: list[str]) -> tuple[list[str], list[str]]:
    """→ (direkt, über Exchange Online), Reihenfolge bleibt erhalten."""
    if not empfaenger:
        return [], []
    if not direktversand.aktiv():
        return [], list(empfaenger)
    grund = sperre()
    if grund:
        if any(ist_extern(r) for r in empfaenger):
            log.warning("Direktversand eingeschaltet, aber gesperrt (%s) — Post geht über "
                        "Exchange Online", grund)
        return [], list(empfaenger)
    direkt = [r for r in empfaenger if ist_extern(r)]
    return direkt, [r for r in empfaenger if r not in direkt]


def senden(mail_from: str, rcpt_tos: list[str], content: bytes) -> dict:
    """An den eigenen Postfix übergeben: Kopf für den Weg
    hinaus herrichten (Date/Message-ID ergänzen, Exchange-interne Zeilen weg), DKIM-signieren,
    im internen Docker-Netz ohne TLS einliefern. Zustellen, Wiederholen und
    Unzustellbarkeitsberichte macht Postfix. Wirft bei jedem Fehler (der Handler antwortet 451).
    → {"ziel", "antwort"} wie smarthost.send."""
    nur_docker.pruefen()
    if helo() is None:
        raise RuntimeError(HINWEIS_HOSTNAME)
    import dkim_signatur
    import smarthost
    inhalt, ergebnis = dkim_signatur.signieren(direktversand.kopf_bereinigen(content))
    ziel = f"Direktversand ({direktversand.MTA_HOST}:{direktversand.MTA_PORT})"
    with smarthost.verbinden(direktversand.MTA_HOST, direktversand.MTA_PORT, 30) as smtp:
        smtp.ehlo()
        antwort = smarthost._uebergeben(smtp, mail_from, rcpt_tos, inhalt)
    log.info("Direktversand übergeben: from=%s to=%s (%s) — %s", mail_from, rcpt_tos, ergebnis, antwort)
    return {"ziel": ziel, "antwort": antwort}


def schreiben() -> None:
    """Konfiguration für den Postfix-Container ablegen (direktversand.schreiben). Nur in Docker;
    beim Start, nach jedem Speichern und wenn sich der Hostname ändert (HELO)."""
    nur_docker.pruefen()
    direktversand.schreiben()


def nach_aenderung(schluessel) -> None:
    """Nach dem Speichern von Einstellungen: Ändert sich der Hostname, ändert sich der HELO —
    Postfix bekommt die neue Konfiguration sofort, nicht erst beim nächsten Start."""
    if "PUBLIC_HOSTNAME" not in set(schluessel) or not nur_docker.aktiv():
        return
    try:
        schreiben()
    except Exception as exc:                                  # noqa: BLE001
        log.error("Direktversand: Konfiguration für Postfix nicht geschrieben: %s", exc)


def speichern(daten: dict) -> dict:
    """Einstellungen aus der Oberfläche (direktversand.speichern: Prüfung, Port-25-Test beim
    Einschalten per MX, Konfiguration für Postfix). Gesperrt außerhalb Docker; Einschalten
    zusätzlich ohne Hostname — Ausschalten und Vorbereiten gehen."""
    nur_docker.pruefen()
    if daten.get("aktiv") and helo() is None:
        raise ValueError(HINWEIS_HOSTNAME)
    return direktversand.speichern({**daten, "helo": ""})     # HELO = Hostname, nicht wählbar


def port25_test() -> dict:
    """Ist ausgehender Port 25 offen? (direktversand.port25_test, braucht dnspython)"""
    nur_docker.pruefen()
    return direktversand.port25_test()


def status() -> dict:
    """Postfix-Container erreichbar, und was meldet er? (direktversand.status)"""
    nur_docker.pruefen()
    return direktversand.status()


def dns_pruefen(domain: str) -> dict:
    """SPF/DMARC/PTR einer Absenderdomäne mit dem HELO-Namen des Relays (direktversand.dns_pruefen)."""
    nur_docker.pruefen()
    return direktversand.dns_pruefen(domain)


# ── DKIM-Schlüssel (Oberfläche: Einstellungen → DKIM) ─────────────────────────
# Ablage, Selektor und DNS-Wert kommen aus dkim_signatur, die Prüfung aus
# direktversand.dns_pruefen — dieselben Quellen, mit denen signiert wird. Hier stehen nur die
# Sperre und der Schlüsselwechsel, den dkim_signatur.schluessel_erzeugen bewusst ablehnt.
# Private Schlüssel verlassen dkim_signatur nie: Jede Rückgabe hier ist DNS-öffentlich.

def dkim_liste() -> list[dict]:
    """Domänen mit Selektor, TXT-Name und -Wert; `fehlt`, wenn die Schlüsseldatei fehlt."""
    nur_docker.pruefen()
    import dkim_signatur
    return dkim_signatur.liste()


def _neuer_selektor(alt: str) -> str:
    """Selektor für einen Schlüsselwechsel, verschieden vom bisherigen: Unter einem neuen Namen
    gibt es keinen zwischengespeicherten alten Eintrag bei den Empfängern."""
    jetzt = datetime.now(timezone.utc)
    monat, tag = "gw" + jetzt.strftime("%Y%m"), "gw" + jetzt.strftime("%Y%m%d")
    return monat if monat != alt else tag


def dkim_erzeugen(domain: str, selektor: str = "", neu: bool = False) -> dict:
    """Schlüssel erzeugen. Neue Domäne: mit dem angegebenen Selektor (leer = Vorgabe).
    Domäne ohne Schlüsseldatei: mit ihrem bisherigen Selektor. Domäne mit Schlüssel: nur mit
    `neu`, dann unter einem neuen Selektor — der alte DNS-Eintrag passt danach nicht mehr.
    → der DNS-Eintrag (dkim_signatur.dns_eintrag), ohne privaten Schlüssel."""
    nur_docker.pruefen()
    import dkim_signatur
    domain = (domain or "").strip().lower().lstrip("@").rstrip(".")
    bisher = (settings_store.get("DKIM_DOMAINS") or {}).get(domain)
    if bisher is None:
        return dkim_signatur.schluessel_erzeugen(domain, selektor)
    vorhanden = dkim_signatur.dns_eintrag(domain) is not None
    if vorhanden and not neu:
        raise ValueError(f"Für {domain} gibt es schon einen Schlüssel. „Neu erzeugen“ ersetzt ihn.")
    selektor = _neuer_selektor(bisher) if vorhanden else (selektor or bisher or "")
    dkim_signatur.entfernen(domain)
    return dkim_signatur.schluessel_erzeugen(domain, selektor)


def dkim_entfernen(domain: str) -> bool:
    """Domäne aus der Signatur nehmen und ihre Schlüsseldateien löschen."""
    nur_docker.pruefen()
    import dkim_signatur
    return dkim_signatur.entfernen(domain)


def dkim_pruefen(domain: str) -> dict:
    """Steht der TXT-Eintrag im öffentlichen DNS, und passt er zum eigenen Schlüssel?
    `zustand`: passt | fehlt (kein TXT unter dem Namen) | abweichend | kein_schluessel."""
    nur_docker.pruefen()
    import dkim_signatur
    domain = (domain or "").strip().lower()
    if dkim_signatur.dns_eintrag(domain) is None:
        return {"domain": domain, "zustand": "kein_schluessel", "name": "", "gefunden": []}
    dk = direktversand.dns_pruefen(domain)["dkim"]
    zustand = "passt" if dk["passt"] else ("abweichend" if dk["gefunden"] else "fehlt")
    return {"domain": domain, "zustand": zustand, "name": dk["name"], "gefunden": dk["gefunden"]}


def zustand() -> dict:
    """Für die Oberfläche: Einstellungen (ohne Passwort), HELO und Sperre."""
    return {**direktversand.einstellungen(), "helo": helo() or "", "sperre": sperre(), "bereit": bereit(),
            "docker": nur_docker.aktiv()}
