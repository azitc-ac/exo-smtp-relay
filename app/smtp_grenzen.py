"""Obergrenzen am SMTP-Listener und Abweisen von Steuerzeichen in Adressen.

Gespiegelt in EXO Signature Gateway und EXO SMTP Relay. `SmtpGrenzen` steht in der Klassenliste vor `aiosmtpd.SMTP`;
die erbende Klasse ruft in `connection_made` zuerst `verbindung_abgelehnt`, in `connection_lost` zuerst
`verbindung_beendet` und in `smtp_MAIL` zuerst `steuerzeichen_abgewiesen`.

Abgelehnt wird immer VORLÄUFIG (421, 452): Der Absender versucht es erneut. Bei zu vielen Empfängern nimmt er die
angenommenen und schickt den Rest in einem weiteren Durchgang (RFC 5321, 4.5.3.1.10), es geht also nichts verloren.
0 schaltet eine Grenze ab. Neue Werte gelten ab der nächsten Verbindung bzw. Mail.
"""
from __future__ import annotations

import logging
import threading
import time
import unicodedata

from aiosmtpd.smtp import syntax

import settings_store

log = logging.getLogger("smtp_grenzen")

EMPFAENGER, VERBINDUNGEN, JE_ADRESSE = "SMTP_MAX_EMPFAENGER", "SMTP_MAX_VERBINDUNGEN", "SMTP_MAX_JE_ADRESSE"
# Schlüssel → (Vorgabe, kleinster Wert über 0, größter Wert, Bezeichnung). 100 Empfänger muss jeder Server annehmen
# (RFC 5321, 4.5.3.1.8).
WERTE = {EMPFAENGER: (1000, 100, 50_000, "Empfänger je Mail"),
         VERBINDUNGEN: (500, 20, 10_000, "Gleichzeitige Verbindungen"),
         JE_ADRESSE: (100, 5, 10_000, "Verbindungen je Adresse")}
MELDE_ABSTAND_S = 60

_lock = threading.Lock()            # Port 25 und 587 laufen in getrennten Fäden
_offen: dict[str, int] = {}
_gemeldet: dict[str, float] = {}


def grenze(schluessel: str) -> int:
    wert = {EMPFAENGER: settings_store.get("SMTP_MAX_EMPFAENGER"), VERBINDUNGEN: settings_store.get("SMTP_MAX_VERBINDUNGEN"),
            JE_ADRESSE: settings_store.get("SMTP_MAX_JE_ADRESSE")}[schluessel]
    return wert if isinstance(wert, int) and not isinstance(wert, bool) and wert >= 0 else WERTE[schluessel][0]


def pruefen(clean: dict) -> None:
    """Werte aus der Oberfläche prüfen und als Zahl ablegen; ValueError mit Text für den Administrator."""
    for k, (_vorgabe, von, bis, name) in WERTE.items():
        if k not in clean:
            continue
        try:
            zahl = int(str(clean[k]).strip())
        except ValueError:
            zahl = -1
        if zahl != 0 and not von <= zahl <= bis:
            raise ValueError(f"{name}: eine Zahl von {von} bis {bis}, oder 0 für keine Grenze")
        clean[k] = zahl


def hat_steuerzeichen(text: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in text)


def _melden(art: str, adresse: str, text: str) -> None:
    """Höchstens eine Zeile je Minute und Adresse: Wer die Grenze sprengt, soll nicht auch das Protokoll füllen."""
    jetzt = time.monotonic()
    with _lock:
        for k in [k for k, t in _gemeldet.items() if jetzt - t > MELDE_ABSTAND_S]:
            del _gemeldet[k]
        neu = f"{art}|{adresse}" not in _gemeldet
        _gemeldet.setdefault(f"{art}|{adresse}", jetzt)
    if neu:
        log.warning("%s", text)


def _ohne_adressgrenze(ip: str) -> bool:
    """Hinter Firewall oder vorgelagertem Gateway kommen viele Absender unter einer Adresse an."""
    import smtp_proxy
    import smtp_relay
    return smtp_proxy.ist_proxy(ip) or smtp_relay.ist_vorgelagertes_gateway(ip)


class SmtpGrenzen:
    _gezaehlt_als: str | None = None
    _abgelehnt = False

    def grenze_erreicht(self, art: str) -> None:
        """Zum Überschreiben: zählen. art = "verbindung" oder "empfaenger"."""

    def verbindung_abgelehnt(self, transport) -> bool:
        """True: Die Verbindung ist mit 421 geschlossen. Nur beim ersten Aufruf je Verbindung, nicht nach STARTTLS."""
        ip = str((transport.get_extra_info("peername") or ("",))[0])
        try:
            je_adresse = 0 if _ohne_adressgrenze(ip) else grenze(JE_ADRESSE)
        except Exception as exc:         # noqa: BLE001
            log.warning("SMTP-Grenzen: Einordnung von %s fehlgeschlagen: %s", ip, exc)
            je_adresse = 0
        gesamt = grenze(VERBINDUNGEN)
        with _lock:
            zuviel = bool((gesamt and sum(_offen.values()) >= gesamt)
                          or (je_adresse and _offen.get(ip, 0) >= je_adresse))
            if not zuviel:
                _offen[ip] = _offen.get(ip, 0) + 1
                self._gezaehlt_als = ip
        if not zuviel:
            return False
        self._abgelehnt = True
        self.grenze_erreicht("verbindung")
        _melden("verbindung", ip, f"SMTP: Verbindung von {ip} vorläufig abgelehnt, Obergrenze erreicht "
                                  f"({gesamt or 'keine'} insgesamt, {je_adresse or 'keine'} je Adresse)")
        transport.write(b"421 4.7.0 Too many connections, try again later\r\n")
        transport.close()
        return True

    def verbindung_beendet(self) -> bool:
        """Zählt die Verbindung aus. True: Sie war abgelehnt, für aiosmtpd gibt es nichts aufzuräumen."""
        ip, self._gezaehlt_als = self._gezaehlt_als, None
        if ip is not None:
            with _lock:
                rest = _offen.get(ip, 0) - 1
                if rest > 0:
                    _offen[ip] = rest
                else:
                    _offen.pop(ip, None)
        return self._abgelehnt

    async def steuerzeichen_abgewiesen(self, arg) -> bool:
        if arg is None or not hat_steuerzeichen(arg):
            return False
        await self.push("553 5.1.3 Error: malformed address")
        return True

    @syntax('RCPT TO: <address>', extended=' [SP <mail-parameters>]')
    async def smtp_RCPT(self, arg):
        if await self.steuerzeichen_abgewiesen(arg):
            return
        hoechstens = grenze(EMPFAENGER)
        if hoechstens and self.envelope is not None and len(self.envelope.rcpt_tos) >= hoechstens:
            self.grenze_erreicht("empfaenger")
            ip = str((getattr(self.session, "peer", None) or ("?",))[0])
            _melden("empfaenger", ip, f"SMTP: Mail von {ip} mit mehr als {hoechstens} Empfängern; die übrigen "
                                      "vorläufig abgelehnt, der Absender schickt sie getrennt")
            await self.push("452 4.5.3 Too many recipients")
            return
        await super().smtp_RCPT(arg)
