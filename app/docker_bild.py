"""Docker-Update: geprüfte Abbild-Digests einer Fassung — nur noch für Host-Dienste vor Stufe 4.

Seit Stufe 4 prüft der Host selbst (linux/docker-update/update_pruefen.py) und ruft dieses Modul nicht mehr auf. Es
bleibt, weil der Host-Dienst nicht mit dem Abbild kommt: Eine Installation mit älterem Dienst braucht es für ihr
nächstes Update. Entfallen kann es, wenn keine Fassung mehr einen älteren Dienst bedienen muss.

    docker compose exec -T exo-smtp-relay python -m docker_bild <version>

läuft im BISHER laufenden, also vertrauten Container: Er lädt IMAGE-DIGESTS und
IMAGE-DIGESTS.sig des Releases v<version>, prüft die Signatur gegen den eingebauten Schlüssel
(update_paket, derselbe wie für die Pakete) und gibt erst dann je Abbild eine Zeile aus:

    relay sha256:<hex>
    mta sha256:<hex>

Mit dem zweiten Argument `compose` holt er stattdessen die Compose-Datei der Fassung: COMPOSE-DIGEST und
COMPOSE-DIGEST.sig (gleiche Signatur), prüft den Hash von docker-compose.yml, legt die Datei nach
data/.update-compose und gibt aus:

    compose sha256:<hex>
    bekannt sha256:<hex>        (je früher ausgelieferter Fassung der Datei)

Sonst nichts auf stdout, Fehler auf stderr, Rückgabe ≠ 0. Der Host-Dienst braucht dafür weder
Python-Kryptografie noch den Schlüssel; er nimmt einen Digest NUR aus dieser Ausgabe.

Kein Downgrade: Eine Fassung, die nicht neuer ist als die laufende, lehnt dieser Weg immer ab.
Zurück auf eine ältere Fassung geht nur von Hand (README → Docker).
"""
from __future__ import annotations

import sys
from pathlib import Path

import config
import update_paket

COMPOSE_ABLAGE = ".update-compose"        # in data/, vom Host-Dienst abgeholt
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


def _nicht_neuer_pruefen(version: str, aktuell: str | None) -> None:
    aktuell = config.VERSION if aktuell is None else aktuell
    ziel, jetzt = update_paket.version_schluessel(version), update_paket.version_schluessel(aktuell)
    if ziel is None:
        raise update_paket.PaketFehler(f"Keine Release-Version: {version!r}")
    if jetzt is not None and ziel <= jetzt:
        raise update_paket.PaketFehler(f"{version} ist nicht neuer als die laufende Fassung {aktuell} — "
                                       "zurück geht es nur von Hand.")


def compose(version: str, ziel: Path | None = None, aktuell: str | None = None) -> tuple[str, set[str]]:
    """Signiert geprüfte Compose-Datei der Fassung `version`, abgelegt in `ziel` (Vorgabe: data/.update-compose).
    → (Hash der Datei, Hashes früherer Fassungen). Wirft update_paket.PaketFehler."""
    version = (version or "").strip()
    _nicht_neuer_pruefen(version, aktuell)
    basis = f"{RELEASE_DOWNLOAD}/v{version}"
    try:
        text = _laden(f"{basis}/{update_paket.COMPOSE}", 64 * 1024)
        sig = _laden(f"{basis}/{update_paket.COMPOSE_SIGNATUR}", 4096)
        inhalt = _laden(f"{basis}/{update_paket.COMPOSE_DATEI}", 64 * 1024)
    except Exception as exc:                                  # noqa: BLE001
        raise update_paket.PaketFehler(f"{update_paket.COMPOSE} von v{version} nicht ladbar: {exc}") from exc
    neu, bekannt = update_paket.compose_pruefen(text, sig, inhalt)
    ziel = ziel or Path(config.DATA_DIR) / COMPOSE_ABLAGE
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.write_bytes(inhalt)
    tmp.replace(ziel)
    return neu, bekannt


def main(argv: list[str]) -> int:
    if len(argv) in (2, 4) and argv[1] == "compose" and (len(argv) == 2 or argv[2] == "--von"):
        # `--von <Fassung>`: die Fassung, von der aus aktualisiert wird. Nötig, wenn die Prüfung nicht im laufenden,
        # sondern in einem frisch gestarteten Abbild der Zielfassung läuft (dessen eigene Version ist die Zielversion).
        try:
            neu, bekannt = compose(argv[0], aktuell=argv[3] if len(argv) == 4 else None)
        except (update_paket.PaketFehler, OSError) as exc:
            print(f"Abgelehnt: {exc}", file=sys.stderr)
            return 1
        print(f"compose {neu}")
        for h in sorted(bekannt):
            print(f"bekannt {h}")
        return 0
    if len(argv) != 1:
        print("Aufruf: python -m docker_bild <version> [compose [--von <Fassung>]]", file=sys.stderr)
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
