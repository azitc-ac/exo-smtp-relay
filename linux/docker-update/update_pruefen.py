#!/usr/bin/env python3
"""Docker-Update: Release-Angaben AUF DEM HOST laden und ihre Signatur prüfen.

    update_pruefen.py bilder  <zielversion> <laufende version>            → „relay sha256:…“, „mta sha256:…“
    update_pruefen.py compose <zielversion> <laufende version> <datei>    → „compose sha256:…“, „bekannt sha256:…“ …
    update_pruefen.py selbsttest                                          → 0, wenn dieser Host Signaturen prüfen kann

Aufgerufen vom Update-Dienst daneben (root). Der Container kommt darin nicht vor: Er könnte übernommen sein und dem
Host sonst ein fremdes Abbild oder eine fremde docker-compose.yml unterschieben, und die gäbe ihm den ganzen Host.
Deshalb liegt auch der Prüfschlüssel hier und nicht nur im Abbild.

Ausgabe auf stdout nur nach gültiger Signatur; Fehler auf stderr, Rückgabe ≠ 0. Nur Standardbibliothek und `openssl`
ab Fassung 3. Die Regeln (Format, Reihenfolge der Fassungen, Schlüssel) entsprechen app/update_paket.py; ein Test
vergleicht beide.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

# Hauptschlüssel und Reserve, dieselben wie update_paket.RELEASE_SCHLUESSEL (Ed25519, 32 Byte, Base64)
SCHLUESSEL = ("BW4h8umUvD5H4PZ6k5E3qIITyEUhoP3gQQUaLYLZD84=", "AvB4kdUIcqtnvJLftPOGpRcsLjnJffrCGiJVIdkDEvk=")
QUELLE = "https://github.com/azitc-ac/exo-smtp-relay/releases/download"
ABBILDER = {"relay": "ghcr.io/azitc-ac/exo-smtp-relay", "mta": "ghcr.io/azitc-ac/exo-smtp-relay-mta"}
COMPOSE_DATEI = "docker-compose.yml"
ZEILE = re.compile(r"^(sha256:[0-9a-f]{64})  (\S+)$")
VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-beta(?:\.(\d+))?)?$")
SPKI_ED25519 = bytes.fromhex("302a300506032b6570032100")      # DER-Kopf eines öffentlichen Ed25519-Schlüssels
# RFC 8032, 7.1, Test 2
PROBE = ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
         "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aee"
         "b00d291612bb0c00")


class Abgelehnt(Exception):
    """Text für den Administrator."""


def version_schluessel(v: str) -> tuple | None:
    m = VERSION.match(v or "")
    return (int(m[1]), int(m[2]), int(m[3]), 0 if "-beta" in v else 1, int(m[4] or 0)) if m else None


def nicht_neuer_pruefen(ziel: str, jetzt: str) -> None:
    z, j = version_schluessel(ziel), version_schluessel(jetzt)
    if z is None:
        raise Abgelehnt(f"Keine Release-Version: {ziel!r}")
    if j is None:
        raise Abgelehnt("Die laufende Fassung ließ sich nicht bestimmen")
    if z <= j:
        raise Abgelehnt(f"{ziel} ist nicht neuer als die laufende Fassung {jetzt} — zurück geht es nur von Hand.")


def laden(version: str, name: str, hoechstens: int) -> bytes:
    # Andere Quelle und anderer Schlüssel nur für die Tests; gesetzt werden können sie nur in der Umgebung des Dienstes.
    url = f"{os.environ.get('UPDATE_QUELLE', QUELLE)}/v{version}/{name}"
    try:
        with urllib.request.urlopen(url, timeout=60) as r:                      # noqa: S310  (feste Adresse, Inhalt signiert)
            daten = r.read(hoechstens + 1)
    except Exception as exc:                                                    # noqa: BLE001
        raise Abgelehnt(f"{name} von v{version} nicht ladbar: {exc}") from exc
    if len(daten) > hoechstens:
        raise Abgelehnt(f"{name} von v{version} ist zu groß")
    return daten


def _signatur_gilt(text: bytes, signatur: bytes, schluessel: bytes) -> bool:
    with tempfile.TemporaryDirectory() as ordner:
        pfade = {}
        for name, inhalt in (("text", text), ("sig", signatur), ("key", SPKI_ED25519 + schluessel)):
            pfade[name] = os.path.join(ordner, name)
            with open(pfade[name], "wb") as f:
                f.write(inhalt)
        r = subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey", pfade["key"], "-rawin",
                            "-in", pfade["text"], "-sigfile", pfade["sig"]], capture_output=True, timeout=30)
    return r.returncode == 0


def selbsttest() -> None:
    """Erkennt dieser Host eine echte Signatur UND weist er eine falsche ab?"""
    schluessel, text, sig = (bytes.fromhex(x) for x in PROBE)
    try:
        gut = _signatur_gilt(text, sig, schluessel) and not _signatur_gilt(text + b"x", sig, schluessel)
    except (OSError, subprocess.SubprocessError):
        gut = False
    if not gut:
        raise Abgelehnt("Dieser Host kann die Signatur nicht prüfen: openssl ab Fassung 3 wird gebraucht "
                        "(openssl version)")


def signatur_pruefen(text: bytes, signatur: bytes) -> None:
    selbsttest()
    try:
        roh = base64.b64decode(signatur.strip(), validate=True)
    except ValueError as exc:
        raise Abgelehnt("Signatur ist kein gültiges Base64") from exc
    schluessel = os.environ.get("UPDATE_SCHLUESSEL")
    if len(roh) != 64 or not any(_signatur_gilt(text, roh, base64.b64decode(k))
                                 for k in ((schluessel,) if schluessel else SCHLUESSEL)):
        raise Abgelehnt("Signatur ungültig — nichts verwendet")


def _zeilen(text: bytes, name: str) -> list[tuple[str, str]]:
    aus = []
    for zeile in text.decode("utf-8").splitlines():
        if not zeile.strip():
            continue
        m = ZEILE.match(zeile.strip())
        if not m:
            raise Abgelehnt(f"{name}: Zeile unerwartet: {zeile[:120]!r}")
        aus.append((m[2], m[1]))
    return aus


def bilder(version: str) -> dict[str, str]:
    text = laden(version, "IMAGE-DIGESTS", 64 * 1024)
    signatur_pruefen(text, laden(version, "IMAGE-DIGESTS.sig", 4096))
    erwartet = {f"{a}:{version}": k for k, a in ABBILDER.items()}
    aus: dict[str, str] = {}
    for was, digest in _zeilen(text, "IMAGE-DIGESTS"):
        if was not in erwartet or erwartet[was] in aus:
            raise Abgelehnt(f"IMAGE-DIGESTS: Zeile unerwartet: {was[:120]!r}")
        aus[erwartet[was]] = digest
    if set(aus) != set(ABBILDER):
        raise Abgelehnt("IMAGE-DIGESTS: es fehlt " + ", ".join(sorted(set(ABBILDER) - set(aus))))
    return aus


def compose(version: str) -> tuple[bytes, str, set[str]]:
    text = laden(version, "COMPOSE-DIGEST", 64 * 1024)
    signatur_pruefen(text, laden(version, "COMPOSE-DIGEST.sig", 4096))
    neu, bekannt = None, set()
    for was, digest in _zeilen(text, "COMPOSE-DIGEST"):
        if was == "bekannt":
            bekannt.add(digest)
        elif was == COMPOSE_DATEI and neu is None:
            neu = digest
        else:
            raise Abgelehnt(f"COMPOSE-DIGEST: Zeile unerwartet: {was[:120]!r}")
    if neu is None:
        raise Abgelehnt(f"COMPOSE-DIGEST: Zeile für {COMPOSE_DATEI} fehlt")
    inhalt = laden(version, COMPOSE_DATEI, 64 * 1024)
    if "sha256:" + hashlib.sha256(inhalt).hexdigest() != neu:
        raise Abgelehnt(f"Prüfsumme von {COMPOSE_DATEI} stimmt nicht mit COMPOSE-DIGEST überein")
    return inhalt, neu, bekannt


def main(argv: list[str]) -> int:
    try:
        if argv == ["selbsttest"]:
            selbsttest()
        elif len(argv) == 3 and argv[0] == "bilder":
            nicht_neuer_pruefen(argv[1], argv[2])
            for k, d in sorted(bilder(argv[1]).items()):
                print(f"{k} {d}")
        elif len(argv) == 4 and argv[0] == "compose":
            nicht_neuer_pruefen(argv[1], argv[2])
            inhalt, neu, bekannt = compose(argv[1])
            with open(argv[3], "xb") as f:
                f.write(inhalt)
            print(f"compose {neu}")
            for h in sorted(bekannt):
                print(f"bekannt {h}")
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (Abgelehnt, OSError, UnicodeDecodeError, subprocess.SubprocessError) as exc:
        print(f"Abgelehnt: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
