"""HTTP und HTTPS am selben Port der Weboberfläche.

Kunden-Klicktest M20 (03.12.2026): Nach dem Wechsel auf HTTPS lieferte die alte Adresse
`http://relay:8443/` nur ERR_EMPTY_RESPONSE — Lesezeichen wirkten wie ein ausgefallener Dienst.

Wie: uvicorn öffnet den Listener OHNE TLS; jede Verbindung beginnt bei `Weiche`. Das erste Byte
entscheidet — 0x16 ist der Anfang eines TLS-Handshakes (ClientHello). Dann übernimmt asyncios eigenes
`SSLProtocol` mit uvicorns Protokoll dahinter, genau wie `loop.create_server(ssl=…)` es täte; die schon
gelesenen Bytes werden ihm übergeben. Alles andere ist Klartext-HTTP und bekommt eine Weiterleitung auf
`https://<Host><Pfad>` (301) und wird geschlossen. Der TLS-Kontext bleibt dasselbe Objekt wie bisher —
das Nachladen erneuerter Zertifikate (main._webui_tls_nachladen) wirkt weiter.
"""
from __future__ import annotations

import asyncio
import logging
import re
from asyncio import sslproto

log = logging.getLogger(__name__)

TLS_HANDSHAKE = 0x16
_MAX_KOPF = 8192
_WARTEN_S = 30.0
_HOST = re.compile(r"^[A-Za-z0-9.\-]+(:\d{1,5})?$|^\[[0-9A-Fa-f:.]+\](:\d{1,5})?$")
_PFAD = re.compile(r"^/[\x21-\x7e]*$")


def weiterleitung(kopf: bytes, rueckfall_host: str) -> bytes:
    """Antwort auf eine Klartext-Anfrage: 301 auf dieselbe Adresse mit https://. Host und Pfad werden
    streng geprüft (kein Zeilenumbruch, keine Leerzeichen) — sonst Startseite des Rückfall-Hosts."""
    zeilen = kopf.split(b"\r\n")
    pfad, host = "/", ""
    try:
        teile = zeilen[0].decode("ascii").split(" ")
        if len(teile) == 3 and _PFAD.match(teile[1]):
            pfad = teile[1]
        for z in zeilen[1:]:
            name, _, wert = z.decode("ascii").partition(":")
            if name.strip().lower() == "host":
                host = wert.strip()
                break
    except UnicodeDecodeError:
        pass
    if not _HOST.match(host or ""):
        host, pfad = rueckfall_host, "/"
    ziel = f"https://{host}{pfad}"
    text = (f'<!doctype html><meta charset="utf-8"><title>Weiter mit HTTPS</title>'
            f'<p>Die Oberfläche läuft über HTTPS: <a href="{ziel}">{ziel}</a></p>').encode("utf-8")
    return (b"HTTP/1.1 301 Moved Permanently\r\n"
            + f"Location: {ziel}\r\n".encode("ascii")
            + b"Content-Type: text/html; charset=utf-8\r\n"
            + f"Content-Length: {len(text)}\r\n".encode("ascii")
            + b"Connection: close\r\n\r\n" + text)


class Weiche(asyncio.Protocol):
    """Erste Bytes ansehen, dann an TLS (uvicorn) übergeben oder auf https weiterleiten."""

    def __init__(self, fabrik, ssl_kontext, rueckfall_host: str):
        self._fabrik = fabrik
        self._ssl = ssl_kontext
        self._rueckfall = rueckfall_host
        self._puffer = b""
        self._transport = None
        self._uhr = None

    def connection_made(self, transport):
        self._transport = transport
        self._uhr = asyncio.get_running_loop().call_later(_WARTEN_S, transport.close)

    def connection_lost(self, exc):
        if self._uhr:
            self._uhr.cancel()

    def data_received(self, daten: bytes):
        self._puffer += daten
        if self._puffer[0] == TLS_HANDSHAKE:
            self._an_tls_uebergeben()
            return
        if b"\r\n\r\n" in self._puffer or len(self._puffer) > _MAX_KOPF:
            self._uhr.cancel()
            self._transport.write(weiterleitung(self._puffer.split(b"\r\n\r\n", 1)[0], self._rueckfall))
            self._transport.close()

    def _an_tls_uebergeben(self):
        self._uhr.cancel()
        loop = asyncio.get_running_loop()
        tls = sslproto.SSLProtocol(loop, self._fabrik(), self._ssl, None, server_side=True)
        self._transport.set_protocol(tls)
        tls.connection_made(self._transport)
        # Die schon gelesenen Bytes (ClientHello) so übergeben, wie die Ereignisschleife es täte.
        daten = self._puffer
        while daten:
            puffer = tls.get_buffer(len(daten))
            n = min(len(puffer), len(daten))
            puffer[:n] = daten[:n]
            tls.buffer_updated(n)
            daten = daten[n:]


def server_klasse(rueckfall_host: str):
    """uvicorn.Server, dessen TLS-Listener auch Klartext-HTTP annimmt und weiterleitet."""
    import uvicorn

    class _Server(uvicorn.Server):
        async def startup(self, sockets=None):
            loop = asyncio.get_running_loop()
            original = loop.create_server

            async def create_server(fabrik, *args, ssl=None, **kwargs):
                if ssl is None:
                    return await original(fabrik, *args, **kwargs)
                log.info("Weboberfläche: http:// am selben Port leitet auf https:// weiter")
                return await original(lambda: Weiche(fabrik, ssl, rueckfall_host), *args, **kwargs)

            loop.create_server = create_server
            try:
                await super().startup(sockets)
            finally:
                del loop.create_server
    return _Server
