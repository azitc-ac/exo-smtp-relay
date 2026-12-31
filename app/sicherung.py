"""Automatische Sicherung: Zeitplan, Verschlüsselung, Aufräumen, Zustand.

Was gesichert wird und wo die Einstellungen liegen, sagt die Anwendung (`Anwendung`). Die Ziele stehen in sicherung_ziele.py.

REGELN
* Ohne Kennwort und ohne gelungene Probesicherung läuft nichts von selbst (`einschalten`). Hinaus geht nur Verschlüsseltes.
* Ein Lauf gilt erst, wenn die Datei am Ziel geprüft ist. Erst danach wird aufgeräumt.
* Aufgeräumt wird nur, was dem eigenen Namensmuster folgt: die neueste je Tag für `TAGE` Tage, dazu die neueste je Monat für `MONATE`
  Monate. Die neueste Sicherung bleibt immer.
* Fehlt am Ziel eine Sicherung, die nicht hier aufgeräumt wurde, steht das im Zustand (`verschwunden`).
* Ein Ziel ohne Auflisten (Azure, `auflistbar = False`) räumt selbst auf (Löschregel); dort entfallen Aufräumen, der Abgleich
  fehlender Sicherungen und die Probe-Rücksicherung vom Ziel.
* Fällig ist ein Lauf einmal am Tag ab der eingestellten Uhrzeit, auch verspätet. Nach einem Fehler folgt der nächste Versuch nach
  einer Stunde, höchstens `VERSUCHE_JE_TAG` mal.
"""
from __future__ import annotations

import hashlib
import logging
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import sicherung_ziele as ziele

log = logging.getLogger("sicherung")

TAGE, MONATE = 30, 12
VERSUCHE_JE_TAG = 6
UEBERFAELLIG = timedelta(hours=49)
MIN_KENNWORT = 12
_NAME = re.compile(r"^sicherung-([a-z0-9-]{1,40})-(\d{8})-(\d{6})\.sicherung$")
_SALZ, _NONCE, _MARKE = 16, 12, 16
MAGIE = b"EXO-SICHERUNG-1\n"
_SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}
_laeuft = threading.Lock()


class SicherungFehler(RuntimeError):
    """Mit einem Satz für den Administrator."""


@dataclass(frozen=True)
class Anwendung:
    name: str                                       # Anzeigename des Produkts
    daten: Path
    arbeit: Path                                    # eigener Ordner für Zwischendateien (700), in keinem Backup enthalten
    erstellen: Callable[[], Path]                   # schreibt die unverschlüsselte Sicherung nach `arbeit` und nennt sie
    laden: Callable[[], dict]                       # gespeicherter Zustand samt Zugang und Kennwort
    speichern: Callable[[dict], None]               # ganzer Zustand; verschlüsselt oder mit 600, das weiß die Anwendung
    zeitzone: Callable[[], str] = lambda: "Europe/Berlin"


# ── Verschlüsselung: gestreamt, AES-256-GCM, Schlüssel aus dem Kennwort ─────────────────────────────

def _schluessel(kennwort: str, salz: bytes) -> bytes:
    return hashlib.scrypt(kennwort.encode("utf-8"), salt=salz, dklen=32, maxmem=128 * 1024 * 1024, **_SCRYPT)


