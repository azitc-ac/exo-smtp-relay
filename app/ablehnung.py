"""Endgültig abgelehnte Empfänger: Audit je Empfänger und genau ein Unzustellbarkeitsbericht je Mail
(RFC 5321 §6.1: Nach „250“ auf DATA trägt das Relay die Verantwortung; Bericht als multipart/report,
RFC 3464).

Auflagen: nur bei 5xx; nie bei leerem Absender (`MAIL FROM:<>`) und nie auf automatisch erzeugte Post
(Auto-Submitted ≠ no); nur an die geprüfte Absenderdomäne des Tenants (sonst nur Audit und Zähler —
ein Bericht an eine fremde Adresse wäre Backscatter).
"""
from __future__ import annotations

import email
import email.header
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
    betreff = _betreff(inhalt)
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


def in_worten(code: int, text: str) -> str:
    """Was die Ablehnung für den Absender heißt. Der genaue Text steht darunter für die IT."""
    m = re.search(r"\b5\.(\d+)\.(\d+)", text or "")
    k = (m.group(1), m.group(2)) if m else ("", "")
    if k in (("1", "0"), ("1", "1"), ("1", "6"), ("1", "10"), ("4", "1")) or "user unknown" in (text or "").lower():
        return "Diese Adresse gibt es dort nicht."
    if k == ("2", "2"):
        return "Das Postfach ist voll."
    if k in (("2", "3"), ("3", "4")):
        return "Die Mail ist zu groß."
    if k == ("2", "1"):
        return "Das Postfach nimmt keine Mails an."
    if k[0] == "7":
        return "Der Mailserver dort lässt diese Mail nicht zu."
    return "Der Mailserver dort hat die Mail abgelehnt."


_RAT = {
    "Diese Adresse gibt es dort nicht.": "Prüfe die Adresse auf Tippfehler und sende die Mail noch einmal, nur an diese Adresse. Stimmt die Adresse, gib "
                                         "diese Meldung an deine IT weiter.",
    "Das Postfach ist voll.": "Versuch es später noch einmal oder erreiche die Person auf anderem Weg.",
    "Die Mail ist zu groß.": "Schick die Anhänge kleiner oder auf mehrere Mails verteilt.",
}


def rat(abgelehnt: dict) -> list[str]:
    """Was der Absender tun kann, je Grund ein Satz, bei mehreren Gründen mit dem Grund davor."""
    gruende = list(dict.fromkeys(in_worten(c, t) for c, t in abgelehnt.values()))
    saetze = [(g, _RAT.get(g, "Gib diese Meldung an deine IT weiter.")) for g in gruende]
    return [s for _g, s in saetze] if len(saetze) == 1 else [f"{g} {s}" for g, s in saetze]


def _betreff(inhalt: bytes) -> str:
    """Betreff der Originalmail, lesbar und einzeilig, auch bei rohen Umlauten alter Geräte."""
    try:
        import handler
        text = handler.betreff_lesbar(email.message_from_bytes(inhalt[:65536]))
    except Exception:                                               # noqa: BLE001 — unlesbarer Betreff, der Bericht geht trotzdem
        return ""
    return " ".join(text.replace("\ufffd", "?").split())[:150]


def ndr_bauen(absender: str, abgelehnt: dict, inhalt: bytes, hostname: str = "relay") -> bytes:
    """Der Bericht: Text für Menschen, `message/delivery-status`, Kopf der Originalmail."""
    domain = absender.rsplit("@", 1)[-1]
    kopf_teil = inhalt.split(b"\r\n\r\n", 1)[0].split(b"\n\n", 1)[0]
    msg = MIMEMultipart("report", report_type="delivery-status")
    betreff = _betreff(inhalt)
    msg["From"] = f"Mail-Relay <MAILER-DAEMON@{domain}>"
    msg["To"] = absender
    msg["Subject"] = email.header.Header("Nicht angekommen: " + (betreff or "Mail ohne Betreff"), "utf-8").encode()
    msg["Auto-Submitted"] = "auto-replied"
    msg["Date"] = email.utils.formatdate(localtime=False, usegmt=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=domain)
    # Ob die übrigen sie schon haben, steht hier nicht: Sind welche nur vorläufig abgelehnt, versucht es das Gerät noch.
    msg.attach(MIMEText(
        f"Deine Mail „{betreff or 'ohne Betreff'}“ ist bei diesen Empfängern NICHT angekommen:\n\n"
        + "\n".join(f"  - {a}: {in_worten(c, t)}" for a, (c, t) in abgelehnt.items())
        + "\n\nDiese Meldung gilt nur für die oben genannten Empfänger.\n\nDas kannst du tun: " + "\n".join(rat(abgelehnt))
        + "\n\n\nFür die IT:\n"
        + "\n".join(f"  {a}: {c} {' '.join(str(t).split())[:300]}" for a, (c, t) in abgelehnt.items()) + "\n", "plain", "utf-8"))
    status = Message()
    status.add_header("Reporting-MTA", f"dns; {hostname}")
    teile = [status.as_string()]
    for a, (c, t) in abgelehnt.items():
        e = Message()
        e.add_header("Final-Recipient", f"rfc822; {a}")
        e.add_header("Action", "failed")
        e.add_header("Status", _status(c, t))
        # Der Text kommt vom fremden Server: auf eine Zeile bringen, auch einzelne CR und andere Steuerzeichen.
        e.add_header("Diagnostic-Code", "smtp; " + " ".join(re.sub(r"[\x00-\x20\x7f]+", " ", f"{c} {t}").split())[:290])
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
        import settings_store
        name = str(settings_store.get("PUBLIC_HOSTNAME") or "").strip() or "relay"
        senden(ndr_bauen(absender, abgelehnt, inhalt, name), absender)
    except Exception as exc:                                        # noqa: BLE001
        log.error("Bericht über abgewiesene Empfänger an %s fehlgeschlagen: %s", absender, exc)
        bilanz.zaehlen("ndr_gescheitert")
        return "fehler"
    bilanz.zaehlen("ndr")
    return "ndr"
