"""Netzfehler in Worten: was los ist und wo man nachsieht, der ursprüngliche Text steht dahinter."""
from __future__ import annotations

import errno
import socket
import ssl


def text(exc: BaseException, wohin: str = "") -> str:
    """`wohin`: das Ziel für den Satz, etwa „Der Mailserver smtp.example.com“. Unbekannte Fehler bleiben, wie sie sind."""
    ziel = wohin or "Das Ziel"
    kette, e = [], exc
    while e is not None and len(kette) < 6:              # httpx und smtplib verpacken den eigentlichen Fehler
        kette.append(e)
        e = e.__cause__ or e.__context__
    satz = ""
    for e in kette:
        nr = getattr(e, "errno", None)
        if isinstance(e, socket.gaierror):
            satz = f"{ziel} wurde nicht gefunden. Prüfe den Namen und das DNS dieses Servers."
        elif isinstance(e, ssl.SSLCertVerificationError):
            satz = f"{ziel} zeigt ein Zertifikat, dem das Gateway nicht vertraut."
        elif isinstance(e, ConnectionRefusedError) or nr == errno.ECONNREFUSED:
            satz = f"{ziel} nimmt keine Verbindung an. Läuft der Dienst dort, und ist der Port richtig?"
        elif isinstance(e, TimeoutError) or nr in (errno.ETIMEDOUT, errno.EHOSTUNREACH, errno.ENETUNREACH):
            satz = f"{ziel} antwortet nicht. Meist blockiert eine Firewall die Verbindung."
        if satz:
            break
    roh = str(exc).strip()
    return f"{satz} ({roh})" if satz and roh else satz or roh or type(exc).__name__
