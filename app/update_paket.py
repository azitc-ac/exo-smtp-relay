"""Release-Pakete des Relays — Inhalt, Namen, Prüfsummen, Signatur, Entpacken.

EINE Quelle für alle drei Seiten, die mit einem Release zu tun haben:

  * `tools/release.py` baut daraus in der CI die Pakete und SHA256SUMS,
  * `aktualisierung.py` (Weboberfläche) prüft die heruntergeladenen Dateien,
    bevor es den Tausch anfordert,
  * `update_tausch.py` (läuft als root bzw. SYSTEM) prüft sie ein ZWEITES Mal,
    bevor es etwas austauscht — es vertraut dem Webprozess nicht, denn der
    schreibt in ein Verzeichnis, in das auch ein übernommener Dienst schreiben
    könnte.

Nur Standardbibliothek und `cryptography` (steht ohnehin in der Lock-Datei).
Kein Import aus der übrigen Anwendung: `update_tausch.py` lädt diese Datei aus
einer Arbeitskopie, während `app/` gerade ausgetauscht wird.

ZWEI WEGE DER ABSICHERUNG
-------------------------
1. SHA256SUMS nennt die SHA-256 jedes Pakets.
2. SHA256SUMS.sig ist eine Ed25519-Signatur über genau diese Datei (Base64,
   eine Zeile). Geprüft wird gegen die öffentlichen Schlüssel unten, die fest
   im Relay stehen. Wer Release-Assets auf GitHub austauscht, kann die
   Prüfsummen anpassen, aber nicht die Signatur.

Ohne eingebauten Schlüssel gilt JEDE Signatur als ungültig — dann wird nichts
eingespielt. Der private Schlüssel liegt nur bei der Release-CI (GitHub-Secret
RELEASE_SIGNING_KEY); wie er entsteht, steht in docs/entwicklung.md unter „Releases“.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import subprocess
import time
import zipfile
from pathlib import Path, PurePosixPath

# ── Öffentliche Prüfschlüssel (Ed25519, 32 Byte roh, Base64) ─────────────────
# Verwaltung: docs/entwicklung.md → Releases. Mehrere
# Einträge erlauben einen Schlüsselwechsel: neuen dazunehmen, ein Release mit
# beiden ausliefern, dann den alten streichen.
RELEASE_SCHLUESSEL: tuple[str, ...] = (
    "BW4h8umUvD5H4PZ6k5E3qIITyEUhoP3gQQUaLYLZD84=",  # Hauptschlüssel (GitHub-Secret RELEASE_SIGNING_KEY)
    "AvB4kdUIcqtnvJLftPOGpRcsLjnJffrCGiJVIdkDEvk=",  # Reserve, offline verwahrt – für den Fall, dass der Hauptschlüssel verloren geht
)

NAME = "exo-smtp-relay"

# Was ein Paket enthält und was der Tausch ersetzt. `data/` und `venv/` stehen
# NIE darin: Daten bleiben unberührt, die venv wird nur über pip angepasst.
# LICENSE.md und NOTICE sind Pflicht (Apache-2.0, Abschnitt 4).
PAKET_INHALT: tuple[str, ...] = (
    "app", "windows", "linux",
    "VERSION", "CHANGELOG.md", "LICENSE.md", "NOTICE", "README.md",
    "offline",
)
# Offline-Paket (Windows x64): offline/inhalt.json, offline/wheels/ (alle Wheels für
# win_amd64, Python 3.11–3.13), offline/python/ (festgelegter Python-Installer),
# offline/module/ (ExchangeOnlineManagement-nupkg). Der Updater braucht davon nur
# inhalt.json und wheels/ — Installer und Modul installiert nur install.ps1, deshalb
# entpackt `entpacken` sie gar nicht erst (spart Platz; nichts davon wird ausgeführt).
OFFLINE = "offline"
OFFLINE_NUR_INSTALLER: tuple[str, ...] = ("offline/python", "offline/module")
PFLICHT = ("app/main.py", "app/requirements.lock", "VERSION", "LICENSE.md", "NOTICE")

SUMMEN = "SHA256SUMS"
SIGNATUR = "SHA256SUMS.sig"
ART_ENDUNG = {"windows": "windows.zip", "windows-offline": "windows-offline.zip"}

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-beta(?:\.(\d+))?)?$")
_PAKET_RE = re.compile(r"^exo-smtp-relay-(\d+\.\d+\.\d+(?:-beta(?:\.\d+)?)?)-(windows\.zip|windows-offline\.zip)$")
# Obergrenze für ein entpacktes Paket — schützt vor Archivbomben.
MAX_ENTPACKT = 300 * 1024 * 1024


class PaketFehler(ValueError):
    """Paket, Prüfsumme oder Signatur ungültig — nichts einspielen."""


# ── Versionen und Kanäle ─────────────────────────────────────────────────────

def version_schluessel(v: str) -> tuple | None:
    """Sortierschlüssel: 0.2.40-beta.1 < 0.2.40-beta.2 < 0.2.40 < 0.2.41.
    None für alles, was kein Release-Format hat."""
    m = _VERSION_RE.match((v or "").strip().lstrip("v"))
    if not m:
        return None
    a, b, c, beta = m.groups()
    ist_beta = "-beta" in v
    return (int(a), int(b), int(c), 0 if ist_beta else 1, int(beta or 0))


def kanal_von(v: str) -> str | None:
    """Kanal aus der Version bzw. dem Tag: ohne Suffix stable, -beta[.N] beta."""
    if version_schluessel(v) is None:
        return None
    return "beta" if "-beta" in v else "stable"


def paket_name(version: str, art: str) -> str:
    return f"{NAME}-{version}-{ART_ENDUNG[art]}"


def paket_name_gueltig(name: str) -> bool:
    return bool(_PAKET_RE.match(name or ""))


# ── Prüfsummen und Signatur ──────────────────────────────────────────────────

def summen_lesen(text: bytes | str) -> dict[str, str]:
    """SHA256SUMS (Format von sha256sum) → {Dateiname: hex}."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    aus: dict[str, str] = {}
    for zeile in text.splitlines():
        if not zeile.strip():
            continue
        m = re.match(r"^([0-9a-f]{64}) [ *](\S+)$", zeile.strip())
        if not m:
            raise PaketFehler(f"SHA256SUMS: Zeile unlesbar: {zeile[:80]!r}")
        aus[m.group(2)] = m.group(1)
    return aus


