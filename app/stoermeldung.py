"""Störungen per Mail melden: dieselben Zustände, die auf jeder Seite als Band stehen.

Wer die Oberfläche nicht offen hat, erfährt sonst von einer Störung erst durch den fehlenden Scan. Der Zeitplaner ruft
`takt()` alle fünf Minuten auf. Eine Störung wird gemeldet, wenn sie ihre Wartezeit überdauert hat (ein einzelner
Aussetzer ist keine Nachricht wert), danach täglich erinnert, und am Ende kommt eine Entwarnung.

ZWEITER WEG: Ist gerade die Zustellung an Exchange gestört, kommt eine Meldung über denselben Weg nicht an. Deshalb lässt
sich ein eigener Mailserver eintragen (`STOERUNG_HOST` …). Er wird zuerst versucht, danach die normale Zustellung. Ohne ihn
bleibt nur die normale Zustellung, und die Oberfläche sagt das.

Was sich so nicht melden lässt: Steht der Rechner oder der Dienst still, sendet niemand. Dafür braucht es eine
Überwachung von außen (`/health`).
"""
from __future__ import annotations

import email.utils
import logging
import re
import smtplib
import threading
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import settings_store
import tls_vertrauen

log = logging.getLogger("relay.stoermeldung")

TAKT_S = 5 * 60
ERINNERUNG = timedelta(hours=24)
FRIST_TLS_TAGE = 7                     # bei automatischer Erneuerung erst dann: Vorher versucht das Relay es täglich selbst
# Wartezeit je Störung in Minuten. Abgeschaltet wird meist mit Absicht und nur kurz.
WARTEN_MIN = {"zustellung": 5, "adressen": 15, "relay-aus": 60}
TIMEOUT_S = 30
NEUER_VERSUCH = timedelta(minutes=30)   # nach einem gescheiterten Versand

_sperre = threading.Lock()


# ── Zustände ─────────────────────────────────────────────────────────────────

def relay_aus() -> bool:
    """Relay abgeschaltet? Dann wird jede Einlieferung abgewiesen. Vor Abschluss der Einrichtung ist das normal."""
    return bool(settings_store.get("SETUP_COMPLETE")) and not settings_store.get("SMTP_RELAY_ENABLED")


def adressen_fehlen() -> bool:
    """Keine Postfachadresse bekannt: Jede Einlieferung bekommt 451. `known_addresses()` fragt nie selbst ab."""
    if not settings_store.get("SETUP_COMPLETE"):
        return False
    import exo_mailboxes
    return not exo_mailboxes.known_addresses()


def _tls() -> tuple[str, str, str] | None:
    import erneuerung
    import tls_cert
    st = tls_cert.info()
    if not st.get("vorhanden") or st.get("fehler"):
        return None
    tage = int(st["tage_rest"])
    if tage < 0:
        return ("tls-abgelaufen", "TLS-Zertifikat abgelaufen",
                "Das TLS-Zertifikat ist abgelaufen. Geräte, die es prüfen, können nicht mehr senden. Erkennt Exchange das Relay "
                "am Zertifikat, scheitert auch die Zustellung.")
    if tage > int(settings_store.get("LE_RENEW_DAYS") or 14):
        return None
    if erneuerung.zustand(st)["automatisch"]:
        if tage > FRIST_TLS_TAGE:
            return None
        grund = "Das Relay konnte es bisher nicht selbst erneuern."
    else:
        grund = "Es wird nicht automatisch erneuert."
    return ("tls", "TLS-Zertifikat läuft ab",
            f"Das TLS-Zertifikat gilt noch {tage} Tag{'' if tage == 1 else 'e'}. {grund} Nach dem Ablauf können Geräte, die es "
            "prüfen, nicht mehr senden.")


