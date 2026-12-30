"""Kein Test erreicht einen fremden Rechner: Jeder Versuch scheitert UND macht den Test rot.

Nur sperren genügt nicht. Der Code fängt Netzfehler ab (eine abgelehnte Anfrage ist im Betrieb normal), der Test bliebe also grün
und liefe auf einem Rechner ohne Sperre wirklich hinaus. Deshalb merkt sich die Sperre jeden Versuch; conftest prüft nach jedem Test.

Erreichbar bleibt der eigene Rechner (127.0.0.0/8, ::1, localhost, Unix-Sockets). Abgedeckt:
* dieser Python-Prozess: Verbindungen, UDP und Namensauflösung, auch über httpx, smtplib, asyncio und Fäden. Rot bei jedem Versuch.
* Browser (playwright): fremde Namen lösen nicht auf. Gesperrt, aber nicht rot: Seiten laden etwa office.js von Microsoft.
* Kindprozesse: Proxy ins Leere (curl, git, pip, PowerShell, Python), in Node zusätzlich eine eigene Sperre. Gesperrt, nicht rot.
Wer in einem Kindprozess selbst einen Socket ohne Proxy öffnet, kommt daran vorbei.
"""
import ipaddress
import os
import socket
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

versuche: list[str] = []
erlaubt: set[str] = set()                      # nur während eines Tests mit @pytest.mark.netz_lesend(host): Name und seine Adressen
NEBENABRUFE = {"api.github.com",                                                    # gibt es eine neue Fassung? (update_core)
               "api.ipify.org", "checkip.amazonaws.com", "ifconfig.me",          # eigene öffentliche Adresse (abnahme)
               "169.254.169.254"}                                                 # Azure-Metadaten der VM (azure_imds)
_DOKU = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "2001:db8::/32")]
NACHBARN = {"mta"}      # Containername aus docker-compose.yml, außerhalb nie auflösbar: gesperrt, aber kein Versuch nach außen
_echt = {n: getattr(socket.socket, n) for n in ("connect", "connect_ex", "sendto")}
_getaddrinfo, _popen = socket.getaddrinfo, subprocess.Popen.__init__
_LEER = os.environ.get("NETZ_SPERRE_PROXY", "http://127.0.0.1:9")         # zum Messen: eigener Mithörer statt Port 9
_KIND = {"HTTP_PROXY": _LEER, "HTTPS_PROXY": _LEER, "ALL_PROXY": _LEER,
         "NO_PROXY": "127.0.0.1,localhost,::1"}
_KIND |= {k.lower(): v for k, v in _KIND.items()}
_NODE = "--require=" + str(Path(__file__).with_name("netz_sperre.cjs"))


class NetzGesperrt(OSError):
    """OSError, damit der Code unter Test seinen gewöhnlichen Fehlerweg geht."""


def lokal(host) -> bool:
    if host in (None, "", b""):
        return True
    host = host.decode() if isinstance(host, bytes) else str(host)
    if host.lower().rstrip(".") == "localhost" or host in erlaubt:
        return True
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified


def _ist_ip(host) -> bool:
    try:
        ipaddress.ip_address((host.decode() if isinstance(host, bytes) else str(host)).split("%")[0])
        return True
    except ValueError:
        return False


def _merken(was: str) -> None:
    versuche.append(f"{was} [{threading.current_thread().name}]")


def _pruefen(sock, adresse, was: str) -> None:
    if sock.family in (socket.AF_INET, socket.AF_INET6) and not lokal(adresse[0]):
        _merken(f"{was} {adresse[0]}:{adresse[1]}")
        raise NetzGesperrt(f"Netz-Sperre der Tests: {adresse[0]}:{adresse[1]}")


def _nur_quelladresse(sock, adresse) -> bool:
    """UDP-connect zu einer Dokumentationsadresse: So fragt der Code das System nach der eigenen Adresse. Gesendet wird dabei nichts."""
    return sock.type == socket.SOCK_DGRAM and _ist_ip(adresse[0]) and any(
        ipaddress.ip_address(adresse[0]) in n for n in _DOKU if n.version == ipaddress.ip_address(adresse[0]).version)