def summen_schreiben(dateien: list[Path]) -> str:
    return "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                   for p in sorted(dateien, key=lambda p: p.name))


def signatur_pruefen(summen: bytes, signatur: bytes,
                     schluessel: tuple[str, ...] | None = None) -> None:
    """Ed25519-Signatur über SHA256SUMS prüfen. Wirft PaketFehler."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    schluessel = RELEASE_SCHLUESSEL if schluessel is None else schluessel
    if not schluessel:
        raise PaketFehler("Kein Prüfschlüssel eingebaut — ohne gültige Signatur "
                          "wird nichts eingespielt.")
    try:
        sig = base64.b64decode(signatur.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise PaketFehler("Signatur ist kein gültiges Base64.")
    if len(sig) != 64:
        raise PaketFehler("Signatur hat nicht die Länge einer Ed25519-Signatur.")
    for b64 in schluessel:
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(b64)).verify(sig, summen)
            return
        except InvalidSignature:
            continue
    raise PaketFehler("Signatur der Prüfsummen ungültig — Release nicht vom "
                      "Herausgeber signiert oder verändert.")


# ── Container-Abbilder (Docker) ──────────────────────────────────────────────
# Die Abbilder auf ghcr.io sind keine Release-Dateien, also stehen sie nicht in SHA256SUMS
# (ältere Relays wiesen eine fremde Zeile dort ab). Stattdessen nennt IMAGE-DIGESTS je Abbild
# den Index-Digest der Fassung, signiert mit demselben Schlüssel (IMAGE-DIGESTS.sig). Ein Pull
# nach Digest ist inhaltsadressiert: Was so geholt wird, IST das signierte Abbild.
BILDER = "IMAGE-DIGESTS"
BILDER_SIGNATUR = "IMAGE-DIGESTS.sig"
ABBILD_RELAY = "ghcr.io/azitc-ac/exo-smtp-relay"
ABBILD_MTA = "ghcr.io/azitc-ac/exo-smtp-relay-mta"
ABBILDER = {"relay": ABBILD_RELAY, "mta": ABBILD_MTA}
_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def bilder_schreiben(version: str, digests: dict[str, str]) -> str:
    """IMAGE-DIGESTS für eine Fassung: „sha256:<hex>  <abbild>:<version>“ je Abbild."""
    if version_schluessel(version) is None:
        raise PaketFehler(f"{BILDER}: keine Release-Version: {version!r}")
    if set(digests) != set(ABBILDER) or not all(_DIGEST_RE.match(d or "") for d in digests.values()):
        raise PaketFehler(f"{BILDER}: je Abbild ({', '.join(ABBILDER)}) genau ein sha256-Digest nötig")
    return "".join(f"{digests[k]}  {ABBILDER[k]}:{version}\n" for k in sorted(ABBILDER))


def bilder_lesen(text: bytes | str, version: str) -> dict[str, str]:
    """IMAGE-DIGESTS → {"relay": digest, "mta": digest} für genau DIESE Fassung. Jede andere
    Zeile, eine fehlende oder doppelte ist ein Fehler — nichts wird erraten."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    erwartet = {f"{a}:{version}": k for k, a in ABBILDER.items()}
    aus: dict[str, str] = {}
    for zeile in text.splitlines():
        if not zeile.strip():
            continue
        m = re.match(r"^(sha256:[0-9a-f]{64})  (\S+)$", zeile.strip())
        if not m or m.group(2) not in erwartet or erwartet[m.group(2)] in aus:
            raise PaketFehler(f"{BILDER}: Zeile unerwartet: {zeile[:120]!r}")
        aus[erwartet[m.group(2)]] = m.group(1)
    if set(aus) != set(ABBILDER):
        raise PaketFehler(f"{BILDER}: es fehlt {', '.join(sorted(set(ABBILDER) - set(aus)))}")
    return aus


