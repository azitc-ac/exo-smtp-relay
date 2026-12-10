"""Die SMTP-Begrüßung verrät weder Software noch Fassung (nicht „220 relay … Python SMTP 1.4.6“)."""
import smtplib
import socket

import main


def test_begruessung_ist_neutral():
    class _H:
        async def handle_DATA(self, server, session, envelope):
            return "250 OK"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    ctrl = main._LenientController(_H(), hostname="127.0.0.1", server_hostname="localhost", port=port)
    ctrl.start()
    try:
        c = smtplib.SMTP()
        code, gruss = c.connect("127.0.0.1", port)
        c.quit()
    finally:
        ctrl.stop()
    # „<hostname> ESMTP“ — nur der Teil NACH dem Hostnamen zählt (CI-Runner heißen z. B. ip-10-0-134-101…).
    _name, _, rest = gruss.decode().partition(" ")
    assert code == 220 and rest == "ESMTP", gruss