def verschluesseln(quelle: Path, ziel: Path, kennwort: str) -> None:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    if len(kennwort or "") < MIN_KENNWORT:
        raise SicherungFehler(f"Das Kennwort braucht mindestens {MIN_KENNWORT} Zeichen.")
    salz, nonce = secrets.token_bytes(_SALZ), secrets.token_bytes(_NONCE)
    kopf = MAGIE + salz + nonce
    enc = Cipher(algorithms.AES(_schluessel(kennwort, salz)), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(kopf)
    with open(quelle, "rb") as ein, open(ziel, "wb") as aus:
        aus.write(kopf)
        while block := ein.read(1 << 20):
            aus.write(enc.update(block))
        aus.write(enc.finalize() + enc.tag)
    ziel.chmod(0o600)


def ist_sicherung(datei: Path) -> bool:
    with open(datei, "rb") as f:
        return f.read(len(MAGIE)) == MAGIE


def entschluesseln(quelle: Path, ziel: Path, kennwort: str) -> None:
    """Schreibt `ziel` nur, wenn Kennwort und Inhalt stimmen; vorher entsteht nichts Lesbares unter diesem Namen."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    kopf_laenge = len(MAGIE) + _SALZ + _NONCE
    groesse = quelle.stat().st_size
    if groesse < kopf_laenge + _MARKE or not ist_sicherung(quelle):
        raise SicherungFehler("Das ist keine Sicherung dieses Programms.")
    tmp = ziel.with_name(ziel.name + ".teil")
    try:
        with open(quelle, "rb") as ein, open(tmp, "wb") as aus:
            tmp.chmod(0o600)
            kopf = ein.read(kopf_laenge)
            salz, nonce = kopf[len(MAGIE):len(MAGIE) + _SALZ], kopf[-_NONCE:]
            ein.seek(groesse - _MARKE)
            marke = ein.read(_MARKE)
            ein.seek(kopf_laenge)
            dec = Cipher(algorithms.AES(_schluessel(kennwort or "", salz)), modes.GCM(nonce, marke)).decryptor()
            dec.authenticate_additional_data(kopf)
            rest = groesse - kopf_laenge - _MARKE
            while rest:
                block = ein.read(min(1 << 20, rest))
                if not block:
                    raise SicherungFehler("Die Sicherung ist unvollständig.")
                rest -= len(block)
                aus.write(dec.update(block))
            aus.write(dec.finalize())
        tmp.replace(ziel)
    except InvalidTag as exc:
        raise SicherungFehler("Das Kennwort stimmt nicht, oder die Sicherung ist beschädigt.") from exc
    finally:
        tmp.unlink(missing_ok=True)


# ── Welche Sicherungen gehen dürfen ─────────────────────────────────────────────────────────────────

def _zeit_aus(name: str, geraet: str) -> datetime | None:
    m = _NAME.match(name)
    if not m or m[1] != geraet:
        return None
    try:
        return datetime.strptime(m[2] + m[3], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def zu_loeschen(namen, geraet: str, jetzt: datetime) -> list[str]:
    eigene = sorted(((z, n) for n in namen if (z := _zeit_aus(n, geraet))), reverse=True)
    bleibt, tage, monate = set(), set(), set()
    erster_monat = jetzt.year * 12 + jetzt.month - MONATE + 1
    for z, n in eigene:                                                # neueste zuerst: Je Tag und Monat gewinnt die neueste
        if z.date() not in tage and jetzt - z < timedelta(days=TAGE):
            tage.add(z.date()); bleibt.add(n)
        m = z.year * 12 + z.month
        if m not in monate and m >= erster_monat:
            monate.add(m); bleibt.add(n)
    if eigene:
        bleibt.add(eigene[0][1])
    return [n for _, n in eigene if n not in bleibt]


# ── Einrichten ──────────────────────────────────────────────────────────────────────────────────────

def ziel_von(app: Anwendung, d: dict):
    art, geraet = d.get("ziel") or "", d.get("geraet") or ""
    if not re.fullmatch(r"[a-z0-9-]{1,40}", geraet):
        raise SicherungFehler("Der Name dieses Geräts darf nur Kleinbuchstaben, Ziffern und Bindestriche enthalten.")
    if art == "ordner":
        return ziele.Ordner(d.get("ordner") or "", geraet, app.daten)

    def merken(neu: str) -> None:
        d["zugang"] = neu
        app.speichern({**app.laden(), "zugang": neu})
    if art in ziele.ANBIETER:
        return {"onedrive": ziele.OneDrive, "dropbox": ziele.Dropbox}[art](d.get("zugang") or "", geraet, merken)
    if art == "azure":
        if not ziele.AZURE_FREI:
            raise SicherungFehler("Azure steht als Ziel in dieser Fassung nicht zur Verfügung. Wähle unter Automatische "
                                  "Sicherung → Ändern ein anderes Ziel. Was schon in Azure liegt, bleibt dort.")
        return ziele.Azure(d.get("azure") or {}, geraet)
    raise SicherungFehler("Es ist noch kein Ziel gewählt.")


def einschalten(app: Anwendung, neu: dict) -> dict:
    """Prüft die Angaben mit einer echten Sicherung und schaltet erst danach ein. `neu` ergänzt den gespeicherten Zustand.

    Scheitert das, gilt der bisherige Stand weiter: Eine laufende Sicherung darf durch einen Tippfehler nicht still ausgehen."""
    alt = app.laden()
    d = {**alt, **neu}
    if any(d.get(k) != alt.get(k) for k in ("ziel", "ordner", "geraet", "azure")):
        d["bekannt"] = []                                              # am neuen Ziel fehlt nichts, dort war noch nichts
    if len(d.get("kennwort") or "") < MIN_KENNWORT:
        raise SicherungFehler(f"Das Kennwort braucht mindestens {MIN_KENNWORT} Zeichen.")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", d.get("uhrzeit") or ""):
        raise SicherungFehler("Die Uhrzeit fehlt oder ist ungültig.")
    ziel_von(app, d).pruefen()
    app.speichern({**d, "ein": False})
    try:
        sichern(app)
    except (SicherungFehler, ziele.Zielfehler):
        app.speichern({**alt, "zugang": app.laden().get("zugang")})    # den Zugang kann der Anbieter inzwischen erneuert haben
        raise
    app.speichern({**app.laden(), "ein": True})
    return app.laden()


def ausschalten(app: Anwendung) -> None:
    app.speichern({**app.laden(), "ein": False})


# ── Ein Lauf ────────────────────────────────────────────────────────────────────────────────────────

def sichern(app: Anwendung, jetzt: datetime | None = None) -> dict:
    """Erstellen, verschlüsseln, hochladen, prüfen, aufräumen. Hält jeden Ausgang im Zustand fest."""
    if not _laeuft.acquire(blocking=False):
        raise SicherungFehler("Es läuft schon eine Sicherung.")
    klar = geheim = None
    try:
        jetzt = jetzt or datetime.now(timezone.utc)
        d = app.laden()
        try:
            ziel = ziel_von(app, d)
            name = f"sicherung-{d['geraet']}-{jetzt:%Y%m%d-%H%M%S}.sicherung"
            auflistbar = getattr(ziel, "auflistbar", True)
            vorhanden = ziel.liste() if auflistbar else {}
            verschwunden = sorted(set(d.get("bekannt") or []) - set(vorhanden)) if auflistbar else []
            klar = app.erstellen()
            geheim = klar.with_name(name)
            verschluesseln(klar, geheim, d.get("kennwort") or "")
            klar.unlink()
            groesse = geheim.stat().st_size
            ziel.hochladen(geheim, name)
            weg = zu_loeschen([*vorhanden, name], d["geraet"], jetzt) if auflistbar else []
            for n in weg:
                ziel.loeschen(n)
        except Exception as exc:                                      # noqa: BLE001
            bekannt = isinstance(exc, (SicherungFehler, ziele.Zielfehler))
            text = str(exc) if bekannt else f"Unerwarteter Fehler: {type(exc).__name__}: {exc}"
            log.error("Sicherung gescheitert: %s", text, exc_info=not bekannt)
            alt = app.laden()
            app.speichern({**alt, "fehler": {"zeit": jetzt.isoformat(), "text": text[:300], "neu_verbinden": bool(getattr(exc, "neu_verbinden", False)),
                                             "anzahl": int((alt.get("fehler") or {}).get("anzahl") or 0) + 1}})
            if bekannt:
                raise
            raise SicherungFehler(text) from exc
        eigene = [n for n in (*vorhanden, name) if n not in weg and _zeit_aus(n, d["geraet"])] if auflistbar else []
        letzte = {"zeit": jetzt.isoformat(), "name": name, "groesse": groesse, "anzahl": len(eigene) if auflistbar else None}
        app.speichern({**app.laden(), "letzte": letzte, "fehler": None, "bekannt": sorted(eigene),
                       "verschwunden": {"zeit": jetzt.isoformat(), "namen": verschwunden[:20]} if verschwunden else app.laden().get("verschwunden")})
        log.info("Sicherung %s fertig: %d KB, %s", name, groesse // 1024,
                 f"{len(eigene)} am Ziel, {len(weg)} aufgeräumt" if auflistbar else "aufgeräumt wird am Ziel")
        return letzte
    finally:
        for p in (klar, geheim):
            if p is not None:
                p.unlink(missing_ok=True)
        _laeuft.release()


def _faellig_ab(d: dict, jetzt: datetime, zone: str) -> datetime:
    """Wann der jüngste Lauf hätte beginnen sollen."""
    ort = jetzt.astimezone(ZoneInfo(zone))
    stunde, minute = (int(t) for t in d["uhrzeit"].split(":"))
    ab = ort.replace(hour=stunde, minute=minute, second=0, microsecond=0)
    if ort < ab:
        ab -= timedelta(days=1)                                       # gestern ausgefallen: jetzt nachholen
    return ab


def faellig(d: dict, jetzt: datetime, zone: str) -> bool:
    if not d.get("ein"):
        return False
    ab = _faellig_ab(d, jetzt, zone)
    letzte, fehler = d.get("letzte") or {}, d.get("fehler") or {}
    if letzte.get("zeit") and datetime.fromisoformat(letzte["zeit"]) >= ab:
        return False
    if fehler.get("zeit") and (f := datetime.fromisoformat(fehler["zeit"])) >= ab:
        return jetzt - f >= timedelta(hours=1) and int(fehler.get("anzahl") or 0) < VERSUCHE_JE_TAG
    return True


def lauf(app: Anwendung, jetzt: datetime | None = None) -> str:
    """Takt des Planers: „nicht fällig“, „fertig“ oder „gescheitert“."""
    jetzt = jetzt or datetime.now(timezone.utc)
    d = app.laden()
    if not faellig(d, jetzt, app.zeitzone()):
        return "nicht fällig"
    if d.get("fehler") and datetime.fromisoformat(d["fehler"]["zeit"]) < _faellig_ab(d, jetzt, app.zeitzone()):
        app.speichern({**d, "fehler": {**d["fehler"], "anzahl": 0}})  # neuer Tag, neue Versuche
    try:
        sichern(app, jetzt)
        return "fertig"
    except (SicherungFehler, ziele.Zielfehler):
        return "gescheitert"


# ── Anzeige und Störung ─────────────────────────────────────────────────────────────────────────────

def stand(app: Anwendung, jetzt: datetime | None = None) -> dict:
    """Für die Oberfläche: nie Kennwort oder Zugang. `lage`: aus, ok, gescheitert, ueberfaellig."""
    jetzt, d = jetzt or datetime.now(timezone.utc), app.laden()
    letzte, fehler = d.get("letzte") or {}, d.get("fehler") or {}
    alt = not letzte.get("zeit") or jetzt - datetime.fromisoformat(letzte["zeit"]) > UEBERFAELLIG
    lage = "aus" if not d.get("ein") else "ueberfaellig" if alt else "gescheitert" if fehler else "ok"
    return {"lage": lage, "ein": bool(d.get("ein")), "ziel": d.get("ziel") or "", "ordner": d.get("ordner") or "", "geraet": d.get("geraet") or "",
            "uhrzeit": d.get("uhrzeit") or "02:30", "kennwort_da": bool(d.get("kennwort")), "verbunden": bool(d.get("zugang") or d.get("azure")),
            "letzte": letzte, "fehler": fehler, "verschwunden": d.get("verschwunden") or {}, "tage": TAGE, "monate": MONATE,
            "azure": {k: (d.get("azure") or {}).get(k) for k in ("konto", "container", "tage", "bis")} if d.get("azure") else {}}


def probe(app: Anwendung, kennwort: str, pruefen: Callable[[Path], list[str]]) -> dict:
    """Neueste Sicherung vom Ziel holen, mit dem EINGETIPPTEN Kennwort öffnen und prüfen. Am laufenden Stand ändert sich nichts."""
    d = app.laden()
    ziel = ziel_von(app, d)
    if not getattr(ziel, "auflistbar", True):
        raise SicherungFehler("Vom Ziel Azure lässt sich absichtlich nichts lesen. Lade die neueste Sicherung im Azure-Portal "
                              "herunter und prüfe sie unter „Backup wiederherstellen“.")
    namen = sorted(n for n in ziel.liste() if _zeit_aus(n, d["geraet"]))
    if not namen:
        raise SicherungFehler("Am Ziel liegt noch keine Sicherung.")
    geheim, klar = app.arbeit / f"probe-{secrets.token_hex(4)}.geheim", app.arbeit / f"probe-{secrets.token_hex(4)}.zip"
    try:
        ziel.holen(namen[-1], geheim)
        entschluesseln(geheim, klar, kennwort)
        if maengel := pruefen(klar):
            raise SicherungFehler("Die Sicherung ließ sich öffnen, ist aber nicht brauchbar: " + " ".join(maengel))
    finally:
        geheim.unlink(missing_ok=True)
        klar.unlink(missing_ok=True)
    ergebnis = {"zeit": datetime.now(timezone.utc).isoformat(), "name": namen[-1]}
    app.speichern({**app.laden(), "probe": ergebnis})
    return ergebnis