def aktuelle() -> dict[str, dict]:
    """Was gerade gestört ist → {kennung: {titel, text, ort}}. Eine Prüfung, die selbst scheitert, verdeckt die anderen nicht."""
    offen: dict[str, dict] = {}

    def dazu(kennung: str, titel: str, text: str, ort: str) -> None:
        offen[kennung] = {"titel": titel, "text": text, "ort": ort}

    def zustellung() -> None:
        import mail_audit
        import smarthost
        n = mail_audit.zustellfehler_offen()
        if settings_store.get("SETUP_COMPLETE") and smarthost.modus() == "umstellung":
            dazu("zustellung", "Zustellung an Exchange gestört", smarthost.UMSTELLUNG_TEXT,
                 "Einstellungen → EXO-Anbindung → Zustellung an Exchange")
        elif n:
            dazu("zustellung", "Zustellung an Exchange gestört",
                 f"Seit der letzten erfolgreichen Zustellung hat das Relay {n} Mail{'' if n == 1 else 's'} nicht an Exchange Online "
                 "weitergeben können. Das Relay hat sie nicht angenommen, die Geräte sollen sie noch einmal senden. "
                 "Manche Geräte tun das nicht, dann fehlt der Scan.",
                 "Einstellungen → EXO-Anbindung → Zustellung an Exchange")

    def adressen() -> None:
        if adressen_fehlen():
            dazu("adressen", "Keine Postfachadressen bekannt",
                 "Das Relay kann Absender und Empfänger nicht prüfen und weist deshalb jede Mail vorläufig ab.",
                 "Einstellungen → EXO-Anbindung → Adressquelle")

    def aus() -> None:
        if relay_aus():
            dazu("relay-aus", "Relay abgeschaltet", "Das Relay ist ausgeschaltet und weist jede Mail ab, auch die eingetragener Geräte.",
                 "Einstellungen → Allgemein → Relay")

    def zertifikat() -> None:
        fund = _tls()
        if fund:
            dazu(*fund, "Einstellungen → Allgemein → TLS-Zertifikat")

    def platz() -> None:
        import speicher
        s = speicher.stand()
        if s["zustand"] == "fehler":
            dazu("speicher-voll", "Speicher fast voll", f"{s['text']}. Ist die Platte voll, kann das Relay nicht mehr arbeiten.",
                 "Einstellungen → Allgemein → Betrieb")
        elif s["zustand"] == "warnung":
            dazu("speicher", "Speicher wird knapp", f"{s['text']}. Protokolle und Sicherungen brauchen Platz.",
                 "Einstellungen → Allgemein → Betrieb")

    def sicherung() -> None:
        import relay_sicherung
        fund = relay_sicherung.stoerung()
        if fund:
            dazu("sicherung", *fund, relay_sicherung.ORT)

    for pruefung in (zustellung, adressen, aus, zertifikat, platz, sicherung):
        try:
            pruefung()
        except Exception as exc:                              # noqa: BLE001
            log.warning("Störungsmeldung: Prüfung %s gescheitert: %s", pruefung.__name__, exc)
    return offen


# ── Einstellungen ────────────────────────────────────────────────────────────

_ADRESSE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>.]+")
_HOST = re.compile(r"(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*")


def empfaenger() -> list[str]:
    return [a for a in (settings_store.get("STOERUNG_EMPFAENGER") or []) if a]


def zweiter_weg() -> bool:
    return bool((settings_store.get("STOERUNG_HOST") or "").strip())


def _ist_exchange(host: str) -> bool:
    """Derselbe Weg wie die normale Zustellung? Dann wäre der „zweite“ bei einer Störung genauso betroffen."""
    h = host.lower().rstrip(".")
    eigene = {str(settings_store.get(k) or "").strip().lower().rstrip(".") for k in ("EXO_SMARTHOST", "SUBMIT_HOST")} - {""}
    return h in eigene or h.endswith(".mail.protection.outlook.com") or h == "smtp.office365.com"


