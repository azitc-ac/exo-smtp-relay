"""Netze, aus denen überhaupt jemand an Port 25 einliefern darf — Vorfilter vor der Geräteliste.

Hier geht es um die Netze der GERÄTE, und es gilt:

  * Im Zweifel verweigern: Leere Liste = niemand. Der Assistent schlägt das lokale Subnetz vor.
  * Ein Gerät muss zusätzlich in der Geräteliste stehen (smtp_relay.ist_relay_quelle) — die
    Netze sind ein Vorfilter, keine Freigabe.
  * Geprüft in handler.handle_RCPT mit der Ursprungsadresse (hinter einer Weiche nach dem
    PROXY-Vorspann, smtp_proxy). connection_made sähe dort nur die Weiche.
  * Abweisungen außerhalb der Netze landen NICHT in der Abweisungsliste der Geräte — sonst
    füllten Scanner aus dem Internet (Port 25 offen nach außen) die Liste, die zum Freigeben gedacht ist.
  * Eigene Adressen des Servers (Testmail, testmail.eigene_quellen) bleiben immer erlaubt.

Bestandsinstallationen: `vorbelegen()` legt beim ersten Start einmalig die Netze aus den Adressen
der Geräteliste (je /32 bzw. /128) und den Lern-Netzen an — ein Update sperrt niemanden aus.
"""
from __future__ import annotations

import ipaddress
import logging

import settings_store

log = logging.getLogger(__name__)

SCHLUESSEL = "SMTP_QUELL_NETZE"
VORBELEGT = "SMTP_QUELL_NETZE_VORBELEGT"


def normalisieren(werte) -> list[str]:
    """Liste aus Adressen/Netzen → kanonische Netze; ValueError mit der ungültigen Angabe."""
    if isinstance(werte, str):
        werte = [w for w in werte.replace(",", " ").split() if w]
    aus = []
    for w in werte or []:
        try:
            netz = str(ipaddress.ip_network(str(w).strip(), strict=False))
        except ValueError:
            raise ValueError(f"Kein gültiges Netz: {w}") from None
        if netz not in aus:
            aus.append(netz)
    return aus


def _netze() -> list:
    netze = []
    for w in settings_store.get(SCHLUESSEL) or []:
        try:
            netze.append(ipaddress.ip_network(str(w), strict=False))
        except ValueError:
            log.warning("SMTP-Quellnetze: ungültiger Eintrag %r übergangen", w)
    return netze


def erlaubt(ip: str) -> bool:
    """Darf diese Ursprungsadresse einliefern? Im Zweifel nein (leere Liste, unlesbare Adresse)."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    try:
        import testmail
        if ip in testmail.eigene_quellen():
            return True
    except Exception as exc:                                  # noqa: BLE001
        log.warning("SMTP-Quellnetze: eigene Adressen nicht bestimmbar: %s", exc)
    return any(addr in n for n in _netze() if n.version == addr.version)


def ergaenzen(eintraege: list[str]) -> list[str]:
    """Netze aufnehmen, die der Betreiber gerade selbst freigibt (Gerät von Hand, Lernbereich) —
    sonst liefe das frisch freigegebene Gerät am Vorfilter auf. Gibt die neu aufgenommenen
    Netze zurück (für die Meldung in der Oberfläche); bereits abgedeckte bleiben draußen."""
    bisher = list(settings_store.get(SCHLUESSEL) or [])
    vorhanden = _netze()
    neu = []
    for e in eintraege:
        for netz in _als_netze(str(e)):
            n = ipaddress.ip_network(netz)
            if any(n.version == v.version and n.subnet_of(v) for v in vorhanden):
                continue
            if netz not in neu:
                neu.append(netz)
    if neu:
        settings_store.update({SCHLUESSEL: normalisieren(bisher + neu)})
        log.warning("SMTP-Quellnetze ergänzt: %s", ", ".join(neu))
    return neu


def vorschlag() -> str:
    """Das lokale Subnetz als Vorschlag für den Assistenten: die Adresse, über die der Server ins
    Netz geht, als /24 (IPv4). Nur ein Vorschlag — der Betreiber bestätigt oder ändert ihn."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))                       # TEST-NET, es wird nichts gesendet
            ip = s.getsockname()[0]
        return str(ipaddress.ip_network(f"{ip}/24", strict=False))
    except OSError:
        return ""


_PRIVAT = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10")]


def privat(ip: str) -> bool:
    """Adresse aus einem Hausnetz? Eigene Liste: Python zählt auch Beispiel- und Sondernetze zu den privaten."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a.version == n.version and a in n for n in _PRIVAT)


def abweisung(ip: str) -> str:
    return (f"554 5.7.1 Netz von {ip or '?'} nicht zugelassen — in der Oberfläche des Relays "
            "unter Einstellungen → Allgemein → Relay „Erlaubte Netze“ eintragen")


def _als_netze(eintrag: str) -> list[str]:
    """Lern-Netz in beiden Schreibweisen (smtp_relay._lernbereiche): Netz oder Bereich a-b."""
    eintrag = eintrag.strip()
    try:
        if "-" in eintrag:
            a, b = (ipaddress.ip_address(t.strip()) for t in eintrag.split("-", 1))
            return [str(n) for n in ipaddress.summarize_address_range(a, b)]
        return [str(ipaddress.ip_network(eintrag, strict=False))]
    except (ValueError, TypeError) as exc:
        log.warning("SMTP-Quellnetze: Lern-Netz %r nicht übernommen: %s", eintrag, exc)
        return []


def vorbelegen() -> list[str]:
    """Einmalig beim Start: Bestand aus Geräteliste und Lern-Netzen übernehmen. Danach nie wieder
    (auch nicht, wenn der Betreiber die Liste später leert — leer heißt dann bewusst niemand)."""
    if settings_store.get(VORBELEGT):
        return []
    netze = []
    try:
        # Direkt aus der Datenbank: relay_hosts.liste() gäbe bei einem Fehler still [] zurück —
        # dann merkte sich die Vorbelegung „erledigt“ und sperrte die Geräte aus.
        import relay_hosts
        with relay_hosts._conn() as c:
            ips = [z[0] for z in c.execute("SELECT ip FROM hosts")]
    except Exception as exc:                                  # noqa: BLE001
        log.error("SMTP-Quellnetze: Geräteliste nicht lesbar (%s) — keine Vorbelegung, später erneut", exc)
        return []
    for ip in ips:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        netze.append(f"{a}/{a.max_prefixlen}")
    for eintrag in settings_store.get("SMTP_RELAY_LERN_NETZE") or []:
        netze += _als_netze(str(eintrag))
    neu = normalisieren(list(settings_store.get(SCHLUESSEL) or []) + netze)
    settings_store.update({SCHLUESSEL: neu, VORBELEGT: True})
    if neu:
        log.warning("SMTP-Quellnetze aus dem Bestand vorbelegt: %s", ", ".join(neu))
    return neu