def _connect(self, adresse):
    if self.family in (socket.AF_INET, socket.AF_INET6) and _nur_quelladresse(self, adresse):
        return _echt["connect"](self, adresse)
    _pruefen(self, adresse, "Verbindung")
    return _echt["connect"](self, adresse)


def _connect_ex(self, adresse):
    _pruefen(self, adresse, "Verbindung")
    return _echt["connect_ex"](self, adresse)


def _sendto(self, daten, *rest):
    _pruefen(self, rest[-1], "UDP")
    return _echt["sendto"](self, daten, *rest)


def _aufloesen(host, *a, **k):
    if not lokal(host) and not _ist_ip(host):              # eine Adresse aufzulösen erzeugt keinen Verkehr; die Verbindung prüft _connect
        if host not in NACHBARN:
            _merken(f"Namensauflösung {host}")
        raise socket.gaierror(socket.EAI_NONAME, f"Netz-Sperre der Tests: {host}")
    antwort = _getaddrinfo(host, *a, **k)
    if (host.decode() if isinstance(host, bytes) else host) in erlaubt:
        erlaubt.update(z[4][0] for z in antwort)
    return antwort


def _kind(self, *a, **k):
    env = dict(os.environ if k.get("env") is None else k["env"])
    env.update(_KIND)
    if _NODE not in env.get("NODE_OPTIONS", ""):
        env["NODE_OPTIONS"] = f"{env.get('NODE_OPTIONS', '')} {_NODE}".strip()
    k["env"] = env
    return _popen(self, *a, **k)


urlopen_echt = urllib.request.urlopen


def nebenabruf(anfrage, *a, **k):
    """Ersatz für urlopen: Was Seiten der Verwaltung nebenbei abfragen, gilt in jedem Test als nicht erreichbar.

    Alles reine Lesezugriffe ohne Anmeldung. Wer die Antwort prüft, ersetzt urlopen selbst."""
    url = anfrage if isinstance(anfrage, str) else anfrage.full_url
    if urllib.parse.urlsplit(url).hostname in NEBENABRUFE:
        raise urllib.error.URLError("in Tests nicht erreichbar")
    return urlopen_echt(anfrage, *a, **k)


def _browser_sperren() -> None:
    try:
        from playwright.async_api import BrowserType as A
        from playwright.sync_api import BrowserType as S
    except ImportError:
        return
    regeln = ["--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1 , EXCLUDE localhost"]
    if "NETZ_SPERRE_PROXY" in os.environ:                    # Messlauf: Der Mithörer sieht auch, was Seiten laden wollen
        regeln += [f"--proxy-server={_LEER}", "--proxy-bypass-list=127.0.0.1;localhost"]
    for klasse in (A, S):
        def launch(self, *a, _echt_launch=klasse.launch, **k):
            return _echt_launch(self, *a, **{**k, "args": [*(k.get("args") or []), *regeln]})
        klasse.launch = launch


def _windows_sperren() -> None:
    """Unter Windows verbindet asyncio über ConnectEx im System, an socket.connect vorbei."""
    try:
        from asyncio.windows_events import IocpProactor
    except ImportError:                                      # nur unter Windows vorhanden
        return
    echt = IocpProactor.connect

    def connect(self, conn, address):
        if not (conn.family in (socket.AF_INET, socket.AF_INET6) and _nur_quelladresse(conn, address)):
            _pruefen(conn, address, "Verbindung")
        return echt(self, conn, address)
    IocpProactor.connect = connect


def einrichten() -> None:
    # Die Arbeiter von xdist sind selbst Kindprozesse und erben den Proxy ins Leere. Bliebe er stehen, ginge jede HTTP-Anfrage an
    # 127.0.0.1:9 statt nach außen: gesperrt, aber unbemerkt. Ohne ihn sieht _connect das echte Ziel.
    for k in _KIND:
        os.environ.pop(k, None)
    socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto = _connect, _connect_ex, _sendto
    socket.getaddrinfo = _aufloesen
    _windows_sperren()
    subprocess.Popen.__init__ = _kind
    _browser_sperren()