def speichern(daten: dict) -> None:
    """Angaben der Oberfläche prüfen und speichern; ValueError mit dem Satz für die Seite."""
    an = bool(daten.get("an"))
    ziele = [a.strip() for a in re.split(r"[,;\s]+", str(daten.get("empfaenger") or "")) if a.strip()]
    falsch = [a for a in ziele if not _ADRESSE.fullmatch(a)]
    if falsch:
        raise ValueError(f"Keine Mailadresse: {falsch[0][:80]}")
    if an and not ziele:
        raise ValueError("Trag mindestens eine Adresse ein, an die das Relay Störungen melden soll.")
    host = str(daten.get("host") or "").strip()
    benutzer = str(daten.get("benutzer") or "").strip()
    absender = str(daten.get("absender") or "").strip()
    if host and not _HOST.fullmatch(host):
        raise ValueError("Mailserver: nur der Name, ohne http:// und ohne Leerzeichen, zum Beispiel smtp.example.net")
    if host and _ist_exchange(host):
        raise ValueError("Das ist derselbe Weg wie die normale Zustellung. Bei einer Störung käme die Meldung darüber nicht an. "
                         "Trag einen Mailserver außerhalb deines Microsoft-365-Tenants ein oder lass das Feld leer.")
    port = str(daten.get("port") or 587).strip()
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("Port: eine Zahl von 1 bis 65535.")
    if absender and not _ADRESSE.fullmatch(absender):
        raise ValueError("Absender: eine Mailadresse, zum Beispiel relay@example.net")
    if any(c in benutzer for c in "\r\n"):
        raise ValueError("Das Login darf keinen Zeilenumbruch enthalten.")
    neu = {"STOERUNG_AN": an, "STOERUNG_EMPFAENGER": ziele, "STOERUNG_HOST": host, "STOERUNG_PORT": int(port),
           "STOERUNG_USER": benutzer, "STOERUNG_ABSENDER": absender}
    # Das Kennwort gehört zu Server und Benutzer: Ohne sie, oder wenn der Server wechselt, bleibt das alte nicht stehen.
    kennwort = str(daten.get("kennwort") or "")
    if kennwort and kennwort != settings_store.MASK:
        neu["STOERUNG_PW"] = kennwort
    elif not host or not benutzer or host != settings_store.get("STOERUNG_HOST"):
        neu["STOERUNG_PW"] = ""
    if host and benutzer and not (neu["STOERUNG_PW"] if "STOERUNG_PW" in neu else settings_store.get("STOERUNG_PW")):
        raise ValueError("Zum Login fehlt das Passwort des Mailservers.")
    if not an:
        neu["STOERUNG_STAND"] = {}                            # beim nächsten Einschalten von vorn
    settings_store.update(neu)


def stand() -> dict:
    """Für die Oberfläche: eingestellt, zweiter Weg, letzter Versand, Zustandszeile."""
    versuch = (settings_store.get("STOERUNG_STAND") or {}).get("versuch") or {}
    an, ziele = bool(settings_store.get("STOERUNG_AN")), empfaenger()
    if not an:
        zustand, text = "aus", "Ausgeschaltet. Störungen siehst du nur in der Oberfläche."
    elif versuch and not versuch.get("ok"):
        zustand = "fehler"
        text = f"Letzte Mail nicht gesendet ({settings_store.ortszeit(versuch.get('zeit'))}): {versuch.get('text')}"
    elif not zweiter_weg():
        zustand, text = "warnung", ("Eingeschaltet, ohne zweiten Weg. Ist die Zustellung an Exchange gestört, kommt auch die Meldung nicht an.")
    else:
        zustand, text = "ok", "Eingeschaltet."
        if versuch:
            text += f" Letzte Mail: {settings_store.ortszeit(versuch.get('zeit'))}, {versuch.get('text')}"
    return {"an": an, "empfaenger": ", ".join(ziele), "host": settings_store.get("STOERUNG_HOST") or "",
            "port": settings_store.get("STOERUNG_PORT") or 587, "benutzer": settings_store.get("STOERUNG_USER") or "",
            "hat_kennwort": bool(settings_store.get("STOERUNG_PW")), "absender": settings_store.get("STOERUNG_ABSENDER") or "",
            "zustand": zustand, "text": text, "zweiter_weg": zweiter_weg()}


# ── Versand ──────────────────────────────────────────────────────────────────

def _name() -> str:
    return " ".join(str(settings_store.get("GATEWAY_NAME") or "EXO SMTP Relay").split())


def _absender(ziele: list[str]) -> str:
    benutzer = (settings_store.get("STOERUNG_USER") or "").strip()
    return ((settings_store.get("STOERUNG_ABSENDER") or "").strip()
            or (benutzer if _ADRESSE.fullmatch(benutzer) else "") or ziele[0])


def _nachricht(betreff: str, text: str, ziele: list[str]) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = email.utils.formataddr((_name(), _absender(ziele)))
    msg["To"] = ", ".join(ziele)
    msg["Subject"] = betreff
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=(settings_store.get("PUBLIC_HOSTNAME") or "exo-smtp-relay").strip())
    msg["Auto-Submitted"] = "auto-generated"                  # keine Abwesenheitsantwort auf die Meldung
    msg.set_content(text)
    return msg


