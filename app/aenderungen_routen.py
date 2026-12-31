"""Welcher schreibende Endpunkt wie im Änderungsprotokoll steht.

Jede Route, die nicht nur liest, steht hier genau einmal (tests/test_aenderungsprotokoll.py verlangt es):
mit `R(Bereich, Satz, Felder)`, mit EINSTELLUNGEN (der Einstellungsspeicher meldet jeden geänderten Wert mit alt
und neu, eine eigene Zeile wäre doppelt) oder mit dem Grund, warum sie nicht hineingehört.
"""
from __future__ import annotations

from aenderungen_web import R, Tabelle

EINSTELLUNGEN = "Einstellungen"
_PRUEFUNG = "Prüfung oder Messung, ändert nichts"

BETRIEB, ZERT, GERAET, ROUTING, EXO, ZUGANG = (
    "Betrieb", "Zertifikate", "SMTP-Relay", "Mail-Routing", "Microsoft 365", "Zugang")

ROUTEN: dict[str, R | str] = {
    "POST /api/einstellungen": EINSTELLUNGEN,
    # ── Betrieb ──
    "POST /api/aktualisierung/einspielen": R(BETRIEB, "Update gestartet"),
    "POST /api/aktualisierung/pruefen": _PRUEFUNG,
    "POST /api/aktualisierung/quittieren": "blendet nur die Meldung nach einem Update aus",
    "POST /api/backup/erstellen": R(BETRIEB, "Backup erstellt"),
    "POST /api/backup/inspect": _PRUEFUNG,
    "POST /api/sicherung/verbinden": _PRUEFUNG,
    "POST /api/sicherung/verbunden": R(BETRIEB, "Automatische Sicherung: Ziel verbunden"),
    "POST /api/sicherung/einschalten": R(BETRIEB, "Automatische Sicherung eingeschaltet oder geändert"),
    "POST /api/sicherung/ausschalten": R(BETRIEB, "Automatische Sicherung ausgeschaltet"),
    "POST /api/sicherung/jetzt": R(BETRIEB, "Sicherung von Hand gestartet"),
    "POST /api/sicherung/probe": _PRUEFUNG,
    "POST /api/sicherung/azure/anmelden": _PRUEFUNG,
    "POST /api/sicherung/azure/einloesen": _PRUEFUNG,
    "POST /api/sicherung/azure/anlegen": R(BETRIEB, "Automatische Sicherung: Azure eingerichtet", ("konto", "tage")),
    "POST /api/sicherung/azure/rechte": _PRUEFUNG,
    "POST /api/backup/restore": R(BETRIEB, "Backup eingespielt"),
    "POST /api/stoermeldung": EINSTELLUNGEN,
    "POST /api/stoermeldung/test": R(BETRIEB, "Testmeldung für Störungen gesendet"),
    "POST /api/dashboard/gesehen": "blendet nur einen Hinweis aus",
    "POST /api/testmail": R(BETRIEB, "Testmail gesendet", ("von", "an")),
    "POST /api/tls/neustart": R(BETRIEB, "Neustart angestoßen"),
    "POST /api/setup/hostname": EINSTELLUNGEN,
    "POST /api/setup/von-hand": EINSTELLUNGEN,
    "POST /api/setup/mark-complete": R(BETRIEB, "Einrichtung abgeschlossen"),
    "POST /api/setup/reopen": R(BETRIEB, "Einrichtung wieder geöffnet"),
    "POST /api/setup/dns-pruefen": _PRUEFUNG,
    # ── Zugang ──
    "POST /auth/local": "Anmeldung: eigener Eintrag an der Anmeldestelle",
    "POST /api/password": R(ZUGANG, "Kennwort der Verwaltung geändert"),
    # ── Zertifikate ──
    "POST /api/tls/azure/einrichten": R(ZERT, "Azure DNS für das TLS-Zertifikat eingerichtet"),
    "POST /api/tls/azure/einloesen": R(ZERT, "Anmeldung für Azure DNS eingelöst"),
    "POST /api/letsencrypt": R(ZERT, "TLS-Zertifikat beantragt"),
    "POST /api/tls/import": R(ZERT, "TLS-Zertifikat importiert"),
    "POST /api/tls/dns01/auto": R(ZERT, "TLS-Zertifikat über DNS ausgestellt"),
    "POST /api/tls/dns01/start": R(ZERT, "TLS-Zertifikat über DNS begonnen"),
    "POST /api/tls/dns01/finish": R(ZERT, "TLS-Zertifikat über DNS ausgestellt"),
    "POST /api/tls/dns01/verwerfen": R(ZERT, "Begonnene Ausstellung über DNS verworfen"),
    "POST /api/tls/dns01/test": _PRUEFUNG,
    # ── Microsoft 365 ──
    "POST /api/auth-cert/erzeugen": R(EXO, "Anmeldezertifikat der App erzeugt"),
    "POST /api/auth-cert/import": R(EXO, "Anmeldezertifikat der App importiert"),
    "POST /api/auth-cert/erneuern": R(EXO, "Anmeldezertifikat der App erneuert"),
    "POST /api/setup/auth-paste": R(EXO, "Anmeldung der Einrichtung eingelöst"),
    "POST /api/setup/connector": R(EXO, "Connector in Exchange eingerichtet"),
    "POST /api/exo/connector": R(EXO, "Connector in Exchange eingerichtet"),
    "POST /api/setup/rechte/herabstufen": R(EXO, "App auf Leserechte zurückgesetzt"),
    "POST /api/setup/rechte/messen": _PRUEFUNG,
    "POST /api/setup/exo-check": _PRUEFUNG,
    "POST /api/exo/verbindung": _PRUEFUNG,
    "POST /api/exo/abfragen": R(EXO, "Adressen aus Exchange neu geholt"),
    "POST /api/exo/modul": R(EXO, "Exchange-Modul installiert"),
    "POST /api/exo-annahme": EINSTELLUNGEN,
    "POST /api/oauth/absender": EINSTELLUNGEN,
    "POST /api/oauth/app/secret": R(EXO, "Secret der OAuth-App gespeichert"),
    "POST /api/oauth/app/zertifikat": R(EXO, "Zertifikat der OAuth-App erzeugt"),
    "POST /api/oauth/pruefen": _PRUEFUNG,
    # ── Mail-Routing ──
    "POST /api/direkt/einstellungen": EINSTELLUNGEN,
    "POST /api/direkt/ausgang-erkennen": _PRUEFUNG,
    "POST /api/direkt/port25-test": _PRUEFUNG,
    "POST /api/smarthost/test": _PRUEFUNG,
    "POST /api/routing/extern": EINSTELLUNGEN,
    "POST /api/routing/route": EINSTELLUNGEN,
    "POST /api/dkim/erzeugen": R(ROUTING, "DKIM-Schlüssel erzeugt", ("domain",)),
    "POST /api/dkim/umstellen": R(ROUTING, "Auf den neuen DKIM-Schlüssel umgestellt", ("domain",)),
    "POST /api/dkim/verwerfen": R(ROUTING, "Bereitliegenden DKIM-Schlüssel verworfen", ("domain",)),
    "POST /api/dkim/entfernen": R(ROUTING, "DKIM-Schlüssel gelöscht", ("domain",)),
    # ── Geräte und Sende-Identitäten ──
    "POST /api/relay/geraet": R(GERAET, "Gerät gespeichert", ("ip",)),
    "POST /api/relay/geraet/loeschen": R(GERAET, "Gerät gelöscht", ("ip",)),
    "POST /api/relay/identitaet": R(GERAET, "Sende-Identität gespeichert", ("name",)),
    "POST /api/relay/identitaet/loeschen": R(GERAET, "Sende-Identität gelöscht", ("id",)),
    "POST /api/relay/identitaet/postfach": R(GERAET, "Postfach der Sende-Identität hergestellt", ("id",)),
    "POST /api/relay/lernmodus": R(GERAET, "Lernmodus umgeschaltet", ("start", "minuten")),
    "POST /api/relay/abweisungen/leeren": R(GERAET, "Liste der Abweisungen geleert"),
    "POST /api/relay/von-ablehnen": EINSTELLUNGEN,
}

