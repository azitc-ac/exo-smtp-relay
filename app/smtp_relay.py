"""SMTP-Relay für Geräte im eigenen Netz — Ersatz für einen Exchange vor Ort.

ZWECK
-----
Drucker, Scanner und Anwendungen liefern oft anonym per SMTP bei einem lokalen
Exchange ab. Wird der abgelöst, müssten alle Geräte umgestellt werden. Ein
Gateway vor Ort ist ohnehin mit Exchange Online verbunden und übernimmt das.

⚠️ WARUM ES GRENZEN BRAUCHT
---------------------------
`handler.py` reicht jede Nachricht unverändert weiter, deren Absender nicht in
`MAILBOX_CONFIG` steht. Ohne die Grenzen dieses Moduls leitete der Listener
also jede Post weiter, die er annimmt; die einzige Schranke wäre die
Quell-IP-Prüfung. Ein dort eingetragenes Netz wäre ein Relay ohne
Absenderprüfung, ohne Zielbeschränkung und ohne Protokoll.

Dieses Modul macht das Weiterleiten für Geräte zu einer ausdrücklichen
Einstellung mit Grenzen: Es fügt keine Fähigkeit hinzu, sondern Kontrolle.

DIE DREI GRENZEN
----------------
1. **Gerät** — nur Adressen aus der Geräteliste (`relay_hosts`).
   Es gibt bewusst nur diesen einen Weg, ein Netz freizugeben: Er prüft
   Absender und Ziel und protokolliert.
2. **Absender** — nur Domänen, die dem Tenant gehören. Ein übernommener
   Drucker soll nicht als fremde Firma versenden können.
3. **Ziel** — Vorgabe: nur Empfänger im eigenen Tenant, je Gerät umstellbar.
   Nach aussen muss auch der Exchange-Connector das Weiterleiten erlauben
   (sonst `550 5.7.54`).

DER LERNMODUS
-------------
Eine Geräteliste von Hand zu füllen setzt voraus, dass man alle Geräte kennt —
und genau das weiss beim Ablösen eines gewachsenen Exchange niemand. Der
Lernmodus schaltet deshalb einen Bereich **befristet** frei
(`SMTP_RELAY_LERN_BIS`, höchstens zwei Stunden) und legt für jedes Gerät, das
darin etwas Zulässiges einliefert, einen Eintrag an. Der Bereich darf als Netz
(`192.0.2.0/24`) oder als Spanne (`198.51.100.10-198.51.100.20`) stehen.
Danach läuft es weiter; ergänzt werden nur noch Kommentar und Ansprechpartner.

⚠️ Ein Lernbereich ist **kein** Freibrief. Ausserhalb des Zeitfensters lässt er
nichts durch — sonst wäre er eine dauerhafte Netzfreigabe ohne Geräteliste.

⚠️ NUR IM MODUS `smtp`
----------------------
Der Rückweg entscheidet, ob ein Relay überhaupt funktionieren kann. Nur der
Smarthost-Weg reicht eine Nachricht unverändert weiter — mit dem Absender, den
das Gerät gesetzt hat. Die anderen Wege können das nicht:

  `graph`  Graph sendet immer „als" ein Postfach. Ein Drucker hat keines;
           Graph antwortet `ErrorInvalidUser`.
  `imap`   APPEND legt die Nachricht in ein Zielpostfach — für interne Ziele
           denkbar, für externe nicht; als Relay-Weg ist er nicht vorgesehen.

Diese Grenze steht deshalb HIER und nicht nur in der Oberfläche: Wer den Modus
später umstellt, bekäme sonst ein Relay, das Post annimmt und dann verwirft.

⚠️ STARTTLS IST FÜR DIESE GERÄTE KEINE PFLICHT
----------------------------------------------
Ältere Geräte (Etikettendrucker, Scanner) beherrschen oft kein STARTTLS. `main._LenientSMTP.
connection_made()` nimmt die Pflicht deshalb für jede Adresse zurück, die
`ist_relay_quelle()` bejaht — und nur für die. Angeboten wird STARTTLS
weiterhin; ob ein Gerät es nutzt, hält `relay_hosts` je Gerät fest, sonst wäre
nach der Lockerung nicht mehr erkennbar, wer im Klartext liefert.

⚠️ ZUR AUSFALLRICHTUNG
----------------------
`smtp_acl.is_allowed()` lässt bei leerer Adressliste ALLES durch — bewusst, um
den Mailfluss nicht zu unterbrechen. Für ein Relay ist diese Richtung falsch:
Kennt das Gateway seine eigenen Adressen nicht, kann es weder Absender noch
Empfänger beurteilen. Dann wird das Relay verweigert. Der reguläre Mailfluss
bleibt davon unberührt — er läuft über einen anderen Zweig.
"""
from __future__ import annotations

