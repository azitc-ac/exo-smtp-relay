"""Wird das TLS-Zertifikat wirklich automatisch erneuert? EINE Antwort für Anzeige und Zeitplaner.

Die Oberfläche darf „wird automatisch erneuert“ nicht schon versprechen, sobald der Schalter an
ist — bei DNS-01 von Hand warnt der Zeitplaner nur. Deshalb entscheidet `zustand()` und sonst niemand: scheduler._tls_pruefen
erneuert genau dann, wenn hier `automatisch` herauskommt, und die Oberfläche zeigt denselben
Grund.

automatisch = Zertifikat von Let's Encrypt UND Schalter an UND
              (DNS-01 mit DNS-Provider und alle Namen im Zertifikat
               ODER HTTP-01 mit certbot, das das Zertifikat verwaltet oder nach einer
               Wiederherstellung neu ausstellen kann).

Bei Azure DNS mit selbst eingerichteter DNS-App (azure_dns_app.py) hängt die Erneuerung zusätzlich
an deren Zertifikat: abgelaufen → nicht automatisch; letzter Erneuerungsversuch der DNS-App
fehlgeschlagen → gelb mit Grund (``dns_app_fehler``).
"""
from __future__ import annotations

import datetime as _dt
import re

import le_certbot
import settings_store
import tls_cert

AUS = "„Automatisch erneuern“ ist aus"


def _domain() -> str:
    return (settings_store.get("LE_DOMAIN") or settings_store.get("PUBLIC_HOSTNAME") or "").strip().lower()


def datum(text) -> str:
    """ISO-Zeitpunkt (``2027-03-03T…``) → ``03.03.2027``. EIN Datumsformat für die Oberfläche;
    Unlesbares bleibt, wie es ist."""
    roh = str(text or "").strip()
    try:
        return _dt.date.fromisoformat(roh[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return roh[:10]


def zustand(st: dict | None = None) -> dict:
    """→ {automatisch, weg, grund, tun, ablauf, frist, tage_vorher, letzter_fehler}

    weg: ``dns01`` | ``certbot`` | ``neu-ausstellen`` (HTTP-01 nach Wiederherstellung) | ``""``.
    letzter_fehler: Text des zuletzt FEHLGESCHLAGENEN Laufs (LE_LAUF), sonst ``""`` —
    die Anzeige wird dann gelb, auch wenn grundsätzlich automatisch erneuert wird."""
    st = tls_cert.info() if st is None else st
    n = int(settings_store.get("LE_RENEW_DAYS") or 14)
    # Datum TT.MM.JJJJ
    ablauf = frist = datum(st.get("not_after"))
    try:
        tag = _dt.date.fromisoformat((st.get("not_after") or "")[:10])
        frist = (tag - _dt.timedelta(days=n)).strftime("%d.%m.%Y")
    except ValueError:
        pass
    erg = {"automatisch": False, "weg": "", "grund": "", "tun": "", "ablauf": ablauf,
           "frist": frist, "tage_vorher": n, "letzter_fehler": "", "dns_app_fehler": ""}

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
        if settings_store.get("DNS01_PROVIDER") == "azure":
            import azure_dns_app
            app = azure_dns_app.zustand()
            if app["eingerichtet"] and (app["tage_rest"] is None or app["tage_rest"] < 0):
                return nein("das Zertifikat der Azure-DNS-App ist abgelaufen oder unlesbar",
                            f"Unter Let's Encrypt „Azure DNS einrichten“ erneut ausführen, sonst bis {frist} "
                            "von Hand erneuern.")
            if app["eingerichtet"] and app["art"] == "warn":
                erg["dns_app_fehler"] = (app["lauf"] or {}).get("text") or app["text"]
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
        # Der Kasten sagt selbst „Letzte automatische Erneuerung fehlgeschlagen:“ — nicht doppeln.
        text = le_certbot.lauf_anzeige(lauf)["text"]
        text = re.sub(r"^Erneuerung fehlgeschlagen:\s*", "", text)
        erg["letzter_fehler"] = text or "unbekannter Fehler"
    return erg


def anzeige(z: dict) -> tuple[str, str]:
    """→ (Art ``success``/``warn``, Text) für den Statuskasten."""
    if not z["ablauf"]:
        # Kein (lesbares) Zertifikat: Es gibt kein Ablaufdatum und nichts zu erneuern. Der Satz „Zertifikat
        # aktiv, gültig bis .“ stünde sonst neben „Kein Zertifikat“.
        return "warn", "Nichts zu erneuern: Es gibt kein gültiges Zertifikat."
    kopf = f"Zertifikat aktiv, gültig bis {z['ablauf']}."
    if z["automatisch"] and z.get("dns_app_fehler") and not z["letzter_fehler"]:
        return "warn", (f"{kopf} Wird {z['tage_vorher']} Tage vor Ablauf automatisch erneuert, aber die "
                        f"Azure-DNS-App meldet: {z['dns_app_fehler']}")
    if z["automatisch"] and not z["letzter_fehler"]:
        return "success", f"{kopf} Wird {z['tage_vorher']} Tage vor Ablauf automatisch erneuert; hier ist nichts zu tun."
    if z["automatisch"]:
        return "warn", (f"{kopf} Letzte automatische Erneuerung fehlgeschlagen: {z['letzter_fehler']}. "
                        "Wird täglich erneut versucht.")
    tun = f" {z['tun']}" if z["tun"] else ""
    return "warn", f"{kopf} Erneuerung NICHT automatisch: {z['grund']}.{tun}"
