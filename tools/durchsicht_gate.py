#!/usr/bin/env python3
"""Durchsicht-Gate: rendert ALLE Seiten der Weboberfläche und vergleicht mit der Abnahme.

Jedes Release rendert jede Seite (hell/dunkel × 1440/390 px) samt laufender Zustände (Aktualisierung,
Suche im Protokoll) und bildet je Bild zwei Werte:
  T  Prüfsumme des sichtbaren Textes (exakt: jede Textänderung schlägt an, schriftunabhängig),
  S  grobes Raster des Bildes (Helligkeit je Zelle, 16 Stufen, zlib+base64) — vergleicht mit kleiner
     Toleranz, damit Schriftglättung nicht rot färbt, jede Änderung des Aufbaus oder der Farben aber schon.
„Geändert“ heißt: weicht von docs/durchsicht/<version>.txt ab. Eine Seite, die nach der Abnahme
verändert wurde, ist damit rot; ohne Datei ist es ebenfalls rot.

Aufruf:
    durchsicht_gate.py rendern <ordner>                 Bilder + summen.txt
    durchsicht_gate.py abnahme <ordner> <version> [--angesehen MUSTER[,MUSTER…]] [bekannt …]
                                                       schreibt docs/durchsicht/<version>.txt aus summen.txt
                                                       (erst NACH dem Ansehen der Bilder); `--angesehen` trägt in der
                                                       Vermerkdatei (Ordner VERMERKE) die Summe des PNG für jede
                                                       Szene ein, die auf ein Muster (fnmatch) passt (höchstens 10 je
                                                       Aufruf; das Bild muss im Ordner liegen)
    durchsicht_gate.py offen <ordner> <version>          Szenen, deren Summe sich gegenüber der Vorreferenz geändert hat
                                                       (oder neu ist) und die in der Vermerkdatei noch nicht angesehen sind
    durchsicht_gate.py vermerke <version>               Sperre vor dem Tag: jede geänderte oder neue Szene der Referenz
                                                       <version> hat in der Vermerkdatei einen Vermerk (Exit 1 sonst,
                                                       auch wenn der Ordner nicht gesetzt ist)
    durchsicht_gate.py pruefen <version> [<ordner>]     rendert neu und vergleicht mit der Abnahme
    durchsicht_gate.py vergleichen <ordner> <datei>     nur Vergleich, Liste der Abweichungen

Die Referenz enthält nur die Bildsummen. Welche Szenen angesehen wurden, steht je Fassung in einer Datei
<VERMERKE>/<version>.txt (Ordner aus der Umgebungsvariable DURCHSICHT_VERMERKE): je Zeile
`<szene>	angesehen=<Bildsumme>` (12 Zeichen, sha256 des angesehenen PNG). Ab ANGESEHEN_AB ist ein Vermerk Pflicht für jede Szene,
deren Summe sich gegenüber der Vorreferenz geändert hat oder die neu ist (tests/test_durchsicht_referenz_ok.py; ist der
Ordner nicht gesetzt, etwa in der CI, wird dort nicht geprüft — die Sperre `vermerke` schlägt dann fehl).

Feste Schrift: DejaVu Sans (fonts-dejavu). Fehlt sie, bricht der Lauf ab (Umgebungsvariable
DURCHSICHT_VORSCHAU=1 erlaubt eine Vorschau mit anderer Schrift; sie ist nie Grundlage einer Abnahme).
"""
from __future__ import annotations

import base64
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
ABNAHME = WURZEL / "docs" / "durchsicht"
VERMERKE = Path(os.environ["DURCHSICHT_VERMERKE"]) if os.environ.get("DURCHSICHT_VERMERKE") else None   # Ordner der Vermerke
BREITEN = {"breit": (1440, 900), "schmal": (390, 844)}
RASTER = (32, 48)            # Zellen (Breite, Höhe)
STUFEN = 16
# Toleranz: Anteil der Zellen, die um mehr als eine Stufe abweichen dürfen, und Höhe des Bildes (px).
TOLERANZ_ZELLEN = 0.01
TOLERANZ_HOEHE = 2
KOPF = "# Referenzsummen der Oberflächenbilder (erzeugt mit tools/durchsicht_gate.py, feste Schrift DejaVu Sans)\n"

# Fehlerbänder und Warnzeilen, die ein Bild trägt: die Bänder der Kopfleiste (ohne Hinweise auf neue Fassung und Lernmodus),
# die Warnungen des Dashboards und Statuszeilen im Zustand „fehler“ oder „warn“. Eine Szene darf nur die Bänder zeigen,
# die in ERWARTETE_BAENDER stehen; jedes andere bricht den Lauf ab (der Testaufbau soll den Normalbetrieb zeigen).
BAENDER_JS = """() => {
  const sichtbar = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length) && !e.closest('[hidden]');
  const aus = [];
  document.querySelectorAll('#relay-aus-banner,#adressen-banner,#speicher-banner,#tls-ablauf-banner,'
    + '#zustellfehler-banner,#tls-neustart-banner,#passwort-banner').forEach(e => { if (sichtbar(e)) aus.push('band:' + e.id); });
  document.querySelectorAll('#db-warnungen > *').forEach(e => {
    if (sichtbar(e)) aus.push('dashboard:' + e.textContent.trim().replace(/\\s+/g, ' ').slice(0, 45));
  });
  document.querySelectorAll('.statuszeile[data-zustand="fehler"],.statuszeile[data-zustand="warn"],.statuszeile[data-zustand="warnung"]')
    .forEach(e => { if (sichtbar(e)) aus.push('status:' + (e.dataset.statuszeile || e.id) + ':' + e.dataset.zustand); });
  return aus;
}"""
ERWARTETE_BAENDER: dict[str, tuple] = {
    "aktualisierung-fehler": ("status:akt-lauf-titel:fehler",),
    "dashboard-meldungen": ("dashboard:1 Nachricht wurde 20-mal oder öfter wiederhol", "dashboard:2 Mailschleifen erkannt (letzte 30 Tage): Pos",
                            "dashboard:3 Empfänger endgültig abgelehnt (letzte 30 Ta", "dashboard:Empfänger-Bilanz verletzt: In den letzten 30 ",
                            "dashboard:2 Verbindungen mit PROXY-Vorspann von einer n",
                            "dashboard:2 Mails mit fremder Domäne im Von, 1 Mail ohn"),
    "dashboard-ohne-zertifikat": ("dashboard:Kein TLS-Zertifikat. Der Listener bietet kein",),
    "dashboard-rueckweg-umstellung": ("dashboard:Zustellung an Exchange nicht eingerichtet. Da", "status:db-gesamt-stand:warnung"),
    "dashboard-sonderbetrieb": ("dashboard:Sonderbetrieb: Exchange Online als Absender (",),
    "einstellungen-spezial-an-ohne-direktversand": ("status:exo-annahme-aktiv:warnung",),
}

STIL = ("*{animation:none!important;transition:none!important;caret-color:transparent!important;"
        "font-family:'DejaVu Sans',sans-serif!important}")


def logo_ruhend(svg: str) -> str:
    """Das Anmelde-Logo ist ein SVG im <img> mit eigener Animation (kleine Umschläge fliegen ~2 s). Weder
    `animation:none` der Seite noch `reduced_motion` des Browsers erreichen es dort — das Bild hinge vom
    Zeitpunkt der Aufnahme ab. Hier bekommt es dieselbe Regel, die der Browser bei „weniger Bewegung“
    anwendet: die kleinen Umschläge fehlen, das Endbild steht."""
    return svg.replace("</style>", ".post{display:none!important}</style>", 1)


VERSION_MASKE = re.compile(r"\bv\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?\b")   # nur mit „v“: Datumsangaben bleiben stehen