TABELLE = Tabelle(ROUTEN)

# Lesbare Namen für Einstellungen. Ohne Eintrag zeigt die Seite den Schlüssel.
NAMEN = {
    "ADMIN_PASSWORD_HASH": "Kennwort der Verwaltung", "WEBUI_USERNAME": "Benutzername der Verwaltung", "LOG_LEVEL": "Protokollstufe",
    "LOG_RETENTION_DAYS": "Aufbewahrung der Protokolle", "AENDERUNGEN_RETENTION_DAYS": "Aufbewahrung des Änderungsprotokolls",
    "LOG_TIMEZONE": "Zeitzone", "PUBLIC_HOSTNAME": "Hostname", "SESSION_SECRET": "Schlüssel der Sitzungen",
    "DOMAIN_ROUTES": "Route einer Domäne", "EXTERN_ROUTE": "Ziel für externe Empfänger", "GATEWAY_NAME": "Name des Relays",
    "STOERUNG_AN": "Störungen per Mail melden", "STOERUNG_EMPFAENGER": "Störungen melden an",
    "STOERUNG_HOST": "Störungsmeldung: Mailserver", "STOERUNG_PORT": "Störungsmeldung: Port",
    "STOERUNG_USER": "Störungsmeldung: Login", "STOERUNG_PW": "Störungsmeldung: Passwort",
    "STOERUNG_ABSENDER": "Störungsmeldung: Absender",
    "SMTP_QUELL_NETZE": "Erlaubte Netze", "SMTP_RELAY_LERN_BIS": "Lernmodus bis", "SETUP_COMPLETE": "Einrichtung abgeschlossen",
    "EINRICHTUNG_VON_HAND": "Einrichtung ohne Microsoft-Anmeldung", "CONNECTOR_VON_HAND": "Connector selbst angelegt",
}
FELDER = {
    "dns": "Name", "kommentar": "Kommentar", "ansprechpartner": "Ansprechpartner", "extern": "Darf extern senden",
    "gesperrt": "Gesperrt", "gateway": "Gateway", "kontingent": "Kontingent", "aktiv": "Aktiv", "name": "Name", "login": "Login",
    "domaene": "Domäne", "adresse": "Adresse", "tls_erforderlich": "TLS erforderlich",
}
