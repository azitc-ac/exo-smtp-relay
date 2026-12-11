"""Der EINE Weg, eine Mail per smtplib an mehrere Empfänger zu übergeben.

`smtplib.SMTP.sendmail()` wirft nur, wenn ALLE Empfänger abgelehnt werden. Lehnt der Server
einzelne ab, kehrt es normal zurück und liefert ein Wörterbuch der Abgelehnten — die Mail geht an
die übrigen. Ein nackter Aufruf verwirft dieses Wörterbuch, und die abgelehnten Empfänger gehen
still verloren (ohne NDR, ohne Antwort an das Gerät).

`senden()` wertet den Rückgabewert aus und liefert IMMER ein Ergebnis je nicht angenommenem
Empfänger: {adresse(klein): (code, text)}. Auch wenn der Server alle ablehnt (smtplib wirft dann
`SMTPRecipientsRefused`; bei 421 steht darin nur ein Teil der Empfänger): Es gehen keine Daten
hinaus, und jeder Empfänger des Aufrufs steht im Ergebnis. Andere Fehler (Verbindung, Absender,
DATA) werfen weiter.

Erzwungen von `tests/test_empfaenger_bilanz.py`: kein nacktes `.sendmail(` außerhalb dieses Moduls.
"""
from __future__ import annotations

import logging
import smtplib

log = logging.getLogger(__name__)


def _eintrag(antwort) -> tuple[int, str]:
    code, text = antwort if isinstance(antwort, tuple) and len(antwort) == 2 else (0, str(antwort))
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    try:
        code = int(code or 0)
    except (TypeError, ValueError):
        code = 0
    return code, str(text)


def senden(smtp, von: str, empfaenger: list[str], inhalt: bytes) -> dict[str, tuple[int, str]]:
    """`smtp.sendmail()` mit ausgewertetem Rückgabewert → {adresse: (code, text)} der Abgelehnten."""
    try:
        roh = smtp.sendmail(von, empfaenger, inhalt) or {}
    except smtplib.SMTPRecipientsRefused as exc:
        roh = dict(exc.recipients or {})
        for r in empfaenger:                      # 421 mitten im Dialog: der Rest wurde nie gefragt
            roh.setdefault(r, (421, b"Verbindung vom Server beendet"))
    ergebnis = {str(a).strip().lower(): _eintrag(v) for a, v in roh.items()}
    if ergebnis:
        log.error("SMTP: %d von %d Empfängern nicht angenommen: %s", len(ergebnis), len(empfaenger),
                  "; ".join(f"{a} → {c} {t[:80]}" for a, (c, t) in ergebnis.items()))
    return ergebnis