# ───────────────────────────── Vergleich (ohne Browser) ─────────────────────────────

def signatur_packen(stufen: bytes) -> str:
    return base64.b64encode(zlib.compress(stufen, 9)).decode("ascii")


def signatur_lesen(s: str) -> bytes:
    return zlib.decompress(base64.b64decode(s))


def zeile(name: str, hoehe: int, text: str, sig: str) -> str:
    return f"{name}\tH={hoehe}\tT={text}\tS={sig}"


def zeilen_lesen(inhalt: str) -> dict[str, dict]:
    aus = {}
    for z in inhalt.splitlines():
        if not z.strip() or z.startswith("#"):
            continue
        teile = z.rstrip().split("\t")
        werte = {t.split("=", 1)[0]: t.split("=", 1)[1] for t in teile[1:] if "=" in t}
        aus[teile[0]] = {"H": int(werte["H"]), "T": werte["T"], "S": werte["S"], "ok": "ok" in teile[1:],
                         "P": werte.get("P", "").strip()}
    return aus


def vermerke_pfad(version: str) -> Path:
    return (VERMERKE or Path("nicht-gesetzt")) / f"{version}.txt"


def vermerke_vorhanden() -> bool:
    """Der Ordner der Vermerke ist gesetzt und erreichbar (er selbst oder sein Elternordner existiert)."""
    return VERMERKE is not None and (VERMERKE.is_dir() or VERMERKE.parent.is_dir())


def vermerke_lesen(version: str) -> dict[str, str]:
    """Szene → Bildsumme des angesehenen Bildes, aus der Vermerkdatei (leer, wenn es sie nicht gibt)."""
    pfad = vermerke_pfad(version)
    aus = {}
    if pfad.is_file():
        for z in pfad.read_text(encoding="utf-8").splitlines():
            if not z.strip() or z.startswith("#"):
                continue
            teile = z.rstrip().split("\t")
            wert = next((t.split("=", 1)[1].strip() for t in teile[1:] if t.startswith("angesehen=")), "")
            aus[teile[0]] = wert
    return aus


def ohne_ok(inhalt: str) -> list[str]:
    """Namen der Zeilen einer Referenzdatei, die nicht mit „ok“ bestätigt sind (nicht angesehen)."""
    return [n for n, v in zeilen_lesen(inhalt).items() if not v["ok"]]


# Ab dieser Fassung muss jede geänderte oder neue Szene in der Referenz als angesehen eingetragen sein.
ANGESEHEN_AB = (0, 3, 25)
_ANGESEHEN = re.compile(r"^([0-9a-f]{12})$")      # Bildsumme des angesehenen PNG (zwölf Hexzeichen)
MAX_ANGESEHEN_JE_AUFRUF = 10       # ein Aufruf von `abnahme --angesehen` trägt höchstens so viele Szenen ein


def fassung(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.match(r"(\d+)\.(\d+)\.(\d+)", version).groups())


def rang(version: str) -> tuple[int, ...]:
    """Reihenfolge der Fassungen: 0.3.26-beta kommt vor 0.3.26 (die Stable ist die Beförderung der Beta)."""
    return fassung(version) + (0 if "-beta" in version else 1,)


def vorreferenz(version: str, ordner: Path | None = None) -> Path | None:
    """Die jüngste Referenzdatei, die in der Reihenfolge der Fassungen vor `version` liegt. Die Beta derselben Nummer
    zählt für die Stable als Vorgängerin: Beförderung ohne geänderte Oberfläche braucht keine neue Ansicht."""
    ordner = ordner or ABNAHME
    davor = [(rang(p.stem), p) for p in ordner.glob("*.txt")
             if re.match(r"\d+\.\d+\.\d+", p.stem) and rang(p.stem) < rang(version)]
    return max(davor)[1] if davor else None


def geaendert_ohne_ansicht(neu: dict[str, dict], vor: dict[str, dict], vermerke: dict[str, str] | None = None) -> list[str]:
    """Szenen, deren Summe gegenüber der Vorreferenz abweicht (oder die neu sind) und die in `vermerke` (Szene → Summe) keinen gültigen Eintrag tragen: die Summe des angesehenen Bildes — sie muss die der Zeile (P) sein."""
    vermerke = vermerke or {}
    offen = []
    for name in sorted(neu):
        m = _ANGESEHEN.match(vermerke.get(name, ""))
        if m and neu[name].get("P") and m.group(1) == neu[name]["P"]:
            continue
        if name not in vor or vergleichen({name: neu[name]}, {name: vor[name]}, ok_pflicht=False):
            offen.append(name)
    return offen


def vermerke_sperre(version: str) -> int:
    """Sperre vor dem Tag: Exit 0 nur, wenn jede geänderte oder neue Szene der Referenz einen Vermerk in der
    Vermerkdatei hat. Fehlt der Ordner oder die Referenz, ist das ein Fehler (Exit 1), kein Überspringen."""
    datei = abnahme_pfad(version)
    if not datei.is_file():
        print(f"KEINE SPERRE FREI: {_kurz(datei)} fehlt")
        return 1
    if not vermerke_vorhanden():
        print(f"KEINE SPERRE FREI: der Ordner der Vermerke ist nicht erreichbar ({VERMERKE}); Umgebungsvariable DURCHSICHT_VERMERKE setzen")
        return 1
    vor = vorreferenz(version)
    if fassung(version) < ANGESEHEN_AB or vor is None:
        print("keine Vorreferenz oder vor ANGESEHEN_AB: nichts zu prüfen")
        return 0
    offen = geaendert_ohne_ansicht(zeilen_lesen(datei.read_text(encoding="utf-8")),
                                   zeilen_lesen(vor.read_text(encoding="utf-8")), vermerke_lesen(version))
    for n in offen:
        print("OHNE VERMERK", n)
    print("Vermerke:", "vollständig" if not offen else f"{len(offen)} Szene(n) ohne Vermerk")
    return 1 if offen else 0


def vergleichen(neu: dict[str, dict], alt: dict[str, dict], ok_pflicht: bool = True) -> list[str]:
    """Liste der Abweichungen (leer = abgenommener Stand). ok_pflicht=False: zwei Läufe untereinander."""
    meldungen = []
    for name in sorted(set(neu) | set(alt)):
        if name not in alt:
            meldungen.append(f"{name}: nicht abgenommen (neues Bild)")
            continue
        if name not in neu:
            meldungen.append(f"{name}: in der Abnahme, aber nicht mehr gerendert")
            continue
        a, n = alt[name], neu[name]
        if ok_pflicht and not a.get("ok"):
            meldungen.append(f"{name}: in der Abnahme nicht mit „ok“ bestätigt")
        if a["T"] != n["T"]:
            meldungen.append(f"{name}: Text geändert")
        if abs(a["H"] - n["H"]) > TOLERANZ_HOEHE:
            meldungen.append(f"{name}: Höhe {a['H']} → {n['H']}")
        sa, sn = signatur_lesen(a["S"]), signatur_lesen(n["S"])
        if len(sa) != len(sn):
            meldungen.append(f"{name}: Raster anders")
            continue
        abweichend = sum(1 for x, y in zip(sa, sn) if abs(x - y) > 1)
        if abweichend / len(sa) > TOLERANZ_ZELLEN:
            meldungen.append(f"{name}: Aussehen geändert ({abweichend} von {len(sa)} Zellen)")
    return meldungen


def _kurz(pfad: Path) -> str:
    try:
        return str(pfad.relative_to(WURZEL))
    except ValueError:
        return str(pfad)


def abnahme_pfad(version: str) -> Path:
    return ABNAHME / f"{version}.txt"