def _ueber_zweiten_weg(msg: EmailMessage, ziele: list[str]) -> None:
    import smarthost
    import smtp_senden
    host, port = settings_store.get("STOERUNG_HOST").strip(), int(settings_store.get("STOERUNG_PORT") or 587)
    benutzer = (settings_store.get("STOERUNG_USER") or "").strip()
    ctx = tls_vertrauen.client_kontext()
    with smarthost.verbinden(host, port, TIMEOUT_S, tls=ctx if port == 465 else None) as smtp:
        smtp.ehlo()
        if port != 465:
            if smtp.has_extn("starttls"):
                smtp.starttls(context=ctx)
                smtp.ehlo()
            elif benutzer:
                raise RuntimeError("Der Mailserver bietet keine Verschlüsselung (STARTTLS) an. Das Passwort wurde nicht gesendet.")
        if benutzer:
            smtp.login(benutzer, settings_store.get("STOERUNG_PW") or "")
        _alle_angenommen(smtp_senden.senden(smtp, _absender(ziele), ziele, msg.as_bytes(policy=msg.policy.clone(linesep="\r\n"))), ziele)


def _ueber_exchange(msg: EmailMessage, ziele: list[str]) -> None:
    import smarthost
    ergebnis = smarthost.send(_absender(ziele), ziele, msg.as_bytes(policy=msg.policy.clone(linesep="\r\n")))
    _alle_angenommen(ergebnis.get("abgelehnt") or {}, ziele)


def _alle_angenommen(abgelehnt: dict, ziele: list[str]) -> None:
    """Nur wenn KEINER angenommen wurde, gilt der Weg als gescheitert; einzelne Ablehnungen stehen im Protokoll."""
    if len(abgelehnt) >= len(ziele):
        code, text = next(iter(abgelehnt.values()))
        raise RuntimeError(f"Empfänger abgelehnt: {code} {text}")


def _fehlertext(exc: Exception, wohin: str = "") -> str:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "Anmeldung abgelehnt. Prüfe Login und Passwort."
    import netzfehler
    return " ".join(str(netzfehler.text(exc, wohin)).split())[:300]


def _wege() -> list[tuple[str, object, str]]:
    zweiter = [("über den zweiten Weg", _ueber_zweiten_weg, f"Der Mailserver {settings_store.get('STOERUNG_HOST')}")] if zweiter_weg() else []
    return zweiter + [("über Exchange", _ueber_exchange, "Exchange Online")]


def senden(betreff: str, text: str) -> tuple[bool, str]:
    """Zuerst der zweite Weg, dann die normale Zustellung. → (gesendet, was geschah)"""
    ziele = empfaenger()
    if not ziele:
        return False, "Kein Empfänger eingetragen."
    fehler = []
    for name, weg, wohin in _wege():
        try:
            weg(_nachricht(betreff, text, ziele), ziele)
            return True, f"gesendet {name}" + (f" (vorher gescheitert: {'; '.join(fehler)})" if fehler else "")
        except Exception as exc:                              # noqa: BLE001
            fehler.append(f"{name}: {_fehlertext(exc, wohin)}")
            log.warning("Störungsmeldung %s nicht gesendet: %s", name, exc)
    return False, "; ".join(fehler)


def probe() -> dict:
    """Testmeldung über JEDEN eingerichteten Weg einzeln: Ein kaputter zweiter Weg fiele sonst erst bei einer Störung auf."""
    ziele = empfaenger()
    if not ziele:
        return {"ok": False, "text": "Trag zuerst eine Adresse ein und speichere sie."}
    teile, gut = [], True
    for name, weg, wohin in _wege():
        try:
            weg(_nachricht(f"Testmeldung {name}: {_name()}",
                           f"Das ist ein Test, es liegt keine Störung vor.\n\nDiese Mail hat das Relay {name} geschickt. "
                           "Kommt sie an, erreichen dich auch Störungsmeldungen auf diesem Weg.\n", ziele), ziele)
            teile.append(f"{name} gesendet")
        except Exception as exc:                              # noqa: BLE001
            gut = False
            teile.append(f"{name} gescheitert: {_fehlertext(exc, wohin)}")
    ergebnis = ". ".join(t[0].upper() + t[1:] for t in teile).rstrip(".") + "."
    if gut:
        ergebnis += " Sieh nach, ob " + ("die Mail" if len(teile) == 1 else "beide Mails") + " angekommen " + ("ist." if len(teile) == 1 else "sind.")
    return {"ok": gut, "text": ergebnis}


# ── Takt ─────────────────────────────────────────────────────────────────────

def _wieder_gut(kennung: str) -> bool:
    """Ist die Störung belegt vorbei? Zustellfehler zählen nur 24 Stunden zurück; dass keiner mehr gezählt wird, heißt
    noch nicht, dass wieder etwas durchging. Erst eine gelungene Zustellung ist ein Beleg."""
    if kennung != "zustellung":
        return True
    import mail_audit
    letzte = mail_audit.letzte_uebergabe()
    return bool(letzte) and letzte.get("action") == "relay"