import ipaddress
import logging
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

# Ergebnis einer Prüfung: (erlaubt, Grund fürs Protokoll, SMTP-Antwort)
ERLAUBT = (True, "", "")

# Wie lange darf ein Lernlauf höchstens dauern, und wie lange schlägt die
# Oberfläche vor. Der Lernmodus ist die einzige Betriebsart, in der sich die
# Freigabe von selbst erweitert — er gehört kurz gehalten. Eine Viertelstunde
# reicht, um an ein paar Geräten einen Testdruck auszulösen.
MAX_LERNDAUER_MIN = 120
STANDARD_LERNDAUER_MIN = 15


def _lernbereiche() -> list[tuple[int, int, int]]:
    """Die Lernbereiche als (Version, erste, letzte) Adresse — als Zahlen.

    Zwei Schreibweisen sind zugelassen, weil beide im Alltag vorkommen:

        192.0.2.0/24                      ein Netz
        198.51.100.10-198.51.100.20       ein Bereich, auch über Netzgrenzen hinweg

    Der Bereich lässt sich nicht als Netz ausdrücken (er beginnt und endet
    mitten drin), und eine Zerlegung in mehrere `/nn` wäre in der Oberfläche
    schwer nachzuvollziehen. Ein Zahlenpaar beantwortet beide Fälle.

    Die Version wird mitgeführt, damit eine IPv6-Adresse nicht rechnerisch in
    einen IPv4-Bereich fallen kann.
    """
    import settings_store
    aus: list[tuple[int, int, int]] = []
    for eintrag in settings_store.get("SMTP_RELAY_LERN_NETZE") or []:
        text = str(eintrag).strip()
        if not text:
            continue
        try:
            if "-" in text:
                von, _, bis = text.partition("-")
                a = ipaddress.ip_address(von.strip())
                b = ipaddress.ip_address(bis.strip())
                if a.version != b.version:
                    raise ValueError("gemischte Adressfamilien")
                erste, letzte = sorted((int(a), int(b)))
                aus.append((a.version, erste, letzte))
            else:
                n = ipaddress.ip_network(text, strict=False)
                aus.append((n.version, int(n.network_address),
                            int(n.broadcast_address)))
        except ValueError:
            log.warning("SMTP-Relay: %r ist kein gültiges Netz und kein "
                        "gültiger Bereich — übergangen", text)
    return aus


def lernmodus_bis() -> datetime | None:
    """Bis wann läuft der Lernmodus? None, wenn er aus oder abgelaufen ist.

    ⚠️ Das Ablaufen geschieht durch LESEN, nicht durch Schreiben. Ein Auftrag,
    der die Einstellung zum Stichzeitpunkt zurücksetzt, wäre eine zweite Stelle,
    an der die Wahrheit stünde — und liefe bei einem Neustart im falschen
    Moment gar nicht. Der Zeitpunkt allein entscheidet.

    ⚠️ Die Höchstdauer wird HIER gedeckelt, nicht nur im Formular. Wer einen
    Zeitpunkt in ferner Zukunft in die Konfigurationsdatei schreibt — von Hand
    oder aus einer Sicherung — hätte sonst ein dauerhaft lernendes Gateway,
    also genau das offene Relay, das zu vermeiden der Zweck der ganzen
    Konstruktion ist.
    """
    import settings_store
    roh = (settings_store.get("SMTP_RELAY_LERN_BIS") or "").strip()
    if not roh:
        return None
    try:
        bis = datetime.fromisoformat(roh.replace("Z", "+00:00"))
    except ValueError:
        log.warning("SMTP-Relay: %r ist kein Zeitpunkt — Lernmodus gilt als aus", roh)
        return None
    if bis.tzinfo is None:
        bis = bis.replace(tzinfo=timezone.utc)
    jetzt = datetime.now(timezone.utc)
    if bis <= jetzt:
        return None
    grenze = jetzt + timedelta(minutes=MAX_LERNDAUER_MIN)
    if bis > grenze:
        log.warning("SMTP-Relay: Lernmodus war bis %s eingetragen — auf die "
                    "Höchstdauer von %d Minuten gekürzt",
                    bis.strftime("%Y-%m-%d %H:%M"), MAX_LERNDAUER_MIN)
        return grenze
    return bis


