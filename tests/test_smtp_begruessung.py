"""Kunden-Klicktest M21 (03.12.2026): „220 relay … Python SMTP 1.4.6“ verriet Software und Fassung."""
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
    ctrl = main._LenientController(_H(), hostname="127.0.0.1", port=port)
    ctrl.start()
    try:
        c = smtplib.SMTP()
        code, gruss = c.connect("127.0.0.1", port)
        c.quit()
    finally:
        ctrl.stop()
    text = gruss.decode()
    assert code == 220 and text.endswith("ESMTP") and "Python" not in text and "1." not in text, text
