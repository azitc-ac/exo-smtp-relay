#!/usr/bin/env python3
"""Release-Werkzeug — von .github/workflows/release.yml aufgerufen, lokal nutzbar.

    python tools/release.py kanal v0.2.40            Tag prüfen; version=/kanal= ausgeben
    python tools/release.py bauen dist               Windows-ZIP, SHA256SUMS
    python tools/release.py bauen dist <stufe>       dazu das Windows-Offline-Paket aus der Stufe
                                                     von tools/offline_paket.py vorbereiten
    python tools/release.py notizen 0.2.40           Abschnitt aus CHANGELOG.md
    python tools/release.py signieren dist/SHA256SUMS
                                 Schlüssel aus RELEASE_SIGNING_KEY (PEM); fehlt er → Abbruch
    python tools/release.py pruefen dist             Signatur + Prüfsummen gegen den EINGEBAUTEN
                                                     Schlüssel (app/update_paket.py)
    python tools/release.py bilder dist-bilder <version> <relay-digest> <mta-digest>
                                 IMAGE-DIGESTS der Container-Abbilder schreiben (Docker-Update)
    python tools/release.py signieren dist-bilder/IMAGE-DIGESTS   → IMAGE-DIGESTS.sig
    python tools/release.py bilder-pruefen dist-bilder <version>   Signatur gegen den EINGEBAUTEN
                                                     Schlüssel, Inhalt genau dieser Fassung
    python tools/release.py compose dist-bilder      docker-compose.yml und COMPOSE-DIGEST schreiben
    python tools/release.py signieren dist-bilder/COMPOSE-DIGEST   → COMPOSE-DIGEST.sig
    python tools/release.py compose-pruefen dist-bilder   Signatur und Hash der Datei prüfen
    python tools/release.py schluessel-erzeugen <datei.pem>
                                 NUR für den Herausgeber, lokal: privaten Schlüssel anlegen
                                 (Datei 0600, nie ins Repository) und den öffentlichen ausgeben
    python tools/release.py oeffentlich <datei.pem>  öffentlichen Schlüssel zu einem PEM ausgeben

Paketinhalt, Namen und Prüfung stehen in app/update_paket.py — derselbe Code,
mit dem das Relay ein Release vor dem Einspielen prüft.
"""
from __future__ import annotations

import base64
import os
import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import update_paket as up                                     # noqa: E402


def _fehler(text: str) -> int:
    print(f"FEHLER: {text}", file=sys.stderr)
    return 1


def kanal(tag: str) -> int:
    if not tag.startswith("v"):
        return _fehler(f"Tag {tag!r} beginnt nicht mit v")
    version = tag[1:]
    k = up.kanal_von(version)
    if k is None:
        return _fehler(f"Tag {tag!r}: erlaubt sind vX.Y.Z (stable) und vX.Y.Z-beta[.N] (beta)")
    if k == "stable" and not version.endswith(".0"):
        return _fehler(f"Tag {tag}: Stable-Fassungen heißen X.Y.0 (auch Fehlerbehebungen für eine Stable erscheinen "
                       f"als nächste X.(Y+1).0); {version} ist keine")
    datei = (WURZEL / "VERSION").read_text(encoding="utf-8").strip()
    if datei != version:
        return _fehler(f"Tag {tag} passt nicht zu VERSION ({datei})")
    if k == "stable":
        # Jede neue Hauptfunktion braucht einen Echtlauf-Beleg, bevor eine Stable entsteht.
        import echtlauf_beleg
        # Mit gesetztem Belegordner die volle Sperre (Belege und Siegel), sonst die öffentliche Prüfung des Siegels.
        modus = [] if echtlauf_beleg.belegordner() is not None else ["oeffentlich"]
        if echtlauf_beleg.main(["echtlauf_beleg.py", *modus, version]) != 0:
            return 1
    print(f"version={version}")
    print(f"kanal={k}")
    return 0