def pruefen_gegen(version: str, neu: dict[str, dict]) -> list[str]:
    pfad = abnahme_pfad(version)
    if not pfad.exists():
        return [f"Keine Abnahme: {_kurz(pfad)} fehlt — Bilder rendern, ansehen, mit "
                f"`durchsicht_gate.py abnahme <ordner> {version}` festhalten."]
    return vergleichen(neu, zeilen_lesen(pfad.read_text(encoding="utf-8")))


# ───────────────────────────── Rendern (Browser) ─────────────────────────────

def _schrift_vorhanden() -> bool:
    if os.environ.get("DURCHSICHT_VORSCHAU") == "1":
        return True
    try:
        aus = subprocess.run(["fc-list"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "DejaVu Sans" in aus


# Feste Zeilen für das Protokoll: kurz, mittel und eine sehr lange (Umbruch bzw. Überlauf des Kastens).
LOG_ZEILEN = [
    "2026-12-01 10:00:01 INFO  Einlieferung von 192.168.1.50 angenommen",
    "2026-12-01 10:00:02 WARNING Gerät 192.168.1.77 nicht in der Liste, Mail abgewiesen",
    "2026-12-01 10:00:03 ERROR Zustellung an partner@example.com abgelehnt: 550 5.7.1 " + "Antwort des fremden Servers " * 8,
    "2026-12-01 10:00:04 INFO  Verbindung beendet",
]


# Feste Zeilen für das Postfix-Protokoll: zugestellt, zurückgestellt, abgewiesen (mit langer Antwort).
POSTFIX_ZEILEN = [
    "Dec 01 12:00:01 relay postfix/smtpd[1492]: AAA111: client=relay[172.29.0.2]",
    "Dec 01 12:00:02 relay postfix/smtp[1698]: AAA111: to=<ziel@example.net>, relay=mx.example.net[192.0.2.27]:25, "
    "delay=1.1, dsn=2.0.0, status=sent (250 2.0.0 OK)",
    "Dec 01 12:10:31 relay postfix/smtp[1701]: BBB222: to=<spaet@example.net>, relay=none, delay=30, dsn=4.4.1, "
    "status=deferred (connect to mx.example.net[192.0.2.27]:25: Connection timed out)",
    "Dec 01 12:20:02 relay postfix/smtp[1703]: CCC333: to=<weg@example.net>, relay=mx.example.net[192.0.2.27]:25, "
    "delay=1, dsn=5.1.1, status=bounced (host mx.example.net said: " + "550-5.1.1 Antwort des fremden Servers " * 4 + ")",
]


def _umgebung() -> None:
    # Fester Pfad: Das Datenverzeichnis steht in Seiten (Backup, Fußzeile, Protokollpfad) — ein
    # zufälliger Name änderte Text und Zeilenumbruch bei jedem Lauf.
    daten = Path(tempfile.gettempdir()) / "durchsicht-gate-daten"
    shutil.rmtree(daten, ignore_errors=True)
    daten.mkdir(parents=True)
    (daten / "mta" / "log").mkdir(parents=True)
    (daten / "mta" / "log" / "postfix.log").write_text("\n".join(POSTFIX_ZEILEN) + "\n", encoding="utf-8")
    os.environ["DATA_DIR"] = str(daten)
    os.environ["RELAY_BETRIEBSART"] = "docker"
    os.environ.setdefault("PWSH", "pwsh-gibt-es-hier-nicht")
    sys.path.insert(0, str(WURZEL / "app"))
    import settings_store
    import direktversand
    settings_store.update({
        "PUBLIC_HOSTNAME": "relay.firma.at", "TENANT_DOMAIN": "firma.at", "GATEWAY_NAME": "Relay Firma",
        "SMTP_QUELL_NETZE": ["192.168.1.0/24"], "DIREKT_ENABLED": True, "DIREKT_MODUS": "mx",
        "DIREKT_AUSSEN_IP": "192.0.2.10", "DKIM_DOMAINS": {}, "DOMAIN_ROUTES": {"partner.example": "exo"},
        "SETUP_COMPLETE": True, "UPDATE_KANAL": "beta",
        # Eigenes Kennwort gesetzt wie im Normalbetrieb: sonst trüge jede Seite das Band „Startpasswort aktiv“.
        "ADMIN_PASSWORD_HASH": "gate-festes-kennwort-hash",
        # Rückweg eingerichtet wie im Normalbetrieb: sonst trüge jedes Dashboard-Bild das Fehlerband „Kein Rückweg konfiguriert“.
        "EXO_SMARTHOST": "firma-at.mail.protection.outlook.com",
        # Automatische Erneuerung eingeschaltet wie im Normalbetrieb mit Let's Encrypt
        "LE_AUTO_RENEW": True, "LE_METHODE": "http01",
    })
    import relay_hosts
    relay_hosts.speichern("192.168.1.50", kommentar="Scanner", extern=True)
    # Postfachliste bekannt und Listener läuft wie im Normalbetrieb: sonst trüge jede Seite das Band „Keine Postfachadressen
    # bekannt“ und die Leiste „offline“ (/health antwortet 503, solange kein Listener bedient).
    import exo_mailboxes
    exo_mailboxes.known_addresses = lambda: {"chefin@firma.at", "lager@firma.at"}
    exo_mailboxes.zustand = lambda: {"postfaecher": 2, "handeintraege": 0, "letzter_erfolg": "2026-12-01T08:00:00+00:00",
                                     "letzter_fehler": "", "abfrage_moeglich": True, "abfrage_hinweis": "", "cache_datei": True}
    import runtime_state
    from types import SimpleNamespace
    runtime_state.smtp_controller = SimpleNamespace(server=True)
    from datetime import datetime, timezone
    direktversand.status = lambda: {"erreichbar": True, "bericht": {
        "stand": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "heute": {"gesendet": 12, "zurueckgestellt": 1, "abgewiesen": 0}, "warteschlange": 0}}
    direktversand.port25_test = lambda: {"ok": True, "host": "mx.example.com",
                                         "antwort": "220 mx.example.com ESMTP"}
    import aktualisierung
    import config
    aktualisierung.zustand = lambda: _akt(config.VERSION, "ruhe", "")
    # Der freie Platz ist je Rechner anders (Runner, Entwicklerrechner): fester Wert, sonst wäre jedes Bild davon abhängig.
    import speicher
    speicher.stand = lambda *a, **k: {"zustand": "ok", "text": "52,0 GB frei von 120,0 GB (43 %)", "frei": 52 * 1024 ** 3,
                                       "gesamt": 120 * 1024 ** 3, "anteil_frei": 0.43, "protokoll_bytes": 0}
    # Die eigene Adresse des Rechners steht im Hinweis der Namensprüfung und ist je Rechner anders:
    # eine feste Adresse, sonst änderte jeder Läufer den Text.
    import bilanz
    bilanz.stand = bilanz.stand_offen = lambda: dict.fromkeys(bilanz.NAMEN, 0)
    import dns_pruefung
    dns_pruefung.eigene_adressen = lambda: {"10.99.0.7"}
    dns_pruefung.ausgangsadressen = lambda: {"10.99.0.7"}


def _akt(aktuell: str, zustand: str, text: str, nach: str = "0.0.1", compose_hinweis: str = "", helfer_veraltet: bool = False) -> dict:
    return {"ok": True, "aktuell": aktuell, "betriebsart": "docker", "bereit": True, "hinweis": "", "offline": False,
            "ruecknahme_offen": False, "paket": "x", "schluessel": True, "kanal": "beta", "intervall": 24,
            "stand": {"neueste": "9.9.9-beta", "verfuegbar": True, "geprueft": "2026-12-01T10:00:00Z"},
            "status": {"zustand": zustand, "text": text, "zeit": "2026-12-01T10:00:00Z", "von": aktuell, "nach": nach,
                       "compose_hinweis": compose_hinweis},
            "docker": {"image": "x", "befehl": "x", "installationsart": "ghcr", "helfer_veraltet": helfer_veraltet}, "zeit": 0}


MASKE_JS = """(ver) => {
  const re = new RegExp(%s, 'g');
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const uhr = /\\b\\d\\d:\\d\\d(:\\d\\d)?\\b/g;      // Uhrzeiten im Protokoll des Lauf-Kastens
  for (let n = w.nextNode(); n; n = w.nextNode()) n.nodeValue = n.nodeValue.replace(re, 'vX').split(ver).join('vX').replace(uhr, 'hh:mm');
  return document.body.innerText;
}""" % json.dumps(VERSION_MASKE.pattern)

RASTER_JS = """async ([b64, bw, bh, stufen]) => {
  const bild = new Image(); bild.src = 'data:image/png;base64,' + b64; await bild.decode();
  const c = document.createElement('canvas'); c.width = bw; c.height = bh;
  const g = c.getContext('2d'); g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
  g.drawImage(bild, 0, 0, bw, bh);
  const d = g.getImageData(0, 0, bw, bh).data, aus = [];
  for (let i = 0; i < d.length; i += 4) {
    const y = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
    aus.push(Math.min(stufen - 1, Math.floor(y / 256 * stufen)));
  }
  return [aus, bild.height];
}"""


def _ruhe(seite, versuche: int = 30) -> None:
    """Wartet, bis die Seite fertig nachgeladen hat: Schriften da und die Höhe dreimal hintereinander gleich."""
    seite.evaluate("() => document.fonts.ready")
    gleich, letzte = 0, -1
    for _ in range(versuche):
        h = seite.evaluate("() => document.documentElement.scrollHeight")
        gleich = gleich + 1 if h == letzte else 0
        letzte = h
        if gleich >= 3:
            break
        seite.wait_for_timeout(300)
    # statusZeigen setzt „data-neu“ (Aufleuchten, bei „weniger Bewegung“ ein Rahmen) und nimmt es nach 1,6 s
    # wieder weg — ob die Aufnahme davor oder danach fällt, hinge sonst vom Tempo des Läufers ab. Das Bild
    # zeigt immer den Ruhezustand.
    seite.evaluate("() => document.querySelectorAll('[data-neu]').forEach(e => e.removeAttribute('data-neu'))")


def fehler_sammeln(seite) -> list[str]:
    """Hängt Wächter an die Seite: jede Antwort mit Status ≥ 500, jede Fehlermeldung der Browser-Konsole und jeder
    nicht abgefangene JavaScript-Fehler landen in der zurückgegebenen Liste. Ausgenommen ist nur das
    Live-Protokoll (/log/stream), das die Durchsicht absichtlich abbricht. Ein leeres Bild wegen eines 500 darf nie grün
    durchgehen."""
    liste: list[str] = []
    bewusst = ("/log/stream",)
    seite.on("response", lambda a: liste.append(f"Antwort {a.status} auf {a.url}")
             if a.status >= 500 and not any(b in a.url for b in bewusst) else None)
    seite.on("console", lambda m: liste.append(f"Konsole: {m.text} ({(m.location or {}).get('url', '')})")
             if m.type == "error" and "net::ERR_FAILED" not in m.text      # vom Gate abgebrochene Anfrage (Live-Protokoll, gehaltene Suche)
             and not any(b in (m.location or {}).get("url", "") for b in bewusst) else None)
    seite.on("pageerror", lambda e: liste.append(f"JS-Fehler: {e}"))
    seite._durchsicht_fehler = liste
    return liste


def rendern(ziel: Path) -> dict[str, dict]:
    if not _schrift_vorhanden():
        sys.exit("Feste Schrift fehlt: DejaVu Sans (Paket fonts-dejavu). Ohne sie sind Prüfsummen nicht vergleichbar.")
    ziel.mkdir(parents=True, exist_ok=True)
    _umgebung()
    from fastapi.testclient import TestClient
    from playwright.sync_api import sync_playwright
    from webui.app import app
    # App und Connector eingerichtet wie im Normalbetrieb (sonst stünden dort zwei gelbe Statuszeilen).
    from webui.routen import einstellungen as _einst
    _einst._anbindung = lambda: {
        "app": {"zustand": "ok", "text": "App eingerichtet, nur Leserechte · Auth-Zertifikat gültig bis 01.11.2027"},
        "connector": {"zustand": "ok", "text": "Connector angelegt am 01.12.2026 10:00, erkannt am Zertifikat für relay.firma.at"}}
    from webui.deps import _check_auth
    import config

    angemeldet = {"ja": True}
    app.dependency_overrides[_check_auth] = lambda: "admin"
    client = TestClient(app, base_url="https://testserver")
    sums: dict[str, dict] = {}
    gehalten: list = []

    def weiter(route):
        a = route.request
        pfad = a.url.replace("https://testserver", "")
        if pfad.split("?")[0] == "/api/aktualisierung" and ZUSTAND.get("api"):
            route.fulfill(status=200, body=json.dumps(ZUSTAND["api"]), headers={"content-type": "application/json"})
            return
        if pfad.split("?")[0] == "/static/login-logo.svg":
            svg = (WURZEL / "app" / "webui" / "static" / "login-logo.svg").read_text(encoding="utf-8")
            route.fulfill(status=200, body=logo_ruhend(svg), headers={"content-type": "image/svg+xml"})
            return
        if pfad.startswith("/log/stream"):
            route.abort()                      # Dauerverbindung: der TestClient wartete ewig auf ihr Ende
            return
        if pfad.startswith("/api/logs/search") and ZUSTAND.get("suche_halten"):
            gehalten.append(route)             # Antwort bleibt aus: die Suche läuft mitten im Bild
            return
        if angemeldet["ja"]:
            app.dependency_overrides[_check_auth] = lambda: "admin"
        else:
            app.dependency_overrides.pop(_check_auth, None)
        try:
            r = client.request(a.method, pfad, content=a.post_data_buffer,
                               headers={"content-type": a.headers.get("content-type", "")}, follow_redirects=False)
            route.fulfill(status=r.status_code, body=r.content,
                          headers={"content-type": r.headers.get("content-type", "text/html"),
                                   **({"location": r.headers["location"]} if "location" in r.headers else {})})
        except Exception as exc:                                  # noqa: BLE001
            route.fulfill(status=599, body=str(exc))

    ZUSTAND: dict = {}
    import aktualisierung
    # Seite und Abfrage melden denselben Zustand: sonst startet der Lauf-Kasten gar nicht erst.
    aktualisierung.zustand = lambda: ZUSTAND.get("seite") or ZUSTAND.get("api") or _akt(config.VERSION, "ruhe", "")
    # Zähler der Empfänger-Bilanz: sonst 0 (die Hinweise erscheinen dann nicht), in der Szene „dashboard-meldungen“ gesetzt.
    import bilanz
    bilanz.stand = bilanz.stand_offen = lambda: ZUSTAND.get("bilanz") or dict.fromkeys(bilanz.NAMEN, 0)   # Dashboard liest stand_offen

    # Zustand der Karte „Smarthost für Exchange Online“: sonst der echte (Mandanten-ID unbekannt → gesperrt), in den
    # Szenen „einstellungen-annahme-…“ fest gesetzt (eingeschaltet, mit Zählern; mit und ohne laufenden Direktversand).
    # Zertifikat vorhanden wie im Normalbetrieb, für ALLE Szenen: sonst trüge jede Seite mit Zertifikatsanzeige das Band
    # „Kein gültiges Zertifikat“. Feste Werte (Datum und Restlaufzeit je Lauf anders wären ein anderes Bild je Lauf).
    # Eine Szene, die das Fehlen zeigen soll, setzt ZUSTAND["tls_fehlt"].
    import tls_cert
    _tls_echt = tls_cert.info
    TLS_VORHANDEN = {"vorhanden": True, "hostnames": ["relay.firma.at"], "not_after": "2027-03-01T12:00:00+00:00",
                     "tage_rest": 80, "selbstsigniert": False, "staging": False, "ca_signiert": True,
                     "lets_encrypt": True, "oeffentlich": True, "aussteller": "CN=R11,O=Let's Encrypt,C=US",
                     "aussteller_name": "R11", "aussteller_anzeige": "Let's Encrypt (R11)",
                     "fingerabdruck": "AB:CD:EF:01:23:45:67:89:AB:CD:EF:01:23:45:67:89:AB:CD:EF:01"}
    tls_cert.info = lambda *a, **k: _tls_echt(*a, **k) if ZUSTAND.get("tls_fehlt") else dict(TLS_VORHANDEN)
    # Namensauflösung und certbot wie im Betrieb: Auf dem Rechner des Gates löst der Name nicht auf (und je Rechner mit
    # anderer Adresse), und certbot fehlt — beides trüge Warnzeilen, die ein Betreiber im Normalbetrieb nicht sieht.
    import dns_pruefung
    import le_certbot
    dns_pruefung.pruefen = lambda name, **k: (
        {"ok": True, "name": name, "adressen": ["192.0.2.20"], "eigene": ["192.0.2.20"],
         "hinweis": f"{name} löst auf (192.0.2.20). Ob das der Docker-Host ist, lässt sich im Container nicht prüfen."}
        if name else {"ok": False, "name": "", "adressen": [], "eigene": [], "hinweis": ""})
    le_certbot.verfuegbar = lambda: True
    le_certbot.verwaltet = lambda: True          # das Zertifikat kam über certbot: „wird automatisch erneuert“, kein Warnkasten
    import exo_quelle
    _exo_echt = exo_quelle.zustand
    exo_quelle.zustand = lambda: ZUSTAND.get("exo_annahme") or _exo_echt()

    def aufnehmen(seite, name: str, thema: str, breite: str) -> None:
        _ruhe(seite)
        # Die Hinweise der Übersicht liegen in einem Aufklapper: offen aufnehmen, sonst zeigte kein Bild ihren Text.
        seite.evaluate("() => { const h = document.getElementById('db-hinweise'); if (h) h.open = true; }")
        baender = sorted(set(seite.evaluate(BAENDER_JS)))
        if os.environ.get("DURCHSICHT_BAENDER_ERFASSEN") == "1":
            print(f"BAND {name}: {baender}")
        elif set(baender) - set(ERWARTETE_BAENDER.get(name, ())):
            sys.exit(f"{name}: Fehlerband ohne Absicht im Bild: {sorted(set(baender) - set(ERWARTETE_BAENDER.get(name, ())))} — "
                     "der Testaufbau zeigt den Normalbetrieb; soll die Szene das Band zeigen, steht es in ERWARTETE_BAENDER")
        if getattr(seite, "_durchsicht_fehler", None):
            sys.exit(f"{name}: die Seite meldete Fehler — das Bild zeigte nicht den dargestellten Zustand:\n  "
                     + "\n  ".join(seite._durchsicht_fehler))
        text = seite.evaluate(MASKE_JS, config.VERSION)
        if config.VERSION in text:
            sys.exit(f"{name}: die Fassung {config.VERSION} steht unmaskiert im Text — jede Fassung änderte sonst alle Bilder")
        png = seite.screenshot(full_page=True)
        pfad = ziel / f"{name}-{thema}-{breite}.png"
        pfad.write_bytes(png)
        pfad.with_suffix(".txt").write_text(text, encoding="utf-8")      # zum Nachsehen, was sich geändert hat
        stufen, hoehe = hilfsseite.evaluate(RASTER_JS, [base64.b64encode(png).decode("ascii"),
                                                         RASTER[0], RASTER[1], STUFEN])
        sums[pfad.stem] = {"H": hoehe, "T": hashlib.sha256(text.encode("utf-8")).hexdigest()[:12],
                           "S": signatur_packen(bytes(stufen))}

    with sync_playwright() as p:
        # Datumsfelder und Zahlen folgen der UMGEBUNG des Browsers, nicht dem Kontext (locale=…) und nicht
        # --lang: ohne diese Variablen zeigt jedes Datumsfeld „mm/dd/yyyy“, eine Ansicht, die kein Kunde sieht.
        b = p.chromium.launch(args=["--lang=de-DE"],
                              env={**os.environ, "LC_ALL": "de_DE.UTF-8", "LANG": "de_DE.UTF-8", "LANGUAGE": "de"})
        hilfsseite = b.new_page()
        hilfsseite.goto("about:blank")
        # Seitenliste aus der Navigation der Startseite, nicht von Hand gepflegt; „Backup“ ist ein Reiter von „Update & Backup“.
        k0 = b.new_context(viewport={"width": 1440, "height": 900})
        s0 = k0.new_page(); s0.route("https://testserver/**", weiter)
        s0.goto("https://testserver/")
        hrefs = s0.eval_on_selector_all("#main-nav a[href^='/']", "e => e.map(a => a.getAttribute('href'))") + ["/backup"]
        k0.close()
        seiten = [("dashboard" if h == "/" else h.strip("/").replace("/", "-"), h) for h in dict.fromkeys(hrefs)
                  if "logout" not in h]
        for thema in ("light", "dark"):
            for breite, (w, h) in BREITEN.items():
                k = b.new_context(viewport={"width": w, "height": h}, color_scheme=thema, reduced_motion="reduce",
                                  locale="de-DE", timezone_id="Europe/Vienna")
                k.add_init_script("window.LOG_TEST = {takt: 3600000};")   # Protokollseite lädt sich sonst selbst neu
                s = k.new_page()
                fehler_sammeln(s)
                s.route("https://testserver/**", weiter)
                for name, pfad in seiten:
                    ZUSTAND.clear()
                    s.goto("https://testserver" + pfad)
                    s.add_style_tag(content=STIL)
                    s.wait_for_timeout(1500)       # Seiten laden ihre Zustände nach (kein networkidle: /log hält eine Verbindung)
                    aufnehmen(s, name, thema, breite)
                # Dashboard mit allen Hinweisen der Empfänger-Bilanz (Zähler > 0): sonst sähe sie nie jemand
                ZUSTAND.clear()
                ZUSTAND["bilanz"] = {**dict.fromkeys(bilanz.NAMEN, 0),
                                     "luecke": 1, "doppelt": 0, "abgewiesen": 3, "ndr": 2, "ndr_unterdrueckt": 1,
                                     "zurueckgehalten": 0, "schleife": 2, "wiederholungen": 1, "proxy_unbekannt": 2,
                                     "von_fremd": 2, "von_unlesbar": 1}
                s.goto("https://testserver/")
                s.add_style_tag(content=STIL)
                s.wait_for_timeout(1500)
                if "Mailschleife" not in s.text_content("#db-warnungen"):
                    sys.exit("dashboard-meldungen: die Hinweise der Empfänger-Bilanz fehlen (Abruf des Dashboards fehlgeschlagen?)")
                aufnehmen(s, "dashboard-meldungen", thema, breite)
                # Laufende Zustände mittendrin
                ZUSTAND.clear()
                ZUSTAND["api"] = _akt(config.VERSION, "laeuft", "Paket wird geprüft", nach="9.9.9-beta")
                s.goto("https://testserver/aktualisierung")
                s.add_style_tag(content=STIL)
                s.wait_for_selector("#akt-lauf-titel[data-zustand=laedt]")
                s.wait_for_timeout(300)
                aufnehmen(s, "aktualisierung-lauf", thema, breite)
                ZUSTAND["seite"] = _akt(config.VERSION, "laeuft", "läuft", nach="9.9.9-beta")      # Seite startet das Verfolgen …
                ZUSTAND["api"] = _akt(config.VERSION, "zurueckgerollt", "neue Fassung kam nicht hoch", nach="9.9.9-beta")  # … Abfrage meldet das Ende
                s.goto("https://testserver/aktualisierung")
                s.add_style_tag(content=STIL)
                s.wait_for_selector("#akt-lauf-titel[data-zustand=fehler]", timeout=15000)
                s.wait_for_timeout(300)
                aufnehmen(s, "aktualisierung-fehler", thema, breite)
                ZUSTAND.clear()
                ZUSTAND["seite"] = _akt(config.VERSION, "ok", "abgeschlossen", nach="9.9.9-beta", compose_hinweis=(
                    "Die docker-compose.yml der neuen Fassung konnte nicht übernommen werden, die Datei im Ordner blieb "
                    "unverändert. Neue Fassungen können Einträge darin voraussetzen (README → Docker)."))
                s.goto("https://testserver/aktualisierung")
                s.add_style_tag(content=STIL)
                s.wait_for_selector("#compose-nicht-uebernommen")
                s.wait_for_timeout(300)
                aufnehmen(s, "aktualisierung-compose-nicht-uebernommen", thema, breite)
                ZUSTAND.clear()
                ZUSTAND["seite"] = _akt(config.VERSION, "ruhe", "", helfer_veraltet=True)
                s.goto("https://testserver/aktualisierung")
                s.add_style_tag(content=STIL)
                s.wait_for_selector("#helfer-veraltet")
                s.wait_for_timeout(300)
                aufnehmen(s, "aktualisierung-helfer-veraltet", thema, breite)
                ZUSTAND.clear()
                ZUSTAND["suche_halten"] = True
                s.goto("https://testserver/log")
                s.add_style_tag(content=STIL)
                s.evaluate("() => { document.getElementById('searchInput').value = 'fehler'; }")   # Feld ist bis zum Fokus schreibgeschützt
                s.evaluate("() => { doSearch(); }")        # ohne Rückgabe: evaluate wartete sonst auf die zurückgehaltene Antwort
                s.wait_for_selector("#searchStats[data-zustand=laedt]")
                s.wait_for_timeout(300)
                aufnehmen(s, "log-suche-laeuft", thema, breite)
                for r in gehalten:
                    try:
                        r.abort()
                    except Exception:                              # noqa: BLE001
                        pass
                gehalten.clear()
                # Protokoll mit festen Beispielzeilen, darunter eine sehr lange: Umbruch und Überlauf werden sichtbar
                ZUSTAND.clear()
                s.goto("https://testserver/log")
                s.add_style_tag(content=STIL)
                s.evaluate("(zeilen) => { zeilen.forEach(z => appendLine(z)); }", LOG_ZEILEN)
                s.wait_for_timeout(300)
                aufnehmen(s, "log-mit-zeilen", thema, breite)
                # Einstellungen: jeder Reiter einzeln (der erste ist die Seite „einstellungen“ selbst)
                for reiter in ("erweitert", "exo"):
                    ZUSTAND.clear()
                    s.goto(f"https://testserver/einstellungen#reiter-{reiter}")
                    s.add_style_tag(content=STIL)
                    # Karten laden ihren Zustand nach: erst aufnehmen, wenn keine mehr „lädt“ (auf einem
                    # langsamen Rechner reichte die feste Wartezeit allein nicht — das Bild wechselte
                    # zwischen zwei Läufen).
                    try:
                        s.wait_for_function("!document.querySelector('[data-zustand=laedt]')", timeout=15000)
                    except Exception:                              # noqa: BLE001
                        pass
                    s.wait_for_timeout(1500)
                    aufnehmen(s, f"einstellungen-{reiter}", thema, breite)
                # Spezialfunktion „Exchange Online als Absender“: aufgeklappt (Zustand wie ab Werk: Mandanten-ID unbekannt),
                # eingeschaltet zugeklappt (Kurzzustand in der Überschrift), eingeschaltet aufgeklappt mit Zählern, und
                # eingeschaltet ohne laufenden Direktversand. Die Szene mit zugeklapptem Bereich ab Werk ist „einstellungen-erweitert“.
                an = {"aktiv": True, "docker": True, "mandant": True, "sperre": "", "direkt_bereit": True, "mta_erreichbar": True,
                      "angenommen": 128, "abgewiesen": 3}
                for szene, zustand, auf, erwartet in (
                        ("einstellungen-spezial-auf", None, True, "Annahme ist aus"),
                        ("einstellungen-spezial-an-zu", an, False, "128 angenommen"),
                        ("einstellungen-spezial-an", an, True, "128 angenommen"),
                        ("einstellungen-spezial-an-ohne-direktversand", {**an, "direkt_bereit": False}, True, "128 angenommen")):
                    ZUSTAND.clear()
                    if zustand:
                        ZUSTAND["exo_annahme"] = zustand
                    # Erst eine leere Seite: ein Sprung nur im Anker (#reiter-exo → #reiter-erweitert) lüde die Seite nicht
                    # neu, die Karten behielten ihren alten Zustand — das Bild zeigte dann nicht die Szene.
                    s.goto("about:blank")
                    s.goto("https://testserver/einstellungen#reiter-erweitert")
                    s.add_style_tag(content=STIL)
                    try:
                        s.wait_for_function("!document.querySelector('[data-zustand=laedt]')", timeout=15000)
                    except Exception:                              # noqa: BLE001
                        pass
                    s.wait_for_timeout(1500)
                    if auf:
                        s.click("#exo-annahme-details > summary")
                        # Der Klick rollt die Seite: nach oben zurück, sonst steht die feste Kopfleiste mitten im Bild.
                        s.evaluate("window.scrollTo(0, 0)")
                        s.wait_for_timeout(300)
                    if erwartet not in s.inner_text("#exo-annahme-status", timeout=5000) if auf else \
                            ("eingeschaltet" not in s.inner_text("#exo-annahme-kurz")):
                        sys.exit(f"{szene}: die Karte zeigt den gesetzten Zustand nicht (Kurzzustand: "
                                 f"{s.inner_text('#exo-annahme-kurz')!r})")
                    aufnehmen(s, szene, thema, breite)
                # Vorgeschaltete Firewall (PROXY-Protokoll): eingeschaltet und aufgeklappt — Kurzzustand und Feld zeigen den Wert
                import settings_store as _ss
                ZUSTAND.clear()
                _ss.update({"SMTP_PROXY_QUELLEN": ["192.0.2.1"]})
                try:
                    s.goto("about:blank")
                    s.goto("https://testserver/einstellungen#reiter-erweitert")
                    s.add_style_tag(content=STIL)
                    try:
                        s.wait_for_function("!document.querySelector('[data-zustand=laedt]')", timeout=15000)
                    except Exception:                              # noqa: BLE001
                        pass
                    s.wait_for_timeout(1500)
                    s.click("#proxy-details > summary")
                    s.evaluate("window.scrollTo(0, 0)")
                    s.wait_for_timeout(300)
                    if "eingeschaltet" not in s.inner_text("#proxy-kurz") or s.input_value("#proxy-quellen") != "192.0.2.1":
                        sys.exit("einstellungen-erweitert-proxy-an: die Karte zeigt den gesetzten Zustand nicht")
                    aufnehmen(s, "einstellungen-erweitert-proxy-an", thema, breite)
                finally:
                    _ss.update({"SMTP_PROXY_QUELLEN": []})
                # Rückweg, der noch auf „Port 587 mit Basic Authentication“ steht: Hinweis in der Karte (Umstellung nötig)
                # und im Dashboard (Fehlerband)
                for szene, ziel_seite in (("einstellungen-rueckweg-umstellung", "einstellungen#rueckweg"),
                                          ("dashboard-rueckweg-umstellung", "")):
                    ZUSTAND.clear()
                    _ss.update({"EXO_SUBMIT_MODE": "submit"})
                    try:
                        s.goto("about:blank")
                        s.goto("https://testserver/" + ziel_seite)
                        s.add_style_tag(content=STIL)
                        s.wait_for_timeout(1500)
                        if ziel_seite:
                            s.evaluate("window.scrollTo(0, 0)")
                            if s.locator("#umstellung-hinweis").count() != 1:
                                sys.exit(f"{szene}: der Hinweis auf die fällige Umstellung des Rückwegs fehlt")
                            # Der Kasten zeigt seinen ganzen Text: nichts abgeschnitten, nichts über den Rand
                            if not s.evaluate("e => e.scrollHeight <= e.clientHeight + 1 && !e.dataset.clamp", s.query_selector("#umstellung-hinweis")):
                                sys.exit(f"{szene}: der Hinweis ist gekürzt oder läuft über")
                        elif "gibt es nicht mehr" not in s.text_content("#db-warnungen"):
                            sys.exit(f"{szene}: das Fehlerband nennt die fällige Umstellung des Rückwegs nicht")
                        aufnehmen(s, szene, thema, breite)
                    finally:
                        _ss.update({"EXO_SUBMIT_MODE": "smarthost"})
                # Karte „Sende-Identitäten“: mit Haken „TLS erforderlich“ (eine Identität ohne TLS) und, ohne Zertifikat und mit
                # herabgestuften Rechten, mit den beiden Hinweisen; dazu das Dashboard ohne Zertifikat.
                import sende_identitaeten as _si
                _pfad_alt, _cache_alt = _si.PFAD, _si._cache
                _si.PFAD = ziel / "_si.json"
                _si.PFAD.unlink(missing_ok=True)                  # jeder Durchlauf (Thema, Breite) beginnt leer
                _si._cache = None
                try:
                    _eg = _si.anlegen("Drucker EG", "drucker.eg", "geheim-1234", domaene="firma.at")
                    _alt = _si.anlegen("Kopierer alt", "kopierer.alt", "geheim-1234", domaene="firma.at")
                    _si.aktualisieren(_alt["id"], tls_erforderlich=False)
                    _ss.update({"SUBMISSION_ENABLED": True})
                    for szene, fehlt, herab, erwartet in (
                            ("relay-identitaeten-tls", False, False, ("ohne TLS", None)),
                            ("relay-identitaeten-ohne-zertifikat-herabgestuft", True, True,
                             ("bleibt zu, solange kein TLS-Zertifikat", "auf Lesen zurückgesetzt"))):
                        ZUSTAND.clear()
                        if fehlt:
                            ZUSTAND["tls_fehlt"] = True
                        _ss.update({"RECHTE_HERABGESTUFT": "2026-12-19" if herab else ""})
                        s.goto("about:blank")
                        s.goto("https://testserver/relay")
                        s.add_style_tag(content=STIL)
                        try:
                            s.wait_for_function("document.querySelectorAll('#identitaeten-body tr').length > 1", timeout=15000)
                        except Exception:                          # noqa: BLE001
                            sys.exit(f"{szene}: die Identitäten erscheinen nicht in der Karte")
                        s.wait_for_timeout(800)
                        karte = s.inner_text("#identitaeten-body") + s.inner_text("#identitaeten-tls-hinweis") \
                            + s.inner_text("#identitaeten-rechte-hinweis")
                        if erwartet[0] not in karte or (erwartet[1] and erwartet[1] not in karte):
                            sys.exit(f"{szene}: die Karte zeigt den gesetzten Zustand nicht: {karte!r}")
                        if not fehlt and (s.is_visible("#identitaeten-tls-hinweis") or s.is_visible("#identitaeten-rechte-hinweis")):
                            sys.exit(f"{szene}: ein Hinweis steht da, obwohl Zertifikat und Rechte in Ordnung sind")
                        aufnehmen(s, szene, thema, breite)
                        if szene == "relay-identitaeten-tls":
                            # Abwählen von „TLS erforderlich“: Rückfrage (hier bestätigt), danach Meldung am Ort und Vermerk in der Zeile
                            s.once("dialog", lambda d: d.accept())
                            s.locator("#identitaeten-body tr", has_text="Drucker EG").locator("td:nth-child(7) input").click()
                            try:
                                s.wait_for_function("document.getElementById('identitaeten-meldung').textContent.includes('unverschlüsselt')",
                                                    timeout=10000)
                            except Exception:                      # noqa: BLE001
                                sys.exit("relay-identitaeten-tls-abgewaehlt: nach dem Abwählen steht keine Warnung da")
                            # Der Klick hat Seite und Tabelle verschoben: zurück an den Anfang, sonst steht die Kopfleiste mitten im Bild
                            s.evaluate("window.scrollTo(0, 0); document.querySelectorAll('*').forEach(e => { if (e.scrollLeft) e.scrollLeft = 0; })")
                            s.wait_for_timeout(500)
                            aufnehmen(s, "relay-identitaeten-tls-abgewaehlt", thema, breite)
                            _si.aktualisieren(_eg["id"], tls_erforderlich=True)      # Zustand für die nächste Szene zurück
                    # Dashboard ohne Zertifikat
                    ZUSTAND.clear()
                    ZUSTAND["tls_fehlt"] = True
                    _ss.update({"RECHTE_HERABGESTUFT": ""})
                    s.goto("about:blank")
                    s.goto("https://testserver/")
                    s.add_style_tag(content=STIL)
                    s.wait_for_timeout(1500)
                    if "Port 587" not in s.text_content("#db-warnungen"):
                        sys.exit("dashboard-ohne-zertifikat: der Hinweis auf das fehlende Zertifikat fehlt")
                    aufnehmen(s, "dashboard-ohne-zertifikat", thema, breite)
                finally:
                    _si.PFAD.unlink(missing_ok=True)
                    _si.PFAD, _si._cache = _pfad_alt, _cache_alt
                    _ss.update({"SUBMISSION_ENABLED": False, "RECHTE_HERABGESTUFT": ""})
                    ZUSTAND.clear()
                # Dashboard mit dem Hinweis auf den Sonderbetrieb
                ZUSTAND.clear()
                ZUSTAND["exo_annahme"] = an
                s.goto("about:blank")
                s.goto("https://testserver/")
                s.add_style_tag(content=STIL)
                s.wait_for_timeout(1500)
                if "Sonderbetrieb" not in s.text_content("#db-warnungen"):
                    sys.exit("dashboard-sonderbetrieb: der Hinweis auf den Sonderbetrieb fehlt")
                aufnehmen(s, "dashboard-sonderbetrieb", thema, breite)
                # Geräteseite mit Listen je Gerät (aufgeklappt), Schalter „Von ablehnen“ an und einer Ablehnung durch die Liste
                import geraete_regeln as _gr
                import relay_hosts
                ZUSTAND.clear()
                _gr.speichern("192.168.1.50", absender="scanner@firma.at, @firma.at", empfaenger="", extern=True)
                relay_hosts.merke_abweisung("192.168.1.50", "scanner@firma.at", ["chefin@firma.at"],
                                            "Relay von 192.168.1.50 abgelehnt — chef@firma.at nicht freigegeben (Feld „Nur diese Absender“)")
                _ss.update({_gr.SCHALTER: True})
                try:
                    s.goto("about:blank")
                    s.goto("https://testserver/relay")
                    s.add_style_tag(content=STIL)
                    try:
                        s.wait_for_function("document.querySelectorAll('#geraete-body details[data-regeln]').length > 0", timeout=15000)
                    except Exception:                              # noqa: BLE001
                        sys.exit("relay-geraete-regeln: die Listen je Gerät erscheinen nicht")
                    s.evaluate("document.querySelectorAll('#geraete-body details[data-regeln]').forEach(d => d.open = true)")
                    s.wait_for_timeout(500)
                    if not s.is_checked("#von-ablehnen") or "Zum Feld" not in s.inner_text("#abgewiesen-body"):
                        sys.exit("relay-geraete-regeln: Schalter oder Sprung zum Feld fehlt")
                    aufnehmen(s, "relay-geraete-regeln", thema, breite)
                finally:
                    _gr.entfernen("192.168.1.50")
                    relay_hosts.vergiss_abweisung("192.168.1.50")
                    _ss.update({_gr.SCHALTER: False})
                    ZUSTAND.clear()
                # Postfix-Protokoll mit festen Zeilen
                ZUSTAND.clear()
                s.goto("https://testserver/log/postfix")
                s.add_style_tag(content=STIL)
                try:
                    s.wait_for_function("!document.querySelector('[data-zustand=laedt]')", timeout=15000)
                except Exception:                                  # noqa: BLE001
                    pass
                s.wait_for_timeout(500)
                aufnehmen(s, "postfix-protokoll", thema, breite)
                # Anmeldeseite (ohne Anmeldung)
                ZUSTAND.clear()
                angemeldet["ja"] = False
                s.goto("https://testserver/auth/login")
                s.add_style_tag(content=STIL)
                s.wait_for_timeout(300)
                aufnehmen(s, "login", thema, breite)
                angemeldet["ja"] = True
                k.close()
        b.close()
    (ziel / "summen.txt").write_text(
        "".join(zeile(n, v["H"], v["T"], v["S"]) + "\n" for n, v in sorted(sums.items())), encoding="utf-8")
    return sums


# ───────────────────────────── Aufruf ─────────────────────────────

def _lesen(ordner: Path) -> dict[str, dict]:
    return zeilen_lesen((ordner / "summen.txt").read_text(encoding="utf-8"))


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    befehl = argv[1]
    if befehl == "rendern" and len(argv) == 3:
        n = rendern(Path(argv[2]))
        print(f"{len(n)} Bilder in {argv[2]}")
        return 0
    if befehl == "abnahme" and len(argv) >= 4:
        ordner, version = Path(argv[2]), argv[3]
        rest, muster = [], []
        args = iter(argv[4:])
        for a in args:
            if a == "--wer":
                print("ABGELEHNT: --wer entfällt — der Eintrag trägt nur die Bildsumme")
                return 2
            elif a == "--angesehen":
                muster = [m for m in next(args, "").split(",") if m]
            else:
                rest.append(a)
        bekannt = rest
        neu = _lesen(ordner)
        treffer = [n for n in sorted(neu) if any(fnmatch.fnmatch(n, m) for m in muster)]
        if muster and not treffer:
            print(f"ABGELEHNT: {','.join(muster)} trifft keine Szene")
            return 2
        if len(treffer) > MAX_ANGESEHEN_JE_AUFRUF:
            print(f"ABGELEHNT: {','.join(muster)} trifft {len(treffer)} Szenen, erlaubt sind höchstens "
                  f"{MAX_ANGESEHEN_JE_AUFRUF} je Aufruf — Bilder ansehen und den Befehl mehrfach aufrufen")
            return 2
        bildsummen = {}
        for n in neu:
            png = ordner / f"{n}.png"
            if png.is_file():
                roh = png.read_bytes()
                if roh.startswith(b"\x89PNG\r\n\x1a\n") and len(roh) > 100:
                    bildsummen[n] = hashlib.sha256(roh).hexdigest()[:12]
        fehlen = [n for n in treffer if n not in bildsummen]
        if fehlen:
            print(f"ABGELEHNT: kein lesbares Bild im Ordner {ordner} für: {', '.join(fehlen)}")
            return 2
        if treffer and not vermerke_vorhanden():
            print(f"ABGELEHNT: der Ordner der Vermerke ist nicht erreichbar ({VERMERKE}); "
                  "Umgebungsvariable DURCHSICHT_VERMERKE setzen")
            return 2
        ABNAHME.mkdir(parents=True, exist_ok=True)
        # Frühere Aufrufe für diese Fassung bleiben erhalten, solange das Bild dasselbe ist (gleiche Bildsumme)
        bisher = zeilen_lesen(abnahme_pfad(version).read_text(encoding="utf-8")) if abnahme_pfad(version).exists() else {}
        alte_vermerke = vermerke_lesen(version)
        vermerke = {n: w for n, w in alte_vermerke.items() if bisher.get(n, {}).get("P") == w and bildsummen.get(n) == w}
        vermerke.update({n: bildsummen[n] for n in treffer})
        abnahme_pfad(version).write_text(
            KOPF + "".join(f"# bekannt: {hinweis}\n" for hinweis in bekannt)
            + "".join(zeile(n, v["H"], v["T"], v["S"]) + (f"\tP={bildsummen[n]}" if n in bildsummen else "") + "\tok\n"
                      for n, v in sorted(neu.items())),
            encoding="utf-8")
        if vermerke_vorhanden() and (vermerke or alte_vermerke):
            VERMERKE.mkdir(parents=True, exist_ok=True)
            vermerke_pfad(version).write_text(
                f"# Durchsicht {version}: Szenen, deren Bild angesehen wurde (Summe des PNG).\n"
                + "".join(f"{n}\tangesehen={w}\n" for n, w in sorted(vermerke.items())), encoding="utf-8")
        vor = vorreferenz(version)
        if vor and fassung(version) >= ANGESEHEN_AB:
            offen = geaendert_ohne_ansicht(zeilen_lesen(abnahme_pfad(version).read_text(encoding="utf-8")),
                                           zeilen_lesen(vor.read_text(encoding="utf-8")), vermerke_lesen(version))
            if offen:
                print(f"NOCH ANZUSEHEN ({len(offen)}, Summe gegenüber {vor.name} geändert oder neu): " + ", ".join(offen))
        print(f"{len(neu)} Bilder festgehalten in {_kurz(abnahme_pfad(version))}")
        return 0
    if befehl == "offen" and len(argv) == 4:
        vor = vorreferenz(argv[3])
        if not vor:
            print("keine Vorreferenz")
            return 0
        offen = geaendert_ohne_ansicht(_lesen(Path(argv[2])), zeilen_lesen(vor.read_text(encoding="utf-8")),
                                       vermerke_lesen(argv[3]))
        print("\n".join(offen))
        print(f"{len(offen)} Szene(n) gegenüber {vor.name} geändert oder neu")
        return 0
    if befehl == "vermerke" and len(argv) == 3:
        return vermerke_sperre(argv[2])
    if befehl == "pruefen" and len(argv) in (3, 4):
        version = argv[2]
        ordner = Path(argv[3]) if len(argv) == 4 else Path(tempfile.mkdtemp(prefix="durchsicht-bilder-"))
        neu = rendern(ordner)
        abw = pruefen_gegen(version, neu)
        for a in abw:
            print("ABWEICHUNG", a)
        print("Durchsicht:", "bestanden" if not abw else f"{len(abw)} Abweichung(en)")
        return 1 if abw else 0
    if befehl == "vergleichen" and len(argv) == 4:
        abw = vergleichen(_lesen(Path(argv[2])), zeilen_lesen(Path(argv[3]).read_text(encoding="utf-8")),
                          ok_pflicht="summen.txt" not in argv[3])
        for a in abw:
            print("ABWEICHUNG", a)
        print(f"{len(abw)} Abweichung(en)")
        return 1 if abw else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