def bilder_pruefen(text: bytes, signatur: bytes, version: str,
                   schluessel: tuple[str, ...] | None = None) -> dict[str, str]:
    """ERST die Signatur über genau diese Bytes, DANN lesen. Wirft PaketFehler."""
    signatur_pruefen(text, signatur, schluessel)
    return bilder_lesen(text, version)


# ── Compose-Datei des Releases (Docker-Update) ───────────────────────────────
# COMPOSE-DIGEST: „sha256:<hex>  docker-compose.yml“ (die Datei dieser Fassung) und je eine Zeile
# „sha256:<hex>  bekannt“ für jede früher ausgelieferte Fassung der Datei. Dieselbe Signatur
# (Ed25519, derselbe Schlüssel) wie bei IMAGE-DIGESTS; eine eigene Datei, damit ältere Relays,
# die IMAGE-DIGESTS streng lesen, nichts Unerwartetes sehen.
COMPOSE = "COMPOSE-DIGEST"
COMPOSE_SIGNATUR = "COMPOSE-DIGEST.sig"
COMPOSE_DATEI = "docker-compose.yml"


def compose_schreiben(inhalt: bytes, bekannt: list[str]) -> str:
    """COMPOSE-DIGEST für die Compose-Datei `inhalt` und die Hashes der früheren Fassungen."""
    ausgabe = [f"sha256:{hashlib.sha256(inhalt).hexdigest()}  {COMPOSE_DATEI}\n"]
    for h in sorted(set(bekannt)):
        if not _DIGEST_RE.match(h or ""):
            raise PaketFehler(f"{COMPOSE}: kein sha256-Hash: {h!r}")
        ausgabe.append(f"{h}  bekannt\n")
    return "".join(ausgabe)