def _text(neu: list[dict], weiter: list[dict], vorbei: list[dict]) -> tuple[str, str]:
    name = _name()
    if neu or weiter:
        haupt = (neu or weiter)
        betreff = ("Störung: " if neu else "Störung besteht weiter: ") + haupt[0]["titel"]
        if len(neu) + len(weiter) > 1:
            betreff += f" (und {len(neu) + len(weiter) - 1} weitere)"
    else:
        betreff = "Behoben: " + ", ".join(v["titel"] for v in vorbei)
    teile = []
    for s in neu + weiter:
        teile.append(f"{s['titel']}\nSeit {settings_store.ortszeit(s['seit'])}\n{s['text']}\nHier siehst du nach: {s['ort']}")
    if vorbei:
        teile.append("Behoben:\n" + "\n".join(f"- {v['titel']} (seit {settings_store.ortszeit(v['seit'])})" for v in vorbei))
    host = (settings_store.get("PUBLIC_HOSTNAME") or "").strip()
    schluss = f"-- \nGesendet vom Relay „{name}“" + (f" auf {host}" if host else "") + "."
    if neu or weiter:
        schluss += " Solange die Störung besteht, erinnert es dich einmal am Tag und meldet, wenn sie behoben ist."
    schluss += "\nEinstellen: Einstellungen → Allgemein → Störungen per Mail melden"
    return f"{betreff} – {name}", "\n\n".join(teile) + "\n\n" + schluss + "\n"


def takt(jetzt: datetime | None = None) -> str:
    """Ein Durchgang. → was geschah: "aus", "nichts", "gesendet" oder "gescheitert"."""
    if not settings_store.get("STOERUNG_AN") or not empfaenger():
        return "aus"
    jetzt = jetzt or datetime.now(timezone.utc)
    with _sperre:
        alt = settings_store.get("STOERUNG_STAND") or {}
        bekannt = {k: dict(v) for k, v in (alt.get("offen") or {}).items()}
        offen = aktuelle()
        neu, weiter, vorbei = [], [], []
        for k, s in offen.items():
            e = bekannt.setdefault(k, {"seit": jetzt.isoformat(), "gemeldet": ""})
            e.update(s)
            if e["gemeldet"]:
                if jetzt - datetime.fromisoformat(e["gemeldet"]) >= ERINNERUNG:
                    weiter.append(e)
            elif jetzt - datetime.fromisoformat(e["seit"]) >= timedelta(minutes=WARTEN_MIN.get(k, 0)):
                neu.append(e)
        for k in [k for k in bekannt if k not in offen]:
            if not bekannt[k]["gemeldet"]:
                del bekannt[k]                                # von selbst vorbei, bevor es jemand erfahren musste
            elif _wieder_gut(k):
                vorbei.append(bekannt[k])
        # Aus „knapp“ wurde „voll“ (oder umgekehrt), aus „läuft ab“ wurde „abgelaufen“: dieselbe Sache, keine Entwarnung.
        stufen = [{"speicher", "speicher-voll"}, {"tls", "tls-abgelaufen"}]
        abgeloest = {k for paar in stufen if paar & set(offen) for k in paar - set(offen)}
        vorbei = [v for v in vorbei if not any(bekannt.get(k) is v for k in abgeloest)]
        ergebnis, versuch = "nichts", alt.get("versuch") or {}
        pause = bool(versuch) and not versuch.get("ok") and jetzt - datetime.fromisoformat(versuch["zeit"]) < NEUER_VERSUCH
        if (neu or weiter or vorbei) and not pause:
            ok, was = senden(*_text(neu, weiter, vorbei))
            versuch = {"zeit": jetzt.isoformat(), "ok": ok, "text": was}
            ergebnis = "gesendet" if ok else "gescheitert"
            if ok:
                log.info("Störungsmeldung %s: %s", was, ", ".join(e["titel"] for e in neu + weiter + vorbei))
                for e in neu + weiter:
                    e["gemeldet"] = jetzt.isoformat()
                bekannt = {k: e for k, e in bekannt.items() if not any(e is v for v in vorbei)}
        bekannt = {k: e for k, e in bekannt.items() if k not in abgeloest}
        stand_neu = {"offen": bekannt, "versuch": versuch}
        # Inzwischen ausgeschaltet: Der geleerte Stand bleibt leer.
        if stand_neu != alt and settings_store.get("STOERUNG_AN"):
            settings_store.update({"STOERUNG_STAND": stand_neu})
        return ergebnis
