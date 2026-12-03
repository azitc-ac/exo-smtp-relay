"""Wird das TLS-Zertifikat wirklich automatisch erneuert? EINE Antwort für Anzeige und Zeitplaner.

Klicktest Lauf 3 M5 (03.12.2026, Geschwister Gateway-Klicktest M6): Die Oberfläche versprach
„wird automatisch erneuert“, sobald der Schalter an war — auch bei DNS-01 von Hand, wo der
Zeitplaner nur warnt. Jetzt entscheidet `zustand()` und sonst niemand: scheduler._tls_pruefen
erneuert genau dann, wenn hier `automatisch` herauskommt, und die Oberfläche zeigt denselben
Grund (erzwungen von tests/test_erneuerung.py). Texte abgestimmt mit dem Gateway.

automatisch = Zertifikat von Let's Encrypt UND Schalter an UND
              (DNS-01 mit DNS-Provider und alle Namen im Zertifikat
               ODER HTTP-01 mit certbot, das das Zertifikat verwaltet oder nach einer
               Wiederherstellung neu ausstellen kann).
"""
from __future__ import annotations

import datetime as _dt

import le_certbot
import settings_store
import tls_cert

AUS = "„Automatisch erneuern“ ist aus"


def _domain() -> str:
    return (settings_store.get("LE_DOMAIN") or settings_store.get("PUBLIC_HOSTNAME") or "").strip().lower()


def zustand(st: dict | None = None) -> dict:
    """→ {automatisch, weg, grund, tun, ablauf, frist, tage_vorher, letzter_fehler}

    weg: ``dns01`` | ``certbot`` | ``neu-ausstellen`` (HTTP-01 nach Wiederherstellung) | ``""``.
    letzter_fehler: Text des zuletzt FEHLGESCHLAGENEN Laufs (LE_LAUF), sonst ``""`` —
    die Anzeige wird dann gelb, auch wenn grundsätzlich automatisch erneuert wird."""
    st = tls_cert.info() if st is None else st
    n = int(settings_store.get("LE_RENEW_DAYS") or 14)
    # Datum TT.MM.JJJJ wie im Gateway (tls_erneuerung.stand, b6e6c57)
    try:
        tag = _dt.date.fromisoformat((st.get("not_after") or "")[:10])
        ablauf, frist = tag.strftime("%d.%m.%Y"), (tag - _dt.timedelta(days=n)).strftime("%d.%m.%Y")
    except ValueError:
        ablauf = frist = (st.get("not_after") or "")[:10]
    erg = {"automatisch": False, "weg": "", "grund": "", "tun": "", "ablauf": ablauf,
           "frist": frist, "tage_vorher": n, "letzter_fehler": ""}

    def nein(grund: str, tun: str) -> dict:
        return {**erg, "grund": grund, "tun": tun}

    if not st.get("vorhanden") or st.get("fehler") or st.get("selbstsigniert"):
        return nein("kein Zertifikat einer CA", "")
    if not st.get("lets_encrypt"):
        return nein("importiertes Zertifikat", f"Vor dem {ablauf} ein neues Zertifikat importieren.")
    if settings_store.get("LE_AUTO_RENEW") is False:
        return nein(AUS, f"Einschalten oder bis {frist} von Hand erneuern.")

    vorhanden = {h.lower() for h in (st.get("hostnames") or [])}
    if (settings_store.get("LE_METHODE") or "http01") == "dns01":
        import tls_acme_dns
        if not (settings_store.get("DNS01_PROVIDER") or "").strip():
            return nein("DNS-01 von Hand", f"DNS-Provider eintragen oder bis {frist} von Hand erneuern.")
        try:
            namen = tls_acme_dns.namen_aus(_domain())
        except ValueError as exc:
            return nein(str(exc).rstrip("."), "Namen unter Let's Encrypt korrigieren.")
        if not namen or not set(namen) <= vorhanden:
            return nein("das Zertifikat trägt nicht alle eingetragenen Namen",
                        f"Neu ausstellen, sonst bis {frist} von Hand erneuern.")
        erg["weg"] = "dns01"
    else:
        if not le_certbot.verfuegbar():
            return nein("HTTP-01 ohne certbot (Windows)",
                        f"Auf DNS-01 mit DNS-Provider umstellen oder bis {frist} von Hand erneuern.")
        lauf = settings_store.get("LE_LAUF") or {}
        if le_certbot.verwaltet():
            erg["weg"] = "certbot"
        elif lauf.get("weg") == "http01" and _domain() and _domain() in vorhanden:
            erg["weg"] = "neu-ausstellen"
        else:
            return nein("das Zertifikat wurde nicht über HTTP-01 ausgestellt",
                        f"Über HTTP-01 neu ausstellen, einen DNS-Provider eintragen oder bis {frist} von Hand erneuern.")
    erg["automatisch"] = True
    lauf = settings_store.get("LE_LAUF") or {}
    if lauf.get("ok") is False:
        erg["letzter_fehler"] = lauf.get("text") or "unbekannter Fehler"
    return erg


def anzeige(z: dict) -> tuple[str, str]:
    """→ (Art ``success``/``warn``, Text) für den Statuskasten — Wortlaut wie im Gateway (setup.html)."""
    kopf = f"Zertifikat aktiv, gültig bis {z['ablauf']}."
    if z["automatisch"] and not z["letzter_fehler"]:
        return "success", f"{kopf} Wird {z['tage_vorher']} Tage vor Ablauf automatisch erneuert; hier ist nichts zu tun."
    if z["automatisch"]:
        return "warn", (f"{kopf} Letzte automatische Erneuerung fehlgeschlagen: {z['letzter_fehler']}. "
                        "Wird täglich erneut versucht.")
    tun = f" {z['tun']}" if z["tun"] else ""
    return "warn", f"{kopf} Erneuerung NICHT automatisch: {z['grund']}.{tun}"
