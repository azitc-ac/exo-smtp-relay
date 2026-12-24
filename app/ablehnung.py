"""Endgültig abgelehnte Empfänger: Audit je Empfänger und genau ein Unzustellbarkeitsbericht je Mail
(RFC 5321 §6.1: Nach „250“ auf DATA trägt das Relay die Verantwortung; Bericht als multipart/report,
RFC 3464).

Auflagen: nur bei 5xx; nie bei leerem Absender (`MAIL FROM:<>`) und nie auf automatisch erzeugte Post
(Auto-Submitted ≠ no); nur an die geprüfte Absenderdomäne des Tenants (sonst nur Audit und Zähler —
ein Bericht an eine fremde Adresse wäre Backscatter).
"""
from __future__ import annotations

import email
import email.policy
import email.utils
import logging
import re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.message import Message

import bilanz
import mail_audit

log = logging.getLogger(__name__)


def audit(absender: str, abgelehnt: dict, inhalt: bytes, quelle: str = "") -> None:
    kopf = email.message_from_bytes(inhalt[:65536])
    betreff = str(kopf.get("Subject") or "")[:200]
    mid = str(kopf.get("Message-ID") or "").strip()
    for adresse, (code, text) in abgelehnt.items():
        try:
            mail_audit.log_event(sender=absender, recipients=[adresse], subject=betreff, message_id=mid,
                                 action="empfaenger_abgewiesen", size_bytes=len(inhalt),
                                 error=f"{code} {text}"[:300], quelle=quelle)
        except Exception as exc:                                    # noqa: BLE001
            log.error("Audit für abgewiesenen Empfänger %s fehlgeschlagen: %s", adresse, exc)


def ndr_zulaessig(absender: str, inhalt: bytes) -> tuple[bool, str]:
    """Darf an diesen Absender ein Bericht gehen? → (ja, Grund bei nein)."""
    absender = (absender or "").strip()
    if not absender or absender == "<>":
        return False, "leerer Absender"
    kopf = email.message_from_bytes(inhalt[:65536])
    if str(kopf.get("Auto-Submitted") or "no").strip().lower() not in ("", "no"):
        return False, "automatisch erzeugte Post"
    domain = absender.rsplit("@", 1)[-1].lower() if "@" in absender else ""
    import smtp_relay
    if not domain or domain not in smtp_relay._eigene_domaenen():
        return False, f"Absenderdomäne {domain or '(leer)'} gehört nicht zum Tenant"
    return True, ""


def ndr_bauen(absender: str, abgelehnt: dict, inhalt: bytes, hostname: str = "relay") -> bytes:
    """Der Bericht: Text für Menschen, `message/delivery-status`, Kopf der Originalmail."""
    domain = absender.rsplit("@", 1)[-1]
    kopf_teil = inhalt.split(b"\r\n\r\n", 1)[0].split(b"\n\n", 1)[0]
    msg = MIMEMultipart("report", report_type="delivery-status")
    msg["From"] = f"Mail Delivery System <MAILER-DAEMON@{domain}>"
    msg["To"] = absender
    msg["Subject"] = "Undelivered Mail Returned to Sender"
    msg["Auto-Submitted"] = "auto-replied"
    msg["Date"] = email.utils.formatdate(localtime=False, usegmt=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=domain)
    zeilen = "\n".join(f"  {a}: {c} {t}" for a, (c, t) in abgelehnt.items())
    msg.attach(MIMEText("Die Nachricht konnte an folgende Empfänger nicht zugestellt werden "
                        "(sie wurde an alle übrigen Empfänger zugestellt):\n\n" + zeilen + "\n", "plain", "utf-8"))
    status = Message()
    status.add_header("Reporting-MTA", f"dns; {hostname}")
    teile = [status.as_string()]
    for a, (c, t) in abgelehnt.items():
        e = Message()
        e.add_header("Final-Recipient", f"rfc822; {a}")
        e.add_header("Action", "failed")
        e.add_header("Status", _status(c, t))
        e.add_header("Diagnostic-Code", f"smtp; {c} {t}"[:300].replace("\n", " "))
        teile.append(e.as_string())
    ds = Message()
    ds.set_type("message/delivery-status")
    ds.set_payload([_teil(t) for t in teile])
    msg.attach(ds)
    orig = Message()
    orig.set_type("text/rfc822-headers")
    # Alte Geräte schreiben Umlaute roh in den Betreff. Im Bericht steht dafür „?“: Kopfzeilen sind ASCII.
    kopf = kopf_teil.decode("ascii", "replace").replace("\ufffd", "?")
    orig.set_payload("\n".join(z[:900] for z in kopf.splitlines()) + "\n")
    msg.attach(orig)
    # CRLF: Mit bloßem LF ist der Bericht für den empfangenden Server EINE überlange Zeile.
    return msg.as_bytes(policy=email.policy.SMTP)


def _status(code: int, text: str) -> str:
    """Erweiterter Statuscode für den Bericht: der des Servers („5.1.1 …“), sonst aus der Klasse des Codes."""
    m = re.match(r"\s*([245]\.\d{1,3}\.\d{1,3})\b", text or "")
    if m:
        return m.group(1)
    return f"{str(code)[0]}.0.0" if code else "5.0.0"


def _teil(text: str) -> Message:
    m = email.message_from_string(text)
    return m


def behandeln(absender: str, abgelehnt: dict, inhalt: bytes, senden, quelle: str = "") -> str:
    """Audit je Empfänger, Zähler, höchstens EIN Bericht. `senden(bytes_bericht, empfaenger)` stellt zu.
    → "ndr" (Bericht gesendet) | "unterdrueckt" (kein Bericht, Grund im Log) | "fehler" (Zustellung scheiterte)."""
    if not abgelehnt:
        return "unterdrueckt"
    audit(absender, abgelehnt, inhalt, quelle)
    bilanz.zaehlen("abgewiesen", len(abgelehnt))
    ok, grund = ndr_zulaessig(absender, inhalt)
    if not ok:
        log.warning("Empfänger abgewiesen (%s), kein Bericht: %s", ", ".join(abgelehnt), grund)
        bilanz.zaehlen("ndr_unterdrueckt")
        return "unterdrueckt"
    try:
        senden(ndr_bauen(absender, abgelehnt, inhalt), absender)
    except Exception as exc:                                        # noqa: BLE001
        log.error("Bericht über abgewiesene Empfänger an %s fehlgeschlagen: %s", absender, exc)
        bilanz.zaehlen("ndr_gescheitert")
        return "fehler"
    bilanz.zaehlen("ndr")
    return "ndr"
