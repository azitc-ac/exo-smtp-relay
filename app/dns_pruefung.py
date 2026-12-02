"""Löst der Hostname im eigenen Netz auf — und zwar auf DIESEN Server?

ANLASS (Abnahme 0.2.66-beta, Alex 01.12.2026): Der öffentliche Hostname stand im Zertifikat von
Let's Encrypt, löste auf dem Server aber nur über einen hosts-Eintrag auf 127.0.0.1 auf. Andere PCs
und Geräte erreichten das Relay unter diesem Namen nicht, und der Startmenü-Link wich auf den
Rechnernamen aus — mit Zertifikatswarnung. Entscheidung: Der Name gehört ins INTERNE DNS
(Split-DNS) und zeigt auf die Adresse dieses Servers; von aussen braucht ihn niemand (nur
Let's Encrypt über HTTP-01). Geprüft wird beim Eintragen in Schritt 2 und bei jedem Laden der
Seite (kurz zwischengespeichert).

Grenzen, ausdrücklich:
  * Geprüft wird mit dem Resolver DES SERVERS. Ein Admin-PC mit anderem DNS kann anders auflösen;
    das prüft der Browser selbst, bevor er auf den Namen wechselt (base.html, tlsNeustart).
  * Im Container ist die eigene Adresse die des Containers, nicht die des Wirts — dort wird nur
    geprüft, ob der Name auflöst und nicht auf Loopback zeigt.
"""
from __future__ import annotations

import ipaddress
import socket
import time

_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_S = 30.0


def _aufloesen(name: str) -> list[str]:
    adressen: list[str] = []
    for *_, sockaddr in socket.getaddrinfo(name, None, proto=socket.IPPROTO_TCP):
        ip = sockaddr[0].split("%", 1)[0]
        if ip not in adressen:
            adressen.append(ip)
    return adressen


def ausgangsadressen() -> set[str]:
    """Die Quelladresse(n), die das System für eine Verbindung ins Netz wählen würde (UDP-connect
    sendet nichts) — die Adresse, unter der Geräte den Server im LAN erreichen."""
    aus: set[str] = set()
    for familie, ziel in ((socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1")):
        try:
            with socket.socket(familie, socket.SOCK_DGRAM) as s:
                s.connect((ziel, 9))
                aus.add(s.getsockname()[0].split("%", 1)[0])
        except OSError:
            pass
    return {a for a in aus if not ipaddress.ip_address(a).is_loopback}


def eigene_adressen() -> set[str]:
    """Adressen dieses Rechners, ohne Zusatzpaket: über den eigenen Namen und die Quelladresse,
    die das System für eine Verbindung ins Netz wählen würde (UDP-connect sendet nichts)."""
    eigene: set[str] = set()
    for name in {socket.gethostname(), socket.getfqdn()}:
        try:
            eigene.update(_aufloesen(name))
        except OSError:
            pass
    eigene.update(ausgangsadressen())
    return {a for a in eigene if not ipaddress.ip_address(a).is_loopback}


def pruefen(name: str, *, container: bool | None = None, frisch: bool = False) -> dict:
    """{ok, name, adressen, eigene, hinweis}. ok = löst auf UND zeigt auf diesen Server
    (im Container: löst auf, nicht auf Loopback)."""
    name = (name or "").strip().lower().rstrip(".")
    if not name:
        return {"ok": False, "name": "", "adressen": [], "eigene": [], "hinweis": ""}
    jetzt = time.monotonic()
    if not frisch and name in _CACHE and jetzt - _CACHE[name][0] < _CACHE_S:
        return _CACHE[name][1]
    if container is None:
        import aktualisierung
        container = aktualisierung.betriebsart() == "docker"
    eigene = sorted(eigene_adressen())
    # Vorschlag nur die Adresse, über die der Server ins Netz geht — nicht jede lokale (unter
    # systemd-resolved lieferte der eigene Name auch docker0 172.17.0.1, HV1 02.12.2026). Geprüft wird
    # weiter gegen ALLE eigenen Adressen (`eigene`).
    netz = [a for a in sorted(ausgangsadressen()) if a in eigene]
    vorschlag = (", ".join(a for a in netz if ":" not in a) or ", ".join(netz)
                 or ", ".join(a for a in eigene if ":" not in a) or ", ".join(eigene) or "die Adresse dieses Servers")
    try:
        adressen = _aufloesen(name)
    except OSError:
        adressen = []
    if not adressen:
        ergebnis = {"ok": False, "hinweis":
                    f"{name} löst nicht auf. Lege im internen DNS einen Eintrag {name} → {vorschlag} an "
                    "und prüfe erneut. Öffentlich muss der Name nur für Let's Encrypt über HTTP-01 auflösen."}
    elif all(ipaddress.ip_address(a).is_loopback for a in adressen):
        ergebnis = {"ok": False, "hinweis":
                    f"{name} zeigt auf {', '.join(adressen)} — vermutlich ein Eintrag in der hosts-Datei. "
                    f"Andere PCs und Geräte erreichen das Relay so nicht. Lege im internen DNS einen "
                    f"Eintrag {name} → {vorschlag} an (und entferne den hosts-Eintrag)."}
    elif container:
        ergebnis = {"ok": True, "hinweis":
                    f"{name} löst auf ({', '.join(adressen)}). Ob das der Docker-Host ist, lässt sich im "
                    "Container nicht prüfen."}
    elif set(adressen) & set(eigene):
        ergebnis = {"ok": True, "hinweis": f"{name} löst auf diesen Server auf ({', '.join(adressen)})."}
    else:
        ergebnis = {"ok": False, "hinweis":
                    f"{name} löst auf {', '.join(adressen)} auf, dieser Server hat aber {vorschlag}. "
                    f"Lege im internen DNS einen Eintrag {name} → {vorschlag} an."}
    ergebnis.update({"name": name, "adressen": adressen, "eigene": eigene})
    _CACHE[name] = (jetzt, ergebnis)
    return ergebnis