def _im_lernbereich(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    wert = int(addr)
    return any(v == addr.version and erste <= wert <= letzte
               for v, erste, letzte in _lernbereiche())


def ist_relay_quelle(ip: str) -> bool:
    """Darf von dieser Adresse eingeliefert werden?

    Zwei Wege führen hierher: Das Gerät steht in der Geräteliste — oder der
    Lernmodus läuft und die Adresse liegt in einem Lernnetz. Ein Lernnetz
    allein lässt NICHTS durch; es ist kein Freibrief, sondern der Bereich, in
    dem gelernt werden darf.
    """
    import settings_store
    # Schalter mit Vorgabe AUS (wie GRAPH_SMTP_FALLBACK in reinject.py).
    if not settings_store.get("SMTP_RELAY_ENABLED"):
        return False
    ip = (ip or "").strip()
    if not ip:
        return False

    import relay_hosts
    eintrag = relay_hosts.host(ip)
    if eintrag is not None:
        # ⚠️ Eine Sperre schlägt den Lernmodus — und zwar durch das frühe
        # `return`. Wer hier nur `if eintrag and not gesperrt: return True`
        # schriebe und dann weiterliefe, hätte ein gesperrtes Gerät, das beim
        # nächsten Lernlauf im selben Netz wieder senden darf. Die Sperre wäre
        # dann eine Empfehlung, kein Verbot.
        if eintrag.get("gesperrt"):
            log.info("SMTP-Relay: %s ist gesperrt — abgewiesen", ip)
            return False
        return True
    return bool(lernmodus_bis()) and _im_lernbereich(ip)


def ist_vorgelagertes_gateway(ip: str) -> bool:
    """Ist diese Adresse ein vorgelagertes Gateway (Tenant-Weiterleitung)?

    Teilen sich zwei Gateways eine öffentliche Adresse, nimmt eines die Post
    aus Exchange an und reicht die des anderen Tenants byte-genau weiter. Beim
    zweiten kommt dann JEDE Post von dieser einen Adresse, und sie ist nicht in
    Microsofts Bereichen. Als gewöhnliches Gerät eingetragen, gälten für sie die
    Relay-Grenzen — und die weisen jede Post mit fremdem Absender ab, also die
    gesamte eingehende Post, die eine Transportregel ans Gateway schickt
    (etwa signierte Post von aussen oder Bestätigungsmails einer CA).

    Ein solches Gerät gilt deshalb wie der Exchange-Connector. Dieselben
    Voraussetzungen wie `ist_relay_quelle()`: Relay an, eingetragen, nicht
    gesperrt — nur nie aus dem Lernmodus, denn die Rolle setzt nur ein Mensch.
    """
    import settings_store
    if not settings_store.get("SMTP_RELAY_ENABLED"):
        return False
    import relay_hosts
    eintrag = relay_hosts.host((ip or "").strip())
    return bool(eintrag and eintrag.get("gateway") and not eintrag.get("gesperrt"))


def _eigene_domaenen() -> set[str]:
    """Domänen, die dem Tenant gehören — aus den bekannten Postfachadressen und
    `exo_mailboxes.weitere_domaenen()`: Liegen alle Postfächer einer Domäne im
    lokalen Exchange, kommt sie in den Postfachadressen nicht vor.

    Zusätzlich `TENANT_DOMAIN`, weil die Adressliste Aliasdomänen führt, die
    Startdomäne `…onmicrosoft.com` aber nicht zwingend als Postfachadresse
    auftaucht.
    """
    import exo_mailboxes
    import settings_store
    domaenen = {a.rsplit("@", 1)[-1].lower()
                for a in exo_mailboxes.known_addresses() if "@" in a}
    domaenen |= exo_mailboxes.weitere_domaenen()
    tenant = (settings_store.get("TENANT_DOMAIN") or "").strip().lower()
    if tenant:
        domaenen.add(tenant)
    return {d for d in domaenen if d}


def interne_adressen() -> set[str]:
    """Adressen, die als internes Ziel gelten: Postfächer in Exchange Online und
    die im lokalen Exchange. Leer = Postfachliste unbekannt; die lokalen allein
    zählen dann nicht, sonst gälte jedes Cloud-Postfach als fremd."""
    import exo_mailboxes
    bekannt = exo_mailboxes.known_addresses()
    return bekannt | exo_mailboxes.lokale_adressen() if bekannt else set()


def ist_intern(adresse: str, adressen: set[str]) -> bool:
    """Gilt diese Empfängeradresse als intern?

    Massgeblich ist die volle Adresse. Zusätzlich zählt ein Eintrag `@domain`
    (nur von Hand, `ADRESSEN_ZUSAETZLICH`) als ganze Domäne: Wer ohne
    App-Registrierung arbeitet, müsste sonst jede Adresse samt Aliasen pflegen.
    Der Preis ist ausdrücklich gewählt — dann gilt auch eine Adresse der Domäne
    als intern, die es nicht gibt; Exchange weist sie selbst ab.

    EINE Stelle für die Zielgrenze in `pruefe()` und für die Zählung
    „ging nach draussen?" im Handler des Relays.
    """
    a = (adresse or "").strip().lower()
    if a in adressen:
        return True
    return "@" in a and "@" + a.rsplit("@", 1)[-1] in adressen


def pruefe(absender: str, empfaenger: list[str], ip: str) -> tuple[bool, str, str]:
    """Darf diese Nachricht über das Relay? → (erlaubt, Protokollgrund, SMTP-Antwort).

    Wird NUR aufgerufen, wenn `ist_relay_quelle()` bereits zugestimmt hat.
    """
    import settings_store

    # ⚠️ Die Ausfallrichtung hängt an den ADRESSEN, nicht an den Domänen.
    #
    # `_eigene_domaenen()` ist nie leer, sobald `TENANT_DOMAIN` gesetzt ist
    # (nach jeder Einrichtung der Fall); eine Prüfung darauf griffe nie.
    # Massgeblich ist die Postfachliste: Ohne sie lässt sich kein Ziel
    # beurteilen.
    # ⚠️ Siehe Modulkopf: nur der Smarthost-Weg reicht fremde Absender
    # unveraendert weiter. Die Oberflaeche bietet das Relay deshalb nur im
    # Modus `smtp` an — durchgesetzt wird es hier, weil der Modus danach noch
    # umgestellt werden kann.
    modus = (settings_store.get("REINJECT_MODE") or "smtp").strip()
    if modus != "smtp":
        return (False,
                f"Relay von {ip} abgelehnt — der Rückweg steht auf {modus!r}; "
                "das Relay setzt den SMTP-Smarthost voraus",
                "451 4.3.2 Relay in dieser Betriebsart nicht möglich")

    adressen = interne_adressen()
    if not adressen:
        return (False,
                f"Relay von {ip} abgelehnt — die Postfachliste ist (noch) nicht "
                "bekannt, Absender und Ziel lassen sich nicht prüfen",
                "451 4.3.2 Relay temporär nicht verfügbar")

    bekannt = _eigene_domaenen()

    absender = (absender or "").strip().lower()
    domain = absender.rsplit("@", 1)[-1] if "@" in absender else ""
    if domain not in bekannt:
        if not domain:
            return (False,
                    f"Relay von {ip} abgelehnt — am Gerät ist keine vollständige Absenderadresse eingetragen",
                    "550 5.7.1 Absenderadresse fehlt oder ist unvollständig, am Gerät eintragen")
        return (False,
                f"Relay von {ip} abgelehnt — Absenderdomäne {domain} "
                "gehört nicht zu diesem Tenant",
                "550 5.7.1 Absenderdomäne für das Relay nicht zulässig")

    # Erst hier wird gelernt, nicht in `ist_relay_quelle()`: Ein Gerät soll in
    # die Liste kommen, wenn es etwas Zulässiges einliefert — nicht schon, weil
    # es eine Verbindung aufgebaut hat. Ein Portscan im Lernnetz füllte sonst
    # die Tabelle mit Adressen, die nie eine Mail geschickt haben. Dazu gehört
    # auch das Ziel: Wird die Mail unten abgelehnt, wird nichts eingetragen.
    import relay_hosts
    eintrag = relay_hosts.host(ip)
    neu = eintrag is None
    if neu:
        eintrag = {"extern": 1 if settings_store.get("SMTP_RELAY_EXTERN_VORGABE") else 0}

    if eintrag.get("extern"):
        if neu:
            relay_hosts.lerne(ip, extern=True)
        return ERLAUBT

    # Nur interne Ziele: gegen die bekannten ADRESSEN prüfen, nicht gegen die
    # Domänen. Eine Adresse der eigenen Domäne, die es nicht gibt, ist kein
    # internes Ziel — Exchange erzeugte daraus einen Unzustellbarkeitsbericht
    # nach aussen, also doch eine Zustellung nach draussen. Ausnahme nur bei
    # einem ausdrücklichen `@domain`-Eintrag von Hand, siehe `ist_intern()`.
    fremd = [e for e in empfaenger if not ist_intern(e, adressen)]
    if fremd:
        return (False,
                f"Relay von {ip} abgelehnt — Empfänger ausserhalb des Tenants oder "
                "kein bekanntes Postfach: " + ", ".join(fremd[:3]),
                "550 5.7.1 Relay nur an Empfänger im eigenen Tenant")

    if neu:
        relay_hosts.lerne(ip, extern=False)
    return ERLAUBT
