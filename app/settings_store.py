"""Einstellungen — eine JSON-Datei im Datenverzeichnis, mit Vorgaben.

Schnittstelle `init`, `get`, `update`, `public_view`, `nur_bekannte` — die
Module `smtp_relay.py` und `relay_hosts.py` machen genau diese Aufrufe. Was hier NICHT ist: Migrationen,
Umgebungs-Vorrang für Geheimnisse, 250 Schlüssel. Ein Relay hat zwei Dutzend.

⚠️ `REINJECT_MODE` steht hier fest auf `smtp` und ist nicht änderbar:
`smtp_relay.pruefe()` verweigert das Relay in jeder anderen
Betriebsart, weil nur der Smarthost-Weg fremde Absender unverändert
weiterreicht. Der Schlüssel bleibt deklariert, damit die Prüfung dort auch
hier gilt — und nicht still an einem fehlenden Schlüssel vorbeiläuft.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from threading import RLock

import aenderungsprotokoll
import config
import secure_io

log = logging.getLogger(__name__)

SETTINGS_FILE = Path(config.DATA_DIR) / "settings.json"

DEFAULTS: dict = {
    # ── Betrieb ──────────────────────────────────────────────────────────────
    "GATEWAY_NAME": "EXO SMTP Relay",
    "LOG_LEVEL": "INFO",
    "LOG_DEBUG_BIS": "",               # log_stufe.py: bis wann DEBUG gilt
    "LOG_RETENTION_DAYS": 30,
    "AENDERUNGEN_RETENTION_DAYS": 365,   # Änderungsprotokoll (aenderungsprotokoll.py)
    # smtp_grenzen: Obergrenzen am Listener, 0 = keine; Überschreitung wird vorläufig abgelehnt
    "SMTP_MAX_EMPFAENGER": 1000,
    "SMTP_MAX_VERBINDUNGEN": 500,
    "SMTP_MAX_JE_ADRESSE": 100,
    "SMTP_ARBEITER": 32,               # arbeiter_pool: gleichzeitig bearbeitete Nachrichten (1–256), wirkt nach Neustart
    "LOG_TIMEZONE": "Europe/Berlin",
    # ── Störungen per Mail melden (stoermeldung.py) ──────────────────────────
    "STOERUNG_AN": False,
    "STOERUNG_EMPFAENGER": [],
    "STOERUNG_HOST": "",            # zweiter Weg: Mailserver außerhalb des Tenants; leer = nur über Exchange
    "STOERUNG_PORT": 587,
    "STOERUNG_USER": "",
    "STOERUNG_PW": "",
    "STOERUNG_ABSENDER": "",        # leer = Benutzername, sonst der erste Empfänger
    "STOERUNG_STAND": {},           # {offen: {kennung: {seit, gemeldet, …}}, versuch: {zeit, ok, text}}
    "WEBUI_USERNAME": "admin",
    "ADMIN_PASSWORD_HASH": "",
    "SESSION_SECRET": "",
    "PUBLIC_HOSTNAME": "",          # Hostname, unter dem Exchange den Dienst erreicht
    "SETUP_COMPLETE": False,        # Assistent abgeschlossen — vorher leitet "/" dorthin

    "EINRICHTUNG_VON_HAND": False,  # Schritt 3 und 4 ohne Microsoft-Anmeldung: Smarthost, Adressen, Connector von Hand
    "CONNECTOR_VON_HAND": False,    # Angabe des Betreibers: Den Connector hat er selbst angelegt (das Relay kann es nicht prüfen)

    # ── Einrichtung über Entra (Assistent) ───────────────────────────────────
    "BOOTSTRAP_CLIENT_ID": "",      # eigene Login-App (Public Client) für den Assistenten
    "BOOTSTRAP_REDIRECT_URIS": [],  # dort registrierte Rückadressen (nach erstem Login bekannt)
    "TENANT_ID": "",
    "AZURE_APP_CREATED": False,     # App-Registrierung samt Zertifikat steht
    # ── Rechte und Schlüssel der App (rechte.py, auth_cert.erneuern) ────────────
    "APP_EIGEN": False,             # vom Assistenten angelegt — nur dann Rechte/Schlüssel anfassen
    "APP_OBJECT_ID": "",            # Objekt-ID der App (addKey/removeKey)
    "APP_SP_ID": "",                # Objekt-ID des Dienstprinzipals (Rollen, EXO)
    "APP_NAME": "",                     # tatsächlicher Name der eigenen App (setup_wizard.app_name)
    "AUTH_KEY_ID": "",              # keyId des aktuellen Schlüssels in Entra (für removeKey)
    "AUTH_KEY_ALT": {},             # noch auszutragender alter Schlüssel {key_id, seit, bis}
    "AUTH_CERT_LAUF": {},           # letzter Erneuerungsversuch {zeit, ok, text}
    "RECHTE_LAUF": {},              # letzte Rechteänderung {zeit, ok, text, stufe}
    "RECHTE_LESEGRUPPE": "",        # Name der Rollengruppe „nur lesen" in Exchange
    "RECHTE_HERABGESTUFT": "",      # Zeitpunkt des letzten Herabstufens
    "RECHTE_MESSUNG": {},           # letzte Messung {zeit, stufe, text}
    "RECHTE_WIRKSAM": {},           # erste Messung ohne Schreibrecht nach dem Herabstufen {zeit, minuten}

    # ── Rückweg zu Exchange Online ───────────────────────────────────────────
    "EXO_SMARTHOST": "",            # <tenant>.mail.protection.outlook.com
    "EXO_PORT": 25,
    "EXO_SUBMIT_MODE": "smarthost", # "smarthost" (Port 25, Connector) | "oauth" (Port 587, OAuth) | "umstellung" (stand auf Basic)
    "SUBMIT_HOST": "smtp.office365.com",
    "SUBMIT_PORT": 587,
    "SUBMIT_USER": "",              # Altbestand (Basic Authentication entfallen): beim Start gesichert und geleert
    "SUBMISSION_ENABLED": False,       # Port 587: Geräte liefern mit dem Login einer Sende-Identität ein (live umschaltbar)
    "RELAY_IDENT_DEFAULT_DOMAIN": "",  # zuletzt gewählte Domäne beim Anlegen einer Sende-Identität
    "OAUTH_CLIENT_ID": "",          # App-ID der eigenen OAuth-App (Rückweg „587 mit OAuth“)
    "OAUTH_TENANT": "",             # Mandant der delegierten Anmeldung, leer = organizations
    "OAUTH_APP_AUTH": "zertifikat",  # App-Anmeldung: "zertifikat" | "secret" (der Wert selbst liegt in der Geheimablage)
    "OAUTH_SP_ID": "",              # Objekt-ID der Unternehmens-App (für den Befehl zu den Postfachrechten)
    "OAUTH_ABSENDER": [],           # zusätzliche Absenderadressen für „Absender prüfen“ (Rückweg 587 mit OAuth)
    "OAUTH_USER": "",               # Postfach, mit dem „Anmeldung prüfen“ und die Testmail senden
    "SUBMIT_PASSWORD": "",          # Altbestand wie SUBMIT_USER
    "SUBMIT_CLIENT_ID": "",         # Altbestand der entfallenen OAuth2-Anmeldung, wie SUBMIT_USER
    "SUBMIT_CLIENT_SECRET": "",     # Altbestand wie SUBMIT_USER
    "REINJECT_MODE": "smtp",        # FEST — siehe Modulkopf

    # ── Tenant und Adressquelle ──────────────────────────────────────────────
    "TENANT_DOMAIN": "",            # firma.onmicrosoft.com
    "CLIENT_ID": "",                # App-Registrierung (Exchange.ManageAsApp)
    # Postfachadressen von Hand — für Betreiber ohne App-Registrierung oder als
    # Ergänzung. `smtp_relay.pruefe()` beurteilt Ziele an den
    # ADRESSEN, die Absenderdomänen leiten sich daraus ab. Ein Eintrag `@domain`
    # gilt als ganze Domäne (`smtp_relay.ist_intern`) — bewusst IN
    # dieser Liste statt einer eigenen Domänenliste daneben: ein Weg, und die
    # gröbere Grenze ist sichtbar, weil sie einzeln eingetragen werden muss.
    "ADRESSEN_ZUSAETZLICH": [],
    "EXO_ABFRAGE_AN": True,         # Postfachliste stündlich per PowerShell holen
    "EXO_CONNECTOR_CREATED": False,
    "EXO_CONNECTOR_LAUF": {},
    "TESTMAIL_LAUF": {},            # letzte Testmail {zeit, ok, von, an, geraet, mid, antwort|fehler} (testmail.py)       # letztes erfolgreiches Anlegen {zeit, hostname, ips} — Anzeige in Schritt 4

    # ── TLS-Zertifikat über Let's Encrypt ────────────────────────────────────
    # Oberfläche: Einstellungen → TLS-Zertifikat. Ablauf siehe le_certbot.py
    # (HTTP-01) und tls_acme_dns.py (DNS-01 von Hand oder über die DNS-API).
    "LE_DOMAIN": "",                # Name im Zertifikat (leer = PUBLIC_HOSTNAME)
    "LE_EMAIL": "",                 # Kontakt bei Let's Encrypt (Ablaufwarnungen)
    # Methodenschalter: http01 = certbot/Port 80, dns01 = TXT-Record
    # (von Hand oder über DNS01_PROVIDER). Gilt für Ausstellen UND Erneuern
    # (scheduler._tls_pruefen). Neuinstallationen beginnen mit dns01; eine Einstellungsdatei ohne den
    # Schlüssel behält die frühere Vorgabe (METHODE_OHNE_EINTRAG).
    "LE_METHODE": "dns01",
    "LE_AUTO_RENEW": True,          # Zeitplaner erneuert (HTTP-01 über certbot, DNS-01 über die DNS-API)
    "LE_RENEW_DAYS": 14,            # so viele Tage vor Ablauf erneuern bzw. warnen (Band)
    "ACME_HTTP_PROXY": "",          # Proxy für Let's Encrypt (acme_client und certbot)
    "LE_LAUF": {},                  # letzter Vorgang {zeit, ok, text, weg: http01|dns01}
    # DNS-01 über eine DNS-API (Katalog app/dns_provider). "" = von Hand.
    # Die Felder je Provider (DNS01_<PROVIDER>_<FELD>) kommen unten aus dem Katalog.
    "DNS01_PROVIDER": "",
    "DNS01_WARTEN_S": 300,          # so lange auf den TXT-Record bei allen autoritativen NS warten
    # Azure DNS selbst eingerichtet (azure_dns_app.py): nur die Einrichtung und die Erneuerung im
    # Tageslauf schreiben sie; angezeigt als Statuszeile an Stelle des PEM-Feldes.
    "AZURE_DNS_APP_OBJEKT_ID": "",  # Objekt-ID der App (für addKey/removeKey)
    "AZURE_DNS_APP_KEY_ID": "",     # keyId des aktuellen Zertifikats in Entra
    "AZURE_DNS_APP_KEY_ALT": {},    # noch zu entfernendes altes Zertifikat {key_id, seit, bis}
    "AZURE_DNS_APP_LAUF": {},       # letzter Vorgang {zeit, ok, text}

    # ── Aktualisierung aus fertigen Releases ─────────────────────────────────
    # Oberfläche: /aktualisierung. Ablauf siehe aktualisierung.py.
    "UPDATE_KANAL": "stable",       # stable | beta (beta nimmt auch -beta-Fassungen)
    "UPDATE_PRUEF_STUNDEN": 24,     # planmässig auf neue Fassung prüfen; 0 = nie

    # ── Relay ────────────────────────────────────────────────────────────────
    "SMTP_RELAY_ENABLED": True,
    "SMTP_RELAY_LERN_NETZE": [],
    "SMTP_RELAY_LERN_BIS": "",
    "SMTP_RELAY_EXTERN_VORGABE": False,
    "SMTP_RELAY_VON_ABLEHNEN": False,

    # ── Schlüssel der gespiegelten Module (Direktversand, DKIM, PROXY, Schleifen, Netze) ──
    # Geprüft von tests/test_defaults_gespiegelt.py: jeder Schlüssel, den eine Datei aus
    # tools/driftcheck.py MIRRORED liest, steht hier — sonst verwürfe nur_bekannte() ihn still.
    "SMTP_PROXY_QUELLEN": [],          # smtp_proxy: Adressen der Weiche, die PROXY sprechen darf
    "SMTP_QUELL_NETZE": [],            # smtp_acl (Relay-Fassung): erlaubte Netze der Geräte; leer = niemand
    "SMTP_QUELL_NETZE_VORBELEGT": False,  # intern: Bestand einmalig übernommen (smtp_acl.vorbelegen)
    "LOOP_HEADER": "X-Relay-Applied",  # loop_detector — EIGENE Markierung, nicht X-Sig-Applied:
                                       # Transportregeln, die auf X-Sig-Applied prüfen, sollen
                                       # Relay-Post wie jede andere behandeln
    "DKIM_DOMAINS": {},                # dkim_signatur: {"example.com": "selektor"}
    "DKIM_WECHSEL": {},                # dkim_signatur: bereitliegender Schlüssel {domain: {selektor, seit}}
    "DKIM_ALT": {},                    # dkim_signatur: bisheriger Selektor {domain: {selektor, umgestellt}}

    # Direktversand über den eigenen Postfix (direktversand.py, Anschluss direktweg.py; nur Docker).
    # Oberfläche: Einstellungen → Direktversand (/api/direkt/einstellungen).
    "EXO_SMARTHOST_ANNAHME": False,    # Post von Exchange Online annehmen und direkt versenden (exo_quelle.py; nur Docker)
    "DIREKT_ENABLED": False,
    "DIREKT_MODUS": "mx",              # "mx" = selbst per MX zustellen · "smarthost" = über DIREKT_SMARTHOST
    "DIREKT_HELO": "",                 # fest leer: HELO ist PUBLIC_HOSTNAME (FIXED_KEYS, direktweg.py)
    "DIREKT_SMARTHOST": "",
    "DIREKT_SMARTHOST_PORT": 587,
    "DIREKT_SMARTHOST_USER": "",
    "DIREKT_SMARTHOST_PW": "",
    "DIREKT_AUSSEN_IP": "",            # öffentliche Ausgangsadresse — nur für die DNS-Prüfung (SPF/PTR)
    "DIREKT_AUSSEN_IP_MESSUNG": {},    # direktweg.ausgang_erkennen: zuletzt erkannt {ip, quelle, ueber, zeit} — nur Anzeige

    # Mail-Routing (routing_kern.py, Anschluss direktweg.aufteilen). Ziele im Relay: "exo" und
    # "direkt". Noch ohne eigene Oberfläche — /api/einstellungen nimmt beide nicht an.
    "DOMAIN_ROUTES": {},               # {"example.com": "exo" | "direkt"} — Vorrang vor EXTERN_ROUTE
    "EXTERN_ROUTE": "direkt",          # externe Empfänger: direkt, sobald der Direktversand bereit ist
}

def _dns01_felder() -> tuple[dict, set]:
    """Einstellungen je Provider-Feld aus dem Katalog — EINE Quelle für
    Vorgaben, Geheimnisliste und Oberfläche (einstellungen.html rendert dieselbe
    Liste). Namensbildung wie tls_acme_dns.feld_schluessel."""
    import dns_provider
    vorgaben, geheim = {}, set()
    for name, cls in dns_provider.PROVIDER.items():
        for f in cls.FELDER:
            k = f"DNS01_{name.upper()}_{f.schluessel.upper()}"
            vorgaben[k] = f.auswahl[0] if f.auswahl else ""
            if f.geheim:
                geheim.add(k)
    return vorgaben, geheim


_DNS01_VORGABEN, _DNS01_GEHEIM = _dns01_felder()
DEFAULTS.update(_DNS01_VORGABEN)

SECRET_KEYS = frozenset({
    "ADMIN_PASSWORD_HASH",
    "SESSION_SECRET",
    "SUBMIT_PASSWORD",
    "SUBMIT_CLIENT_SECRET",
    "DIREKT_SMARTHOST_PW",
    "STOERUNG_PW",
} | _DNS01_GEHEIM)

# Schlüssel, die nie über die Oberfläche geändert werden dürfen.
FIXED_KEYS = frozenset({"REINJECT_MODE",
                        "LOOP_HEADER",    # eigene Markierung des Relays, nie X-Sig-Applied
                        "DIREKT_HELO"})   # HELO ist der Hostname des Relays, ohne ihn gesperrt

MASK = "••••••••"

_lock = RLock()
_data: dict = {}
# Eine vorhandene Einstellungsdatei, in der LE_METHODE fehlt: Dort galt HTTP-01 (Windows ohne certbot: DNS-01).
METHODE_OHNE_EINTRAG = "dns01" if sys.platform == "win32" else "http01"


def _nicht_im_protokoll(schluessel: str) -> bool:
    """Laufzeitzustand gehört nicht ins Änderungsprotokoll: Niemand hat ihn eingestellt (einstellungen_register)."""
    import einstellungen_register as reg
    e = reg.REGISTER.get(schluessel)
    return e is not None and e.art == reg.ZUSTAND


_protokoll_stand = aenderungsprotokoll.Speicherstand(_nicht_im_protokoll, lambda k: k in SECRET_KEYS)


def init(env_seed: dict | None = None) -> None:
    global _data
    with _lock:
        merged = dict(DEFAULTS)
        if env_seed:
            merged.update({k: v for k, v in env_seed.items() if k in DEFAULTS and v not in ("", None)})
        if SETTINGS_FILE.exists():
            merged["LE_METHODE"] = METHODE_OHNE_EINTRAG
            try:
                merged.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
            except Exception as exc:                          # noqa: BLE001
                log.error("Einstellungen %s unlesbar: %s — versuche Sicherung", SETTINGS_FILE, exc)
                bak = SETTINGS_FILE.with_suffix(".bak")
                if bak.exists():
                    try:
                        merged.update(json.loads(bak.read_text(encoding="utf-8")))
                        log.warning("Einstellungen aus Sicherung %s geladen", bak)
                    except Exception as bak_exc:              # noqa: BLE001
                        log.error("Sicherung ebenfalls unlesbar: %s — Vorgaben", bak_exc)
        for k in FIXED_KEYS:                                  # fest: immer die Vorgabe,
            merged[k] = DEFAULTS[k]                           # auch gegen eine alte Datei
        _data = merged
        _protokoll_stand.merken(merged)
        log.info("Einstellungen geladen (Datei vorhanden: %s)", SETTINGS_FILE.exists())


def anzeige_zone():
    """Zeitzone für Stunden- und Tagesangaben in der Oberfläche (`LOG_TIMEZONE`).
    Ungültiger oder leerer Wert → UTC, nie eine Ausnahme."""
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(get("LOG_TIMEZONE") or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def ortszeit(wert, sekunden: bool = False) -> str:
    """Zeitpunkt (ISO-Text oder datetime; ohne Zonenangabe gilt UTC) → „08.12.2026 01:18“
    in der Anzeige-Zeitzone (LOG_TIMEZONE). Leer oder unlesbar → "".
    Die EINE Stelle für Zeitpunkte, die ein Betreiber liest — nie `ts.replace('T',' ')`
    mit angehängtem „UTC“ (tests/test_ortszeit_anzeige.py)."""
    from datetime import datetime as _dt, timezone as _tz
    if not wert:
        return ""
    if isinstance(wert, _dt):
        t = wert
    else:
        try:
            t = _dt.fromisoformat(str(wert).replace("Z", "+00:00"))
        except ValueError:
            return ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=_tz.utc)
    return t.astimezone(anzeige_zone()).strftime("%d.%m.%Y %H:%M:%S" if sekunden else "%d.%m.%Y %H:%M")


def ortsdatum(wert) -> str:
    """„2026-12-08“ oder ISO-Zeitpunkt → „08.12.2026“; ein reines Datum bleibt das Datum
    (keine Zonenumrechnung), ein Zeitpunkt zählt in der Anzeige-Zeitzone. Unlesbar → ""."""
    t = str(wert or "")
    if len(t) == 10 and t[4] == "-" and t[7] == "-":
        return f"{t[8:10]}.{t[5:7]}.{t[0:4]}"
    return ortszeit(wert)[:10]


def get(key: str):
    with _lock:
        if not _data:
            init(config._ENV_SEEDS)
        return _data.get(key, DEFAULTS.get(key))


def get_all() -> dict:
    with _lock:
        if not _data:
            init(config._ENV_SEEDS)
        return dict(_data)


_TRUTHY = ("1", "true", "yes", "on")


def _coerce(key: str, value):
    """`str(False)` ist truthy — Schalter aus Formularen deshalb umsetzen."""
    default = DEFAULTS.get(key)
    if isinstance(default, bool) and not isinstance(value, bool):
        if isinstance(value, str):
            return value.strip().lower() in _TRUTHY
        if isinstance(value, (int, float)):
            return bool(value)
        return value
    if isinstance(default, int) and not isinstance(default, bool) \
            and isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    if isinstance(default, list) and isinstance(value, str):
        return [t.strip() for t in value.replace("\n", ",").split(",") if t.strip()]
    return value


FRIST_BIS = 3650


def frist_tage(schluessel: str) -> int:
    """Aufbewahrung in Tagen, immer von 1 bis FRIST_BIS; Unbrauchbares gilt als nicht gesetzt. Eine negative Frist legte die
    Grenze in die Zukunft, dann wäre alles „zu alt“. Der Wert kann auch aus einem Backup oder einer älteren Fassung stammen,
    deshalb zählt die Prüfung beim Speichern allein nicht."""
    try:
        tage = int(str(get(schluessel)).strip())
    except ValueError:
        tage = 0
    return min(tage, FRIST_BIS) if tage >= 1 else DEFAULTS[schluessel]


def nur_bekannte(daten: dict) -> tuple[dict, list[str]]:
    """(übernommen, verworfen) — Unbekanntes und Festes wird nicht still geschluckt."""
    if not isinstance(daten, dict):
        return {}, []
    uebernommen = {k: v for k, v in daten.items() if k in DEFAULTS and k not in FIXED_KEYS}
    verworfen = sorted(set(daten) - set(uebernommen))
    return uebernommen, verworfen


def update(patch: dict) -> None:
    with _lock:
        if not _data:
            init(config._ENV_SEEDS)
        _data.update({k: _coerce(k, v) for k, v in patch.items()
                      if k in DEFAULTS and k not in FIXED_KEYS})
        _save()


def _sicherung_inhalt(alt: bytes, aktuell: dict) -> bytes:
    """Inhalt der Sicherung (.bak): der bisherige Stand, aber ohne Geheimnisse, die der aktuelle Stand geleert hat.
    Ein bewusst gelöschtes Kennwort darf nicht in der Sicherung weiterleben. Ist der bisherige Stand unlesbar, bleibt er
    unverändert (er taugt ohnehin nicht zum Wiederherstellen)."""
    try:
        daten = json.loads(alt.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return alt
    if not isinstance(daten, dict):
        return alt
    geleert = [k for k in SECRET_KEYS if daten.get(k) and not aktuell.get(k)]
    for k in geleert:
        daten[k] = ""
    return json.dumps(daten, indent=2, ensure_ascii=False).encode("utf-8") if geleert else alt


def sicherung_bereinigen() -> bool:
    """Leert in einer bereits vorhandenen Sicherung (.bak) die Geheimnisse, die der aktuelle Stand nicht mehr hat
    (z. B. nach der Umstellung der entfallenen Rückweg-Anmeldung). → True, wenn die Sicherung geändert wurde."""
    with _lock:
        bak = SETTINGS_FILE.with_suffix(".bak")
        if not bak.exists():
            return False
        try:
            alt = bak.read_bytes()
            neu = _sicherung_inhalt(alt, {k: _data.get(k, DEFAULTS[k]) for k in DEFAULTS})
            if neu == alt:
                return False
            secure_io.write_secret_bytes(bak, neu)
            return True
        except OSError as exc:
            log.warning("Sicherung %s nicht bereinigt: %s", bak, exc)
            return False


def _save() -> None:
    with _lock:
        to_write = {k: _data.get(k, DEFAULTS[k]) for k in DEFAULTS}
        if SETTINGS_FILE.exists():
            bak = SETTINGS_FILE.with_suffix(".bak")
            try:
                secure_io.write_secret_bytes(bak, _sicherung_inhalt(SETTINGS_FILE.read_bytes(), to_write))
            except OSError as exc:
                log.warning("Sicherung %s nicht geschrieben: %s", bak, exc)
        # settings.json enthält Passwörter → 600, Verzeichnis 700, atomar.
        secure_io.write_secret_json(SETTINGS_FILE, to_write)
        log.info("Einstellungen gespeichert: %s", SETTINGS_FILE)
        _protokoll_stand.gespeichert(to_write)


def public_view() -> dict:
    """Alle Einstellungen mit maskierten Geheimnissen — für Vorlagen."""
    aus = get_all()
    for k in SECRET_KEYS:
        if aus.get(k):
            aus[k] = MASK
    return aus
