"""Das Zeitlimit je Test (conftest._zeitlimit_je_test) bricht einen hängenden Test wirklich ab —
auch einen, der in einem blockierenden Aufruf steckt wie der Browsertest am Live-Stream (03.12.2026)."""
import signal
import socket
import time

import pytest


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="Windows: kein SIGALRM, dort greift das Laufzeitlimit")
@pytest.mark.zeitlimit(1)
def test_zeitlimit_bricht_blockierenden_aufruf_ab():
    a, b = socket.socketpair()                 # recv() auf einer Verbindung, die nie etwas liefert
    a.settimeout(3)                            # Sicherung: ohne Zeitlimit rot (falsche Meldung) statt ewig hängen
    start = time.monotonic()
    try:
        with pytest.raises(TimeoutError, match="der Test hängt"):
            a.recv(1)
    finally:
        a.close()
        b.close()
    assert time.monotonic() - start < 5