def compose_lesen(text: bytes | str) -> tuple[str, set[str]]:
    """COMPOSE-DIGEST → (Hash der neuen Datei, Hashes der früheren Fassungen). Streng: jede andere Zeile,
    eine fehlende oder doppelte Dateizeile ist ein Fehler."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    neu: str | None = None
    bekannt: set[str] = set()
    for zeile in text.splitlines():
        if not zeile.strip():
            continue
        m = re.match(r"^(sha256:[0-9a-f]{64})  (\S+)$", zeile.strip())
        if not m or m.group(2) not in (COMPOSE_DATEI, "bekannt"):
            raise PaketFehler(f"{COMPOSE}: Zeile unerwartet: {zeile[:120]!r}")
        if m.group(2) == "bekannt":
            bekannt.add(m.group(1))
        elif neu is not None:
            raise PaketFehler(f"{COMPOSE}: {COMPOSE_DATEI} doppelt")
        else:
            neu = m.group(1)
    if neu is None:
        raise PaketFehler(f"{COMPOSE}: Zeile für {COMPOSE_DATEI} fehlt")
    return neu, bekannt


def compose_pruefen(text: bytes, signatur: bytes, inhalt: bytes,
                    schluessel: tuple[str, ...] | None = None) -> tuple[str, set[str]]:
    """ERST die Signatur über COMPOSE-DIGEST, DANN lesen, DANN der Hash der Datei. Wirft PaketFehler."""
    signatur_pruefen(text, signatur, schluessel)
    neu, bekannt = compose_lesen(text)
    ist = "sha256:" + hashlib.sha256(inhalt).hexdigest()
    if ist != neu:
        raise PaketFehler(f"{COMPOSE_DATEI} stimmt nicht mit {COMPOSE} überein "
                          f"(erwartet {neu[:19]}…, erhalten {ist[:19]}…).")
    return neu, bekannt


def paket_pruefen(paket: Path, summen: bytes, signatur: bytes,
                  schluessel: tuple[str, ...] | None = None) -> str:
    """Signatur UND Prüfsumme eines Pakets prüfen. Rückgabe: Version im Namen."""
    signatur_pruefen(summen, signatur, schluessel)
    m = _PAKET_RE.match(paket.name)
    if not m:
        raise PaketFehler(f"Unerwarteter Paketname {paket.name!r}.")
    soll = summen_lesen(summen).get(paket.name)
    if not soll:
        raise PaketFehler(f"{paket.name} steht nicht in SHA256SUMS.")
    ist = hashlib.sha256(paket.read_bytes()).hexdigest()
    if ist != soll:
        raise PaketFehler(f"Prüfsumme von {paket.name} stimmt nicht "
                          f"(erwartet {soll[:12]}…, erhalten {ist[:12]}…).")
    return m.group(1)


# ── Entpacken ────────────────────────────────────────────────────────────────

def _sicherer_name(name: str, wurzel: str) -> PurePosixPath | None:
    """Pfad innerhalb des Pakets relativ zum Kopfordner — oder PaketFehler."""
    if "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise PaketFehler(f"Unzulässiger Pfad im Paket: {name!r}")
    p = PurePosixPath(name)
    if ".." in p.parts:
        raise PaketFehler(f"Unzulässiger Pfad im Paket: {name!r}")
    if not p.parts or p.parts[0] != wurzel:
        raise PaketFehler(f"Datei ausserhalb von {wurzel}/: {name!r}")
    rest = PurePosixPath(*p.parts[1:]) if len(p.parts) > 1 else None
    if rest is not None and rest.parts[0] not in PAKET_INHALT:
        raise PaketFehler(f"Unerwarteter Eintrag im Paket: {name!r}")
    return rest


def _nur_installer(rest: PurePosixPath) -> bool:
    s = rest.as_posix()
    return any(s == p or s.startswith(p + "/") for p in OFFLINE_NUR_INSTALLER)


def entpacken(paket: Path, ziel: Path, version: str) -> None:
    """Paket nach `ziel` entpacken (Inhalt des Kopfordners). Nur reguläre
    Dateien und Verzeichnisse; keine Links, kein `..`, nichts ausserhalb der
    Paketliste. Prüft danach Pflichtdateien und die Version."""
    wurzel = f"{NAME}-{version}"
    ziel.mkdir(parents=True, exist_ok=False)
    gesamt = 0
    if paket.name.endswith(".zip"):
        with zipfile.ZipFile(paket) as z:
            for info in z.infolist():
                rest = _sicherer_name(info.filename.rstrip("/"), wurzel)
                if rest is None or _nur_installer(rest):
                    continue
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise PaketFehler(f"Verknüpfung im Paket: {info.filename!r}")
                if info.is_dir():
                    (ziel / rest).mkdir(parents=True, exist_ok=True)
                    continue
                gesamt += info.file_size
                if gesamt > MAX_ENTPACKT:
                    raise PaketFehler("Paket entpackt zu gross.")
                (ziel / rest).parent.mkdir(parents=True, exist_ok=True)
                (ziel / rest).write_bytes(z.read(info))
    else:
        raise PaketFehler(f"Unbekanntes Paketformat: {paket.name!r}")
    for pflicht in PFLICHT:
        if not (ziel / pflicht).is_file():
            raise PaketFehler(f"Pflichtdatei fehlt im Paket: {pflicht}")
    drin = (ziel / "VERSION").read_text(encoding="utf-8").strip()
    if drin != version:
        raise PaketFehler(f"Paket trägt Version {drin}, erwartet {version}.")


# ── Bauen (CI: tools/release.py bauen) ────────────────────────────────────────

def _dateien(quelle: Path):
    for teil in PAKET_INHALT:
        if teil == OFFLINE:
            continue                    # nur im Offline-Paket, aus der Stufe (bauen(offline=…))
        p = quelle / teil
        if p.is_file():
            yield p, teil
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix not in (".pyc", ".pyo"):
                    yield f, f.relative_to(quelle).as_posix()


# ── Zeitstempel der Paketeinträge ────────────────────────────────────────────
# Jeder Eintrag trägt DENSELBEN Zeitpunkt: das Commit-Datum des gebauten Stands, damit der
# Explorer keine „veralteten“ Dateien zeigt und zweimal Bauen trotzdem dieselben Bytes ergibt.
# Quelle in dieser Reihenfolge (zeitstempel()):
#   1. SOURCE_DATE_EPOCH (Standard reproduzierbarer Builds, https://reproducible-builds.org),
#   2. `git log -1 --format=%ct` im Baum, wenn `quelle` selbst ein Git-Arbeitsbaum ist
#      (geht auch im flachen Checkout der CI, fetch-depth 1: der Commit selbst ist da),
#   3. sonst ZEIT_ERSATZ (01.01.2020) — nur für Testbäume ohne Git; tools/release.py
#      lässt den Ersatz für echte Releases NICHT zu.
# ZIP speichert Ortszeit ohne Zone, 2-Sekunden-Raster, ab 1980: also UTC, auf gerade
# Sekunden abgerundet, frühestens ZEIT_MIN.
ZEIT_ERSATZ = 1577836800                         # 2020-01-01 00:00:00 UTC
ZEIT_MIN = 315532800                             # 1980-01-01 00:00:00 UTC (ZIP-Untergrenze)


def zeitstempel(quelle: Path) -> tuple[int, str]:
    """(Sekunden seit 1970, Herkunft) für alle Einträge eines Pakets aus `quelle`.
    Herkunft: "SOURCE_DATE_EPOCH", "git" oder "ersatz"."""
    roh = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if roh:
        if not roh.isdigit():
            raise PaketFehler(f"SOURCE_DATE_EPOCH ist keine ganze Zahl: {roh!r}")
        wert, herkunft = int(roh), "SOURCE_DATE_EPOCH"
    else:
        wert, herkunft = ZEIT_ERSATZ, "ersatz"
        if (Path(quelle) / ".git").exists():
            try:
                aus = subprocess.run(["git", "-C", str(quelle), "log", "-1", "--format=%ct"],
                                     capture_output=True, text=True, timeout=30, check=True)
                if aus.stdout.strip().isdigit():
                    wert, herkunft = int(aus.stdout.strip()), "git"
            except (OSError, subprocess.SubprocessError):
                pass
    wert = max(wert, ZEIT_MIN)
    return wert - wert % 2, herkunft


def _zip_zeit(epoch: int) -> tuple[int, int, int, int, int, int]:
    return tuple(time.gmtime(epoch)[:6])  # type: ignore[return-value]


def bauen(quelle: Path, ziel: Path, version: str, offline: Path | None = None,
          zeit: int | None = None) -> list[Path]:
    """Windows-ZIP (und mit `offline` das Offline-ZIP) aus dem Baum `quelle` bauen
    (Kopfordner exo-smtp-relay-<version>/). Alle Einträge tragen EINEN
    Zeitstempel (`zeit`, sonst zeitstempel(quelle)), damit zweimal Bauen dieselben
    Bytes ergibt."""
    if zeit is None:
        zeit = zeitstempel(quelle)[0]
    zeit = max(int(zeit), ZEIT_MIN)
    zeit -= zeit % 2
    for pflicht in PFLICHT:
        if not (quelle / pflicht).is_file():
            raise PaketFehler(f"Pflichtdatei fehlt im Baum: {pflicht}")
    if (quelle / "VERSION").read_text(encoding="utf-8").strip() != version:
        raise PaketFehler("VERSION im Baum passt nicht zur Release-Version.")
    ziel.mkdir(parents=True, exist_ok=True)
    kopf = f"{NAME}-{version}"
    dateien = list(_dateien(quelle))

    zip_pfad = ziel / paket_name(version, "windows")
    with zipfile.ZipFile(zip_pfad, "w", zipfile.ZIP_DEFLATED) as z:
        for f, rel in dateien:
            info = zipfile.ZipInfo(f"{kopf}/{rel}", date_time=_zip_zeit(zeit))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, f.read_bytes())

    pakete = [zip_pfad]
    if offline is not None:
        pakete.append(_offline_zip(ziel, version, kopf, dateien, Path(offline), zeit))

    return pakete


OFFLINE_PFLICHT = ("inhalt.json", "wheels", "python", "module")


def _offline_zip(ziel: Path, version: str, kopf: str, dateien, stufe: Path,
                 zeit: int) -> Path:
    """Windows-ZIP plus offline/ aus `stufe` (tools/offline_paket.py vorbereiten). Wheels,
    Installer und Modul speichert ZIP nur (schon komprimiert)."""
    for teil in OFFLINE_PFLICHT:
        if not (stufe / teil).exists():
            raise PaketFehler(f"Offline-Stufe unvollständig: {teil} fehlt in {stufe}")
    pfad = ziel / paket_name(version, "windows-offline")
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        eintraege = list(dateien) + [(f, f"{OFFLINE}/{f.relative_to(stufe).as_posix()}")
                                     for f in sorted(stufe.rglob("*")) if f.is_file()]
        for f, rel in eintraege:
            info = zipfile.ZipInfo(f"{kopf}/{rel}", date_time=_zip_zeit(zeit))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_STORED if f.suffix in (".whl", ".exe", ".nupkg") \
                else zipfile.ZIP_DEFLATED
            z.writestr(info, f.read_bytes())
    return pfad
