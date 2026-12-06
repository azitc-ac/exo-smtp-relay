"""Docker-Update: geprüfte Abbild-Digests einer Fassung — aufgerufen vom Host-Dienst.

    docker compose exec -T exo-smtp-relay python -m docker_bild <version>

läuft im BISHER laufenden, also vertrauten Container: Er lädt IMAGE-DIGESTS und
IMAGE-DIGESTS.sig des Releases v<version>, prüft die Signatur gegen den eingebauten Schlüssel
(update_paket, derselbe wie für die Pakete) und gibt erst dann je Abbild eine Zeile aus:

    relay sha256:<hex>
    mta sha256:<hex>

Sonst nichts auf stdout, Fehler auf stderr, Rückgabe ≠ 0. Der Host-Dienst braucht dafür weder
Python-Kryptografie noch den Schlüssel; er nimmt einen Digest NUR aus dieser Ausgabe.

Kein Downgrade: Eine Fassung, die nicht neuer ist als die laufende, lehnt dieser Weg immer ab.
Zurück auf eine ältere Fassung geht nur von Hand (README → Docker).
"""
from __future__ import annotations

import sys

import config
import update_paket

RELEASE_DOWNLOAD = "https://github.com/azitc-ac/exo-smtp-relay/releases/download"


def _laden(url: str, max_bytes: int) -> bytes:
    import aktualisierung
    return aktualisierung._laden(url, accept="application/octet-stream", max_bytes=max_bytes)


def digests(version: str, aktuell: str | None = None) -> dict[str, str]:
    """Signiert geprüfte Digests der Fassung `version`. Wirft update_paket.PaketFehler."""
    version = (version or "").strip()
    aktuell = config.VERSION if aktuell is None else aktuell
    ziel, jetzt = update_paket.version_schluessel(version), update_paket.version_schluessel(aktuell)
    if ziel is None:
        raise update_paket.PaketFehler(f"Keine Release-Version: {version!r}")
    if jetzt is not None and ziel <= jetzt:
        raise update_paket.PaketFehler(f"{version} ist nicht neuer als die laufende Fassung {aktuell} — "
                                       "zurück geht es nur von Hand.")
    basis = f"{RELEASE_DOWNLOAD}/v{version}"
    try:
        text = _laden(f"{basis}/{update_paket.BILDER}", 64 * 1024)
        sig = _laden(f"{basis}/{update_paket.BILDER_SIGNATUR}", 4096)
    except Exception as exc:                                  # noqa: BLE001
        raise update_paket.PaketFehler(f"{update_paket.BILDER} von v{version} nicht ladbar: {exc}") from exc
    return update_paket.bilder_pruefen(text, sig, version)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Aufruf: python -m docker_bild <version>", file=sys.stderr)
        return 2
    try:
        d = digests(argv[0])
    except update_paket.PaketFehler as exc:
        print(f"Abgelehnt: {exc}", file=sys.stderr)
        return 1
    for k in sorted(d):
        print(f"{k} {d[k]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