def bauen(ziel: str, stufe: str | None = None) -> int:
    version = (WURZEL / "VERSION").read_text(encoding="utf-8").strip()
    try:
        zeit, herkunft = up.zeitstempel(WURZEL)
    except up.PaketFehler as exc:
        return _fehler(str(exc))
    if herkunft == "ersatz":
        return _fehler("Kein Zeitstempel für die Pakete: weder SOURCE_DATE_EPOCH gesetzt noch "
                       "`git log -1 --format=%ct` lesbar (Git-Checkout?)")
    print(f"Zeitstempel {zeit} ({herkunft})")
    pakete = up.bauen(WURZEL, Path(ziel), version, Path(stufe) if stufe else None, zeit)
    (Path(ziel) / up.SUMMEN).write_text(up.summen_schreiben(pakete), encoding="utf-8")
    for p in pakete:
        print(f"{p.name}  {p.stat().st_size} Byte")
    return 0


def notizen(version: str) -> int:
    text = (WURZEL / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(version)} .*?(?=^## |\Z)", text, re.M | re.S)
    if not m:
        return _fehler(f"Kein Abschnitt „## {version}“ in CHANGELOG.md")
    print(m.group(0).strip())
    print("\nPrüfen: unter Linux `sha256sum -c --ignore-missing SHA256SUMS` (prüft die "
          "geladenen Dateien), unter Windows `(Get-FileHash .\\<datei> -Algorithm SHA256).Hash` "
          "und den Wert mit der Zeile der Datei in SHA256SUMS vergleichen. Die Signatur "
          "SHA256SUMS.sig (Ed25519) prüft das Relay vor dem Einspielen selbst. "
          "Vorabversionen (-beta) zeigt GitHub nicht als „Latest“.")
    return 0


def signieren(summen: str) -> int:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    pem = os.environ.get("RELEASE_SIGNING_KEY", "").strip()
    if not pem:
        return _fehler("RELEASE_SIGNING_KEY ist leer — ohne Signatur wird kein Release "
                       "veröffentlicht (docs/entwicklung.md → Releases).")
    schluessel = load_pem_private_key(pem.encode(), password=None)
    if not isinstance(schluessel, Ed25519PrivateKey):
        return _fehler("RELEASE_SIGNING_KEY ist kein Ed25519-Schlüssel")
    pfad = Path(summen)
    sig = base64.b64encode(schluessel.sign(pfad.read_bytes())).decode()
    name = {up.BILDER: up.BILDER_SIGNATUR, up.COMPOSE: up.COMPOSE_SIGNATUR}.get(pfad.name, up.SIGNATUR)
    (pfad.parent / name).write_text(sig + "\n", encoding="ascii")
    print(f"{name} geschrieben")
    return 0


def pruefen(verzeichnis: str) -> int:
    d = Path(verzeichnis)
    summen, sig = d / up.SUMMEN, d / up.SIGNATUR
    if not sig.is_file():
        return _fehler(f"{up.SIGNATUR} fehlt")
    try:
        for name in up.summen_lesen(summen.read_bytes()):
            up.paket_pruefen(d / name, summen.read_bytes(), sig.read_bytes())
            print(f"OK {name}")
    except up.PaketFehler as exc:
        return _fehler(f"{exc} — passt der Schlüssel in RELEASE_SIGNING_KEY zu "
                       "RELEASE_SCHLUESSEL in app/update_paket.py?")
    return 0


def bilder(verzeichnis: str, version: str, relay: str, mta: str) -> int:
    d = Path(verzeichnis)
    d.mkdir(parents=True, exist_ok=True)
    try:
        text = up.bilder_schreiben(version, {"relay": relay.strip(), "mta": mta.strip()})
    except up.PaketFehler as exc:
        return _fehler(str(exc))
    (d / up.BILDER).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


def compose_hashen() -> list[str]:
    """Hashes aller bisher ausgelieferten Fassungen der Compose-Datei (tools/compose-hashen.txt)."""
    pfad = WURZEL / "tools" / "compose-hashen.txt"
    return [z.split()[0] for z in pfad.read_text(encoding="utf-8").splitlines()
            if z.strip() and not z.lstrip().startswith("#")]


def compose(verzeichnis: str) -> int:
    d = Path(verzeichnis)
    d.mkdir(parents=True, exist_ok=True)
    inhalt = (WURZEL / up.COMPOSE_DATEI).read_bytes()
    try:
        text = up.compose_schreiben(inhalt, compose_hashen())
    except up.PaketFehler as exc:
        return _fehler(str(exc))
    (d / up.COMPOSE_DATEI).write_bytes(inhalt)
    (d / up.COMPOSE).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


def compose_pruefen(verzeichnis: str) -> int:
    d = Path(verzeichnis)
    try:
        neu, bekannt = up.compose_pruefen((d / up.COMPOSE).read_bytes(), (d / up.COMPOSE_SIGNATUR).read_bytes(),
                                          (d / up.COMPOSE_DATEI).read_bytes())
    except (OSError, up.PaketFehler) as exc:
        return _fehler(f"{exc} — passt der Schlüssel in RELEASE_SIGNING_KEY zu "
                       "RELEASE_SCHLUESSEL in app/update_paket.py?")
    print(f"OK {up.COMPOSE_DATEI} {neu} ({len(bekannt)} frühere Fassungen)")
    return 0


def bilder_pruefen(verzeichnis: str, version: str) -> int:
    d = Path(verzeichnis)
    try:
        aus = up.bilder_pruefen((d / up.BILDER).read_bytes(), (d / up.BILDER_SIGNATUR).read_bytes(), version)
    except (OSError, up.PaketFehler) as exc:
        return _fehler(f"{exc} — passt der Schlüssel in RELEASE_SIGNING_KEY zu "
                       "RELEASE_SCHLUESSEL in app/update_paket.py?")
    for k, v in sorted(aus.items()):
        print(f"OK {k} {v}")
    return 0


def _oeffentlich_b64(schluessel) -> str:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return base64.b64encode(schluessel.public_key().public_bytes(
        Encoding.Raw, PublicFormat.Raw)).decode()


def schluessel_erzeugen(datei: str) -> int:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (Encoding, NoEncryption,
                                                              PrivateFormat)
    pfad = Path(datei).expanduser().resolve()
    if pfad.exists():
        return _fehler(f"{pfad} existiert schon — nicht überschrieben")
    try:
        pfad.relative_to(WURZEL)
        return _fehler("Der private Schlüssel gehört NICHT in das Repository")
    except ValueError:
        pass
    k = Ed25519PrivateKey.generate()
    fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(k.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    print(f"Privater Schlüssel: {pfad}")
    print(f"Öffentlicher Schlüssel (in RELEASE_SCHLUESSEL eintragen): {_oeffentlich_b64(k)}")
    return 0


def oeffentlich(datei: str) -> int:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    print(_oeffentlich_b64(load_pem_private_key(Path(datei).read_bytes(), password=None)))
    return 0


BEFEHLE = {"kanal": kanal, "bauen": bauen, "notizen": notizen, "signieren": signieren,
           "pruefen": pruefen, "compose": compose, "compose-pruefen": compose_pruefen, "schluessel-erzeugen": schluessel_erzeugen,
           "oeffentlich": oeffentlich}

if __name__ == "__main__":
    if sys.argv[1:2] == ["bilder"] and len(sys.argv) == 6:
        sys.exit(bilder(*sys.argv[2:6]))
    if sys.argv[1:2] == ["bilder-pruefen"] and len(sys.argv) == 4:
        sys.exit(bilder_pruefen(sys.argv[2], sys.argv[3]))
    if sys.argv[1:2] == ["bauen"] and len(sys.argv) == 4:
        sys.exit(bauen(sys.argv[2], sys.argv[3]))
    if len(sys.argv) != 3 or sys.argv[1] not in BEFEHLE:
        print(__doc__)
        sys.exit(2)
    sys.exit(BEFEHLE[sys.argv[1]](sys.argv[2]))
