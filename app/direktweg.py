"""Direktversand im Relay: externe Empfänger über den eigenen Postfix statt über Exchange Online.

`direktversand.py` erzeugt die Postfix-Konfiguration und stellt zu. Dieses Modul
schließt es (und die DKIM-Verwaltung aus `dkim_signatur`) ans Relay an und ist der EINZIGE Weg dorthin (nur_docker.ZUGELASSEN).

Regeln des Relays für den Direktversand:

  * Nur in der Docker-Variante, mit dem Postfix-Container `mta` (nur_docker). Der Windows-Dienst
    hat keinen Direktversand.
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
import ipaddress
import logging
import re
import socket
import threading
import time

import nur_docker
import settings_store

import direktversand

log = logging.getLogger(__name__)

HINWEIS_HOSTNAME = ("Der Direktversand braucht den Hostnamen des Relays (Einstellungen → Allgemein → Relay → "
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
            "bereit": bereit(), "sperre": sperre(), "aktiv": direktversand.aktiv(),
            "ausgang_warnung": ausgang_warnung()}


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
ABGESCHLOSSEN_HALTEN_S = 3600          # Vermerk einer zugestellten Nachricht: noch kurz, für späte Wiederholungen des Geräts
UEBERGEBEN_DATEI = "direktversand_uebergeben.json"
_uebergeben: dict[str, tuple[float, frozenset[str]]] | None = None
_uebergeben_lock = threading.Lock()


def _uebergeben_pfad():
    from pathlib import Path
    import config
    return Path(config.DATA_DIR) / UEBERGEBEN_DATEI


# Empfänger, deren Übergabe an Exchange nach dem Datenende ohne Antwort blieb (Zeitüberschreitung): nur ein Vermerk
# für Protokoll und Zähler, sie werden bei einer Wiederholung erneut übergeben. Gleicher Speicher wie die übergebenen Empfänger, nur mit der Zeit dazu: {schlüssel: {empfänger: zeit}}.
_vermutlich: dict[str, dict[str, str]] = {}


def _uebergeben_laden() -> dict[str, tuple[float, frozenset[str]]]:
    """Gedächtnis aus data/ (einmal je Prozess); abgelaufene oder unlesbare Einträge entfallen."""
    global _uebergeben
    if _uebergeben is None:
        import json
        _uebergeben = {}
        try:
            roh = json.loads(_uebergeben_pfad().read_text(encoding="utf-8"))
            jetzt = time.time()
            for k, eintrag in roh.items():
                t, empf = eintrag[0], eintrag[1]
                if jetzt - float(t) <= UEBERGEBEN_HALTEN_S:
                    _uebergeben[str(k)] = (float(t), frozenset(str(e) for e in empf))
                    if len(eintrag) > 2 and eintrag[2]:
                        _vermutlich[str(k)] = {str(e): str(z) for e, z in dict(eintrag[2]).items()}
        except FileNotFoundError:
            pass
        except Exception as exc:                      # beschädigt: lieber leer als gar nicht
            log.warning("Direktversand: Gedächtnis %s unlesbar (%s) — neu begonnen",
                        UEBERGEBEN_DATEI, type(exc).__name__)
    return _uebergeben


def _uebergeben_sichern() -> None:
    import secure_io
    try:
        secure_io.write_secret_json(_uebergeben_pfad(), {
            k: [t, sorted(e)] + ([_vermutlich[k]] if _vermutlich.get(k) else [])
            for k, (t, e) in (_uebergeben or {}).items()})
    except OSError as exc:
        log.warning("Direktversand: Gedächtnis nicht gesichert (%s) — gilt nur bis zum Neustart", exc)


def nachricht_schluessel(mail_from: str, rcpt_tos: list[str], raw: bytes) -> str:
    h = hashlib.sha256()
    for teil in (mail_from or "", "\0".join(sorted(r.lower() for r in rcpt_tos))):
        h.update(teil.encode("utf-8", "surrogateescape") + b"\0")
    h.update(raw)
    return h.hexdigest()


def wiedererkennbar(raw: bytes) -> bool:
    """Trägt die Nachricht `Message-ID` oder `Date`? Nur dann heißt „gleicher Inhalt“ auch „dieselbe Nachricht“. Ein einfacher
    Alarmmelder schickt beides nicht: Seine zweite Meldung ist von einer Wiederholung nicht zu unterscheiden."""
    from email.parser import BytesHeaderParser
    try:
        kopf = BytesHeaderParser().parsebytes(raw.replace(b"\r\n", b"\n").split(b"\n\n", 1)[0] + b"\n\n")
        return any(str(kopf.get(k) or "").strip() for k in ("Message-ID", "Date"))
    except Exception:                                         # noqa: BLE001 — im Zweifel zustellen
        return False


# Wiederholungen: Das Gerät wiederholt bei 451 selbst. Das Relay verwirft nichts, warnt aber, wenn dieselbe
# Nachricht oft wiederkommt (Zähler je Nachricht, nur im Arbeitsspeicher: ein Neustart beginnt neu).
WIEDERHOLUNG_WARNUNG = 20
_versuche: dict[str, tuple[float, int]] = {}


def versuch_zaehlen(schluessel: str) -> int:
    """Einen 451-Versuch dieser Nachricht zählen; beim WIEDERHOLUNG_WARNUNG-ten (innerhalb von 24 h) einmal
    warnen und in den Dashboard-Zähler. → Anzahl der Versuche."""
    jetzt = time.time()
    with _uebergeben_lock:
        for k in [k for k, (t, _) in _versuche.items() if jetzt - t > UEBERGEBEN_HALTEN_S]:
            del _versuche[k]
        if schluessel not in _versuche and len(_versuche) >= UEBERGEBEN_MAX:
            del _versuche[min(_versuche, key=lambda k: _versuche[k][0])]
        erster, n = _versuche.get(schluessel, (jetzt, 0))
        n += 1
        _versuche[schluessel] = (erster, n)
    if n == WIEDERHOLUNG_WARNUNG:
        import bilanz
        log.warning("Dieselbe Nachricht kam %d-mal und wurde jedes Mal mit 451 beantwortet — das Gerät "
                    "wiederholt weiter; die Ursache steht im Protokoll", n)
        bilanz.zaehlen("wiederholungen")
    return n


def schon_uebergeben(schluessel: str) -> frozenset[str]:
    jetzt = time.time()
    with _uebergeben_lock:
        g = _uebergeben_laden()
        alt = [k for k, (t, _) in g.items() if jetzt - t > UEBERGEBEN_HALTEN_S]
        for k in alt:
            del g[k]
            _vermutlich.pop(k, None)
        if alt:
            _uebergeben_sichern()
        return g.get(schluessel, (0.0, frozenset()))[1]


def uebergeben_merken(schluessel: str, empfaenger: list[str], vermutlich: str | None = None, *, erkennbar: bool = True) -> None:
    """Empfänger als übergeben merken. Mit `vermutlich` (Zeit) dagegen nur den Fall vermerken: Die Übergabe an
    Exchange blieb nach dem Datenende ohne Antwort. Die Empfänger gelten NICHT als übergeben, eine Wiederholung
    geht wieder an Exchange (kein Mailverlust); der Vermerk dient Protokoll und Zähler.
    Ist die Nachricht nicht `wiedererkennbar`, gilt der Vermerk nur eine Stunde statt 24."""
    with _uebergeben_lock:
        g = _uebergeben_laden()
        if len(g) >= UEBERGEBEN_MAX and schluessel not in g:
            gestrichen = min(g, key=lambda k: g[k][0])
            del g[gestrichen]
            _vermutlich.pop(gestrichen, None)
        alt = g.get(schluessel, (0.0, frozenset()))[1]
        ab = time.time() - (0 if erkennbar else UEBERGEBEN_HALTEN_S - ABGESCHLOSSEN_HALTEN_S)
        g[schluessel] = (ab, alt if vermutlich else alt | frozenset(empfaenger))
        if vermutlich:
            _vermutlich.setdefault(schluessel, {}).update({e: vermutlich for e in empfaenger})
        _uebergeben_sichern()


def vermutlich_uebergeben(schluessel: str) -> dict[str, str]:
    """{Empfänger: Zeit der Zeitüberschreitung nach DATA} dieser Nachricht (nur zur Zählung und für das Protokoll)."""
    with _uebergeben_lock:
        _uebergeben_laden()
        return dict(_vermutlich.get(schluessel, {}))


def uebergeben_abschliessen(schluessel: str, *, erkennbar: bool = True) -> None:
    """Die Nachricht ist zugestellt und quittiert. Der Vermerk bleibt noch eine Stunde: Lief die Übergabe länger als das
    Zeitlimit des Geräts, wiederholt es danach; diese Wiederholung bekommt 250, ohne dass die Nachricht noch einmal
    übergeben wird. Danach gilt dieselbe Nachricht wieder als neu.
    Ohne `Message-ID` und `Date` (nicht `wiedererkennbar`) endet der Vermerk sofort: Die nächste gleiche Mail kann eine neue
    Meldung sein, und eine seltene doppelte Zustellung wiegt weniger als ein verlorener Alarm."""
    if not erkennbar:
        uebergeben_vergessen(schluessel)
        return
    with _uebergeben_lock:
        g = _uebergeben_laden()
        _vermutlich.pop(schluessel, None)
        if schluessel in g:
            g[schluessel] = (time.time() - (UEBERGEBEN_HALTEN_S - ABGESCHLOSSEN_HALTEN_S), g[schluessel][1])
            _uebergeben_sichern()


def uebergeben_vergessen(schluessel: str) -> None:
    with _uebergeben_lock:
        g = _uebergeben_laden()
        _vermutlich.pop(schluessel, None)
        if g.pop(schluessel, None) is not None:
            _uebergeben_sichern()


def senden(mail_from: str, rcpt_tos: list[str], content: bytes, signieren_fuer=None) -> dict:
    """An den eigenen Postfix übergeben: Kopf für den Weg
    hinaus herrichten (Date/Message-ID ergänzen, Exchange-interne Zeilen weg), DKIM-signieren,
    im internen Docker-Netz ohne TLS einliefern. Zustellen, Wiederholen und
    Unzustellbarkeitsberichte macht Postfix. Wirft bei jedem Fehler (der Handler antwortet 451).
    `signieren_fuer`: Domänen, für die signiert werden darf (Post aus Exchange Online: die des Mandanten);
    None = jede Domäne mit Schlüssel.
    → {"ziel", "antwort", "abgelehnt"} wie smarthost.send."""
    nur_docker.pruefen()
    if helo() is None:
        raise RuntimeError(HINWEIS_HOSTNAME)
    import dkim_signatur
    import smarthost
    bereinigt = direktversand.kopf_bereinigen(content)
    if signieren_fuer is not None and dkim_signatur._from_domain(bereinigt) not in {
            str(d).strip().lower() for d in signieren_fuer}:
        # Die Annahme prüft den Umschlag, signiert wird nach dem Kopf-From: Post aus Exchange Online bekommt nie
        # die Signatur einer Domäne, die nicht zum eigenen Mandanten gehört.
        log.warning("Direktversand ohne DKIM: Absenderdomäne %r gehört nicht zu den Domänen der Quelle",
                    dkim_signatur._from_domain(bereinigt) or "(leer)")
        inhalt, ergebnis = bereinigt, "fremde_domaene"
    else:
        inhalt, ergebnis = dkim_signatur.signieren(bereinigt)
    ziel = f"Direktversand ({direktversand.MTA_HOST}:{direktversand.MTA_PORT})"
    with smarthost.verbinden(direktversand.MTA_HOST, direktversand.MTA_PORT, 30) as smtp:
        smtp.ehlo()
        antwort, abgelehnt = smarthost._uebergeben(smtp, mail_from, rcpt_tos, inhalt)
    log.info("Direktversand übergeben: from=%s to=%s (%s) — %s", mail_from, rcpt_tos, ergebnis, antwort)
    return {"ziel": ziel, "antwort": antwort, "abgelehnt": abgelehnt}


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
    """Ist ausgehender Port 25 offen? (direktversand.port25_test, braucht dnspython). Ist er offen,
    wird zugleich die Ausgangsadresse über den Mailweg gemessen (`ausgang_erkennen`) — `ausgang`."""
    nur_docker.pruefen()
    ergebnis = direktversand.port25_test()
    if ergebnis.get("ok"):
        try:
            ergebnis["ausgang"] = ausgang_erkennen(nur_mailweg=True)
        except Exception as exc:                              # noqa: BLE001
            ergebnis["ausgang"] = {"ok": False, "error": str(exc)}
    return ergebnis


# ── Ausgangsadresse erkennen (Vorschlag, nie automatisch gespeichert) ─────────
# Gemessen wird über den Mailweg: EHLO an den MX großer Anbieter. Deren Antwort nennt die Adresse,
# von der die Verbindung kam — „250-mx.google.com at your service, [203.0.113.10]“. Genau die
# sehen Empfänger, und nur die zählt für SPF und PTR. Nur wenn Port 25 ausgehend gesperrt ist,
# fragt ein Webdienst — mit dem Hinweis, dass das nicht der Mailweg ist. Keine Mail, nur EHLO/QUIT.
# Gespeichert wird nur die MESSUNG (DIREKT_AUSSEN_IP_MESSUNG); die Ausgangsadresse selbst
# (DIREKT_AUSSEN_IP) setzt allein der Betreiber — hinter NAT ist sie eine bewusste Entscheidung.

MESSUNG = "DIREKT_AUSSEN_IP_MESSUNG"
# DIREKT_-Schlüssel, die nur gemessen und angezeigt werden — kein Eingabefeld, nicht über
# /api/einstellungen setzbar (tests/test_direktweg.py: Anzeige mit data-einstellung).
NUR_ANZEIGE = frozenset({MESSUNG})
WEBDIENSTE = ("https://api.ipify.org", "https://ipv4.icanhazip.com")
HINWEIS_WEBDIENST = ("nicht über den Mailweg ermittelt — Port 25 ist ausgehend gesperrt, gefragt wurde "
                     "ein Webdienst. Geht die Post über einen Smarthost, zählt dessen Adresse.")
_IP_IN_KLAMMERN = re.compile(r"\[(?:IPv6:)?([0-9A-Fa-f:.]+)\]")


_INTERN = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7"))


def _oeffentlich(ip) -> bool:
    """Kann diese Adresse eine öffentliche Ausgangsadresse sein? Nein bei privaten, CGNAT-,
    Loopback-, Link-local-, Multicast- und unbestimmten Adressen."""
    return not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified
                or any(ip.version == n.version and ip in n for n in _INTERN))


def ehlo_ip(antwort: str) -> str | None:
    """Die Adresse des Absenders aus der ersten Zeile einer EHLO-Antwort (`250-… [IP]`), sonst None.
    Nur öffentliche Adressen zählen — eine private hieße, dass etwas dazwischen sitzt."""
    for zeile in (antwort or "").splitlines():
        if not zeile.startswith("250"):
            continue
        for kandidat in _IP_IN_KLAMMERN.findall(zeile):
            try:
                ip = ipaddress.ip_address(kandidat)
            except ValueError:
                continue
            if _oeffentlich(ip):
                return str(ip)
        return None                                 # nur die erste 250-Zeile ist die Begrüßung
    return None


def _smtp_antwort(datei) -> str:
    zeilen = []
    while True:
        zeile = datei.readline(1024).decode("ascii", "replace").rstrip("\r\n")
        if not zeile:
            raise OSError("Verbindung ohne Antwort beendet")
        zeilen.append(zeile)
        if len(zeile) < 4 or zeile[3] != "-" or len(zeilen) > 50:
            return "\n".join(zeilen)


def _ehlo(host: str, timeout: float = 8.0, port: int = 25) -> str:
    """EHLO an `host`:25 über IPv4 (Postfix geht nur über IPv4 hinaus, inet_protocols) → Antwort.
    Danach QUIT; es wird nichts versandt."""
    ziel = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    with socket.create_connection(ziel, timeout=timeout) as s:
        s.settimeout(timeout)
        datei = s.makefile("rb")
        gruss = _smtp_antwort(datei)
        if not gruss.startswith("220"):
            raise OSError(f"unerwartete Begrüßung {gruss[:80]!r}")
        s.sendall(f"EHLO {helo() or socket.gethostname() or 'localhost'}\r\n".encode("ascii", "replace"))
        antwort = _smtp_antwort(datei)
        try:
            s.sendall(b"QUIT\r\n")
        except OSError:
            pass
    return antwort


def _webdienst(url: str, timeout: float = 8.0) -> str:
    import urllib.request
    import tls_vertrauen
    with urllib.request.urlopen(url, timeout=timeout,              # noqa: S310 — feste https-Adressen
                                context=tls_vertrauen.client_kontext()) as r:
        return r.read(100).decode("ascii", "replace").strip()


def _jetzt() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ausgang_erkennen(*, nur_mailweg: bool = False) -> dict:
    """Öffentliche Ausgangsadresse messen und die Messung (mit Zeitstempel) ablegen.
    → {ok, ip, quelle: mailweg|webdienst, ueber, zeit, hinweis} oder {ok: False, error}.
    Der Webdienst nur, wenn KEIN MX auf Port 25 antwortet (und nicht mit `nur_mailweg`)."""
    nur_docker.pruefen()
    fehler: list[str] = []
    port25_offen = False
    for domain in direktversand._PROBE_DOMAENEN:
        try:
            hosts = direktversand._mx_hosts(domain)
        except Exception as exc:                              # noqa: BLE001
            fehler.append(f"DNS für {domain}: {exc}")
            continue
        for host in hosts[:2]:
            try:
                antwort = _ehlo(host)
            except OSError as exc:
                fehler.append(f"{host}:25 — {exc}")
                continue
            port25_offen = True
            ip = ehlo_ip(antwort)
            if ip:
                return _messung_merken({"ip": ip, "quelle": "mailweg", "ueber": host})
            fehler.append(f"{host}: keine Adresse in der EHLO-Antwort")
    if port25_offen or nur_mailweg:
        return {"ok": False, "port25": port25_offen,
                "error": "Über den Mailweg nicht ermittelt: " + ("; ".join(fehler[-3:]) or "keine Gegenstelle")}
    for url in WEBDIENSTE:
        try:
            text = _webdienst(url)
            ip = ipaddress.ip_address(text)
        except (OSError, ValueError) as exc:
            fehler.append(f"{url}: {exc}")
            continue
        if _oeffentlich(ip):
            return _messung_merken({"ip": str(ip), "quelle": "webdienst", "ueber": url,
                                    "hinweis": HINWEIS_WEBDIENST})
        fehler.append(f"{url}: keine öffentliche Adresse ({ip})")
    return {"ok": False, "port25": False, "error": "Nicht ermittelt: " + "; ".join(fehler[-3:])}


def _messung_merken(messung: dict) -> dict:
    messung = {**messung, "zeit": _jetzt()}
    settings_store.update({MESSUNG: messung})
    log.info("Ausgangsadresse erkannt: %s (%s über %s)", messung["ip"], messung["quelle"], messung["ueber"])
    return {"ok": True, **ausgang_messung(), "warnung": ausgang_warnung()}


def _ortszeit(zeit: str) -> str:
    """Anzeige wie überall in der Oberfläche (webui.deps.ortszeit: Zeitzone aus Einstellungen →
    Betrieb), nie die rohe UTC-Zeit."""
    try:
        from webui.deps import ortszeit
    except Exception:                                         # noqa: BLE001 — ohne Oberfläche
        return (zeit or "")[:16].replace("T", " ") + " UTC"
    return ortszeit(zeit)


def ausgang_messung() -> dict:
    """Zuletzt erkannte Adresse; `zeit_anzeige` für die Oberfläche."""
    m = settings_store.get(MESSUNG)
    if not (isinstance(m, dict) and m.get("ip")):
        return {}
    return {**m, "zeit_anzeige": _ortszeit(m.get("zeit", ""))}


def ausgang_warnung() -> str:
    """Warnung, wenn die gespeicherte Ausgangsadresse von der zuletzt erkannten abweicht — leer
    sonst. Nur bei Zustellung per MX: Über einen Smarthost sehen Empfänger dessen Adresse."""
    gespeichert = (settings_store.get("DIREKT_AUSSEN_IP") or "").strip()
    m = ausgang_messung()
    if not gespeichert or not m or m["ip"] == gespeichert:
        return ""
    if (settings_store.get("DIREKT_MODUS") or "mx") != "mx":
        return ""
    wie = "über den Mailweg" if m.get("quelle") == "mailweg" else "über einen Webdienst, nicht über den Mailweg"
    return (f"Die gespeicherte Ausgangsadresse {gespeichert} weicht von der erkannten {m['ip']} ab "
            f"({wie} gemessen am {m['zeit_anzeige']}). SPF- und PTR-Vorschläge der DNS-Prüfung beruhen "
            f"auf {gespeichert}; passen sie nicht zur Adresse, die Empfänger sehen, landet Post eher im "
            "Spam oder wird abgewiesen.")


def ausgang_taeglich() -> dict | None:
    """Tageslauf: neu messen, solange der Direktversand eingeschaltet ist (nur Docker)."""
    if not nur_docker.aktiv() or not settings_store.get("DIREKT_ENABLED"):
        return None
    return ausgang_erkennen()


def mta_erreichbar() -> bool:
    """Nimmt der Postfix-Container Verbindungen an? Dieselbe Messung wie in status()."""
    nur_docker.pruefen()
    return bool(direktversand.status()["erreichbar"])


def status() -> dict:
    """Postfix-Container erreichbar, und was meldet er? (direktversand.status) Dazu die Warnung,
    wenn die gespeicherte Ausgangsadresse von der zuletzt erkannten abweicht."""
    nur_docker.pruefen()
    return {**direktversand.status(), "aktiv": direktversand.aktiv(), "bereit": bereit(), "sperre": sperre(),
            "ausgang": ausgang_messung(), "ausgang_warnung": ausgang_warnung()}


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
            "docker": nur_docker.aktiv(), "dkim_alt_tage": dkim_signatur.ALT_EINTRAG_TAGE,
            "ausgang": ausgang_messung(), "ausgang_warnung": ausgang_warnung()}
