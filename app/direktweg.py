"""Direktversand im Relay: externe Empfänger über den eigenen Postfix statt über Exchange Online.

`direktversand.py` erzeugt die Postfix-Konfiguration und stellt zu. Dieses Modul
schließt es (und die DKIM-Verwaltung aus `dkim_signatur`) ans Relay an und ist der EINZIGE Weg dorthin (nur_docker.ZUGELASSEN).

Regeln des Relays für den Direktversand:

  * Nur in der Docker-Variante, mit dem Postfix-Container `mta` (nur_docker). Windows-Dienst und
    systemd haben keinen Direktversand.
  * HELO ist der Hostname des Relays (PUBLIC_HOSTNAME, Einstellungen → Relay). Ohne Hostname ist
    der Direktversand gesperrt — kein Rückfall auf localhost.localdomain. `DIREKT_HELO` steht
    deshalb im Relay fest auf leer (settings_store.FIXED_KEYS).
  * Welche Post direkt geht (`aufteilen`), entscheidet der gespiegelte routing_kern
    (DOMAIN_ROUTES, EXTERN_ROUTE; Vorgabe: externe Empfänger `direkt`). Ziele im Relay sind nur
    `exo` und `direkt`. Empfänger außerhalb der Domänen des Tenants gehen direkt, alle anderen
    über Exchange Online; eine Domänen-Route `exo` hat Vorrang. Ist die Postfachliste unbekannt,
    gilt niemand als extern. Ist der Direktversand aus, oder an, aber gesperrt (kein Docker,
    kein Hostname), ist das Ziel `direkt` ungültig und die Post bleibt auf dem Weg über
    Exchange Online, statt in der Warteschlange von Postfix liegen zu bleiben.
  * Teilausfall (`handler.py`): zuerst an Postfix, dann an Exchange Online. Scheitert Exchange
    danach, merkt sich `uebergeben_merken` die schon an Postfix übergebenen Empfänger; die
    Wiederholung des Geräts geht nur noch an die übrigen.

Naht zum gespiegelten Modul: Es holt seinen HELO-Namen an genau einer Stelle,
`direktversand._helo()` — in der Quelle über `aussenadresse` mit Rückfall auf localhost.localdomain.
Das Relay hat kein `aussenadresse` und will keinen Rückfall; beim Import dieses Moduls zeigt
`_helo` deshalb auf `helo()` (Hostname des Relays, sonst None). Damit schreiben `schreiben`,
`speichern`, `kopf_bereinigen` und `dns_pruefen` des gespiegelten Moduls ohne Änderung das Richtige, und
`postconf_zeilen` sperrt ohne Hostname selbst (4.3.5, nichts geht hinaus).
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time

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


# Einstellungen des Mail-Routings (routing_kern). Gesetzt werden sie nur über den eigenen Abschnitt
# (Einstellungen → Mail-Routing, /api/routing/*); /api/einstellungen nimmt sie nicht an, weil dort
# die Prüfung der Ziele und der eigenen Domänen fehlte.
ROUTING_SCHLUESSEL = frozenset({"DOMAIN_ROUTES", "EXTERN_ROUTE"})


def _waehlbar(ziel: str) -> bool:
    """Naht `waehlbar` für routing_kern: Im Relay gibt es nur Exchange Online und den Direktversand."""
    import routing_kern
    return ziel in (routing_kern.EXO, routing_kern.DIREKT)


def routing_zustand() -> dict:
    """Für die Karte: Ziel der externen Empfänger, Domänenausnahmen, ob der Direktversand läuft."""
    import routing_kern
    return {"extern": routing_kern.extern_ziel() or routing_kern.EXO,
            "routen": [{"domain": d, "ziel": z} for d, z in sorted(routing_kern.routen().items())],
            "bereit": bereit(), "sperre": sperre(), "aktiv": direktversand.aktiv()}


def route_setzen(domain: str, ziel: str) -> None:
    """Domänenausnahme setzen (`exo` oder `direkt`) oder mit leerem Ziel entfernen. Eine eigene
    Domäne des Tenants darf nicht `direkt` gehen — die Post nähme sonst den Weg über das Internet
    zurück zum eigenen Exchange."""
    import routing_kern
    import smtp_relay
    d = (domain or "").strip().lower().lstrip("@")
    if (ziel or "").strip().lower() == routing_kern.DIREKT and d in smtp_relay._eigene_domaenen():
        raise ValueError(f"{d} ist eine Domäne deines Tenants — Post dorthin geht immer über Exchange Online")
    routing_kern.setze_route(d, ziel, _waehlbar)


def extern_route_setzen(ziel: str) -> None:
    """Ziel für externe Empfänger: `direkt` oder `exo`."""
    import routing_kern
    if (ziel or "").strip().lower() not in (routing_kern.EXO, routing_kern.DIREKT):
        raise ValueError("Ziel muss exo oder direkt sein")
    routing_kern.setze_extern_route(ziel, _waehlbar)


def _intern_pruefer():
    """Naht `intern` für routing_kern: True/False, None = Postfachliste unbekannt (gilt als
    intern). Maßgeblich ist die Domäne, nicht die einzelne Adresse — eine Adresse der eigenen
    Domäne, die es nicht gibt, bleibt bei Exchange (das dann den Unzustellbarkeitsbericht
    schreibt), statt über den MX als Post von außen zurückzukommen. Postfachliste und Domänen
    werden je Aufteilung einmal gelesen, erst wenn ein Empfänger danach fragt."""
    import exo_mailboxes
    import smtp_relay
    stand: dict = {}

    def intern(adresse: str) -> bool | None:
        a = (adresse or "").strip().lower()
        if "@" not in a:
            return True
        if "bekannt" not in stand:
            stand["bekannt"] = exo_mailboxes.known_addresses()
        if not stand["bekannt"]:
            return None
        if smtp_relay.ist_intern(a, stand["bekannt"]):
            return True
        if "eigen" not in stand:
            stand["eigen"] = smtp_relay._eigene_domaenen()
        return a.rsplit("@", 1)[-1] in stand["eigen"]
    return intern


def ist_extern(adresse: str) -> bool:
    """Liegt der Empfänger sicher außerhalb des Tenants? (Unbekannt zählt als intern.)"""
    return _intern_pruefer()(adresse) is False


def aufteilen(empfaenger: list[str]) -> tuple[list[str], list[str]]:
    """→ (direkt, über Exchange Online), Reihenfolge bleibt erhalten.

    Dünne Hülle um routing_kern.gruppiere: gültig sind `exo` und — nur wenn der Direktversand
    bereit ist — `direkt`; vor_ort gibt es im Relay nicht (kein Ziel mit Postfächern)."""
    import routing_kern
    if not empfaenger:
        return [], []
    ist_bereit = bereit()
    intern = _intern_pruefer()

    def gueltig(ziel: str) -> bool:
        return ziel == routing_kern.EXO or (ziel == routing_kern.DIREKT and ist_bereit)

    gruppen = routing_kern.gruppiere(list(empfaenger), gueltig, intern)
    direkt = gruppen.get(routing_kern.DIREKT, [])
    if not ist_bereit and direktversand.aktiv():
        # Eingeschaltet, aber gesperrt: Wäre etwas direkt gegangen? Dann sagen, warum nicht.
        ohne_sperre = routing_kern.gruppiere(
            list(empfaenger), lambda z: z in (routing_kern.EXO, routing_kern.DIREKT), intern)
        if ohne_sperre.get(routing_kern.DIREKT):
            log.warning("Direktversand eingeschaltet, aber gesperrt (%s) — Post geht über "
                        "Exchange Online", sperre())
    return list(direkt), [r for r in empfaenger if r not in direkt]


# ── Teilausfall: schon an Postfix übergebene Empfänger ───────────────────────
# Der Handler übergibt zuerst an Postfix, dann an Exchange Online. Scheitert Exchange, antwortet
# er 451 — das Gerät wiederholt die GANZE Nachricht. Ohne Gedächtnis bekämen die direkten
# Empfänger sie dann ein zweites Mal. Schlüssel ist die Nachricht, wie das Gerät sie schickt
# (Absender, Empfänger, Inhalt). Das Gedächtnis liegt in data/ (600) und übersteht einen Neustart
# des Relays; Einträge verfallen nach 24 h. Geschrieben wird nur bei einem Teilausfall.
UEBERGEBEN_HALTEN_S = 24 * 3600
UEBERGEBEN_MAX = 1000
UEBERGEBEN_DATEI = "direktversand_uebergeben.json"
_uebergeben: dict[str, tuple[float, frozenset[str]]] | None = None
_uebergeben_lock = threading.Lock()


def _uebergeben_pfad():
    from pathlib import Path
    import config
    return Path(config.DATA_DIR) / UEBERGEBEN_DATEI


def _uebergeben_laden() -> dict[str, tuple[float, frozenset[str]]]:
    """Gedächtnis aus data/ (einmal je Prozess); abgelaufene oder unlesbare Einträge entfallen."""
    global _uebergeben
    if _uebergeben is None:
        import json
        _uebergeben = {}
        try:
            roh = json.loads(_uebergeben_pfad().read_text(encoding="utf-8"))
            jetzt = time.time()
            for k, (t, empf) in roh.items():
                if jetzt - float(t) <= UEBERGEBEN_HALTEN_S:
                    _uebergeben[str(k)] = (float(t), frozenset(str(e) for e in empf))
        except FileNotFoundError:
            pass
        except Exception as exc:                      # beschädigt: lieber leer als gar nicht
            log.warning("Direktversand: Gedächtnis %s unlesbar (%s) — neu begonnen",
                        UEBERGEBEN_DATEI, type(exc).__name__)
    return _uebergeben


def _uebergeben_sichern() -> None:
    import secure_io
    try:
        secure_io.write_secret_json(_uebergeben_pfad(), {k: [t, sorted(e)] for k, (t, e) in (_uebergeben or {}).items()})
    except OSError as exc:
        log.warning("Direktversand: Gedächtnis nicht gesichert (%s) — gilt nur bis zum Neustart", exc)


def nachricht_schluessel(mail_from: str, rcpt_tos: list[str], raw: bytes) -> str:
    h = hashlib.sha256()
    for teil in (mail_from or "", "\0".join(sorted(r.lower() for r in rcpt_tos))):
        h.update(teil.encode("utf-8", "surrogateescape") + b"\0")
    h.update(raw)
    return h.hexdigest()


def schon_uebergeben(schluessel: str) -> frozenset[str]:
    jetzt = time.time()
    with _uebergeben_lock:
        g = _uebergeben_laden()
        alt = [k for k, (t, _) in g.items() if jetzt - t > UEBERGEBEN_HALTEN_S]
        for k in alt:
            del g[k]
        if alt:
            _uebergeben_sichern()
        return g.get(schluessel, (0.0, frozenset()))[1]


def uebergeben_merken(schluessel: str, empfaenger: list[str]) -> None:
    with _uebergeben_lock:
        g = _uebergeben_laden()
        if len(g) >= UEBERGEBEN_MAX:
            del g[min(g, key=lambda k: g[k][0])]
        alt = g.get(schluessel, (0.0, frozenset()))[1]
        g[schluessel] = (time.time(), alt | frozenset(empfaenger))
        _uebergeben_sichern()


def uebergeben_vergessen(schluessel: str) -> None:
    with _uebergeben_lock:
        g = _uebergeben_laden()
        if g.pop(schluessel, None) is not None:
            _uebergeben_sichern()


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
# Ablage, Selektor, DNS-Wert, Wechsel und Prüfung kommen aus dkim_signatur — derselben Quelle,
# mit der signiert wird. Hier stehen nur die Sperre (nur Docker) und die Rückfrage vor dem Wechsel.
# Private Schlüssel verlassen dkim_signatur nie: Jede Rückgabe hier ist DNS-öffentlich.

def dkim_liste() -> list[dict]:
    """Domänen mit Selektor, TXT-Name und -Wert; `fehlt`, wenn die Schlüsseldatei fehlt."""
    nur_docker.pruefen()
    import dkim_signatur
    return dkim_signatur.liste()


def dkim_erzeugen(domain: str, selektor: str = "", neu: bool = False) -> dict:
    """Schlüssel erzeugen. Neue Domäne: mit dem angegebenen Selektor (leer = Vorgabe).
    Domäne ohne Schlüsseldatei: sofort mit ihrem bisherigen Selektor. Domäne mit Schlüssel: nur
    mit `neu`, dann Schritt 1 des Wechsels (dkim_signatur.schluessel_wechseln): Der neue Schlüssel
    unter neuem Selektor liegt nur bereit (`wartet`), signiert wird weiter mit dem bisherigen,
    bis sein Eintrag im DNS steht (`dkim_umstellen`, sonst der stündliche `dkim_wechsel_takt`).
    → der DNS-Eintrag, ohne privaten Schlüssel."""
    nur_docker.pruefen()
    import dkim_signatur
    domain = (domain or "").strip().lower().lstrip("@").rstrip(".")
    bisher = (settings_store.get("DKIM_DOMAINS") or {}).get(domain)
    if bisher is None:
        return dkim_signatur.schluessel_erzeugen(domain, selektor)
    vorhanden = dkim_signatur.dns_eintrag(domain) is not None
    if vorhanden and not neu:
        raise ValueError(f"Für {domain} gibt es schon einen Schlüssel. „Neu erzeugen“ ersetzt ihn.")
    return dkim_signatur.schluessel_wechseln(domain)


def dkim_umstellen(domain: str) -> dict:
    """Schritt 2: auf den bereitliegenden Schlüssel umstellen — nur, wenn sein Eintrag im
    öffentlichen DNS steht und passt; sonst ValueError mit Grund, es bleibt beim bisherigen."""
    nur_docker.pruefen()
    import dkim_signatur
    return dkim_signatur.wechsel_abschliessen(domain)


def dkim_verwerfen(domain: str) -> bool:
    """Bereitliegenden Schlüssel löschen; signiert wird unverändert weiter."""
    nur_docker.pruefen()
    import dkim_signatur
    return dkim_signatur.wechsel_verwerfen(domain)


def dkim_wechsel_takt() -> list[str]:
    """Für den stündlichen Zeitplaner: bereitliegende Wechsel abschließen, deren Eintrag im DNS
    steht. Außerhalb von Docker nichts (dort gibt es kein DKIM). → umgestellte Domänen."""
    if not nur_docker.aktiv():
        return []
    import dkim_signatur
    return dkim_signatur.wechsel_takt()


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
    return dkim_signatur.dkim_pruefen(domain)


def zustand() -> dict:
    """Für die Oberfläche: Einstellungen (ohne Passwort), HELO und Sperre."""
    import dkim_signatur                    # nur Konstante; dkimpy lädt erst beim Signieren
    return {**direktversand.einstellungen(), "helo": helo() or "", "sperre": sperre(), "bereit": bereit(),
            "docker": nur_docker.aktiv(), "dkim_alt_tage": dkim_signatur.ALT_EINTRAG_TAGE}
