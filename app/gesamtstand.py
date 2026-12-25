"""Die Gesamtzeile der Übersicht: Wird Post angenommen UND zugestellt?

„In Ordnung“ gibt es nur mit Beleg: Der Eingang bedient, `annahme.stand()` meldet volle Annahme, die jüngste Übergabe ist
gelungen, und beim Direktversand ist die Warteschlange des Postfix leer. Kam seit RUHIG_NACH_H nichts, steht das da,
statt aus fehlenden Fehlern auf einen funktionierenden Weg zu schließen.

Nur gelesen. Mit Direktversand fragt `direktweg.status()` den Postfix-Container (bis zu 2 s): im Thread aufrufen."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import annahme
import mail_audit
import settings_store

RUHIG_NACH_H = 24
BERICHT_ALT_MIN = 10          # der Container schreibt seinen Bericht alle 30 Sekunden


def _antwort(kennung: str, zustand: str, text: str, href: str = "", link: str = "") -> dict:
    """`gut`: Annahme und Zustellung sind belegt — nur dann darf „Alles in Ordnung“ dastehen."""
    return {"kennung": kennung, "zustand": zustand, "text": text, "href": href, "link": link, "gut": kennung == "gut"}


def _zeit(iso) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _wann(iso) -> str:
    """„09:12“ für heute, sonst „20.12.2026 09:12“ (Zeitzone der Oberfläche)."""
    tag, _, uhr = settings_store.ortszeit(iso).partition(" ")
    heute = settings_store.ortszeit(datetime.now(timezone.utc)).partition(" ")[0]
    return uhr if tag == heute else f"{tag} {uhr}"


def eingang_bedient() -> bool:
    """Läuft der SMTP-Eingang? Dieselbe Frage wie /health."""
    import runtime_state
    c = runtime_state.smtp_controller
    return bool(c and getattr(c, "server", None))


def _postfix_grund() -> dict | None:
    """Was beim Direktversand gegen „zugestellt“ spricht; None, wenn nichts (oder er nicht läuft)."""
    import direktweg
    import zustellprotokoll
    if not direktweg.bereit():
        return None
    ziel = ("/einstellungen#direkt", "Zum Direktversand")
    st = direktweg.status()
    if not st.get("erreichbar"):
        return _antwort("postfix_weg", "fehler", "Der Postfix-Container des Direktversands ist nicht erreichbar.", *ziel)
    b = st.get("bericht") or {}
    stand = _zeit(b.get("stand"))
    if stand is None or datetime.now(timezone.utc) - stand > timedelta(minutes=BERICHT_ALT_MIN):
        return _antwort("postfix_stumm", "warnung", "Der Postfix-Container meldet keinen aktuellen Stand. Ob der Direktversand "
                        "zustellt, ist nicht zu sehen.", *ziel)
    n = int(b.get("warteschlange") or 0)
    if n:
        return _antwort("warteschlange", "warnung", f"{n} Mail{' wartet' if n == 1 else 's warten'} beim Direktversand noch auf "
                        "die Zustellung.", *ziel)
    letzte = zustellprotokoll.letzte(1)
    if letzte and letzte[0]["status"] != "zugestellt":
        return _antwort("postfix_letzte", "warnung", "Die letzte Mail des Direktversands wurde nicht zugestellt.", *ziel)
    return None


def stand() -> dict:
    """{kennung, zustand, text, href, link, gut} für die Statuszeile oben in der Übersicht."""
    if not eingang_bedient():
        return _antwort("eingang", "fehler", "Der SMTP-Eingang läuft nicht: Geräte erreichen das Relay nicht.", "/log", "Zu den Protokollen")
    a = annahme.stand()
    if a["zustand"] != "ok":
        return _antwort("annahme", a["zustand"], a["text"] + ".", a["quelle_href"],
                        f"Zu „{a['quelle_text']}“" if a["quelle_text"] else "")
    letzte = mail_audit.letzte_uebergabe()
    if letzte and letzte["action"] == "relay_fehler":
        return _antwort("fehler", "fehler", f"Post wird vorläufig abgewiesen: Die letzte Übergabe an Exchange ({_wann(letzte['ts'])}) ist "
                        "gescheitert, das Gerät soll es später noch einmal versuchen.", "/einstellungen#rueckweg", "Zur Zustellung an Exchange")
    if letzte and letzte["action"] == "relay_zurueckgehalten":
        return _antwort("zurueckgehalten", "warnung", f"Post wird angenommen, die letzte Mail ({_wann(letzte['ts'])}) aber nicht an alle "
                        "zugestellt: Ein Ziel hat sie vorläufig abgelehnt, das Gerät wiederholt.", "/log", "Zu den Protokollen")
    postfix = _postfix_grund()
    if postfix:
        return postfix
    if not letzte:
        return _antwort("nie", "aus", "Das Relay nimmt Post an. Zugestellt wurde noch nichts, es kam noch keine Mail.")
    t = _zeit(letzte["ts"])
    if t is None or datetime.now(timezone.utc) - t > timedelta(hours=RUHIG_NACH_H):
        return _antwort("ruhig", "aus", f"Das Relay nimmt Post an. Seit über {RUHIG_NACH_H} Stunden kam keine Mail, letzte "
                        f"Zustellung {_wann(letzte['ts'])}.")
    return _antwort("gut", "ok", f"Post wird angenommen und zugestellt, letzte Zustellung {_wann(letzte['ts'])}.")
