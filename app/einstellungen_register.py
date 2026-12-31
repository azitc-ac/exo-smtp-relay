"""Was jede Einstellung ist — und wo man sie bedient.

Funktionalität, Bedienoberfläche, Erklärtexte und Kommentare laufen leicht auseinander, ohne dass ein
Funktionstest es bemerkt: Er prüft, ob der Code tut, was er soll, nicht ob es ein Merkmal gibt, das ein
Betreiber sehen und bedienen kann. Das Register hält deshalb je Einstellung aus
`settings_store.DEFAULTS` fest, was sie ist und wo man sie bedient (geprüft in
tests/test_einstellungen_register.py): Jede Einstellung ist eingeordnet, jeder Ort existiert, jede
Ausnahme ist begründet, und nichts steht im Register, was es nicht mehr gibt.

DIE ARTEN
---------
`OPTION`     Ändert Verhalten, das ein Betreiber wählen können muss. Braucht einen Ort: eine Vorlage
             (der Schlüssel steht dort im Speicher-Objekt oder als Feld) ODER einen Endpunkt, den eine
             Vorlage aufruft.
`STRUKTUR`   Sammlung, die über eine eigene Verwaltung gepflegt wird (Domänen, Routen). Ort wie OPTION.
`GEHEIMNIS`  Wird über einen eigenen, abgesicherten Weg gesetzt und nie angezeigt (`SECRET_KEYS`).
             Ohne Ort nur mit Begründung.
`ZUSTAND`    Merkt sich, was geschehen ist („Assistent durchlaufen“, „Connector angelegt“). Niemand
             stellt das ein; es entsteht. Ein Ort ist hier ein Fehler.
`NOTNAGEL`   Absichtlich nicht über die Oberfläche erreichbar (Konfigurationsdatei oder fest). Braucht
             eine Begründung; ohne sie ist es ein Versehen, das niemand mehr einordnen kann.
`OFFEN`      Noch nicht entschieden. Ein Arbeitsvorrat, kein Dauerzustand: Der Test deckelt die Zahl,
             sie darf nur sinken. Der Sollzustand ist null.
"""
from __future__ import annotations

OPTION = "option"
STRUKTUR = "struktur"
GEHEIMNIS = "geheimnis"
ZUSTAND = "zustand"
NOTNAGEL = "notnagel"
OFFEN = "offen"


class E:
    """Ein Registereintrag. `ort`: Vorlage (z. B. "einstellungen.html") ODER Endpunkt, den eine Vorlage
    aufruft (z. B. "/api/direkt/einstellungen"). `grund`: Pflicht bei NOTNAGEL, OFFEN und einem
    GEHEIMNIS ohne Ort."""

    __slots__ = ("art", "ort", "grund")

    def __init__(self, art: str, ort: str = "", grund: str = ""):
        self.art = art
        self.ort = ort
        self.grund = grund


_ES = "einstellungen.html"
_LE = "_letsencrypt.html"
_ALLG = "/api/einstellungen"          # der allgemeine Speicherweg der Oberfläche

REGISTER: dict[str, E] = {
    # ── Allgemein ───────────────────────────────────────────────────────────
    "GATEWAY_NAME": E(OPTION, _ES),
    "PUBLIC_HOSTNAME": E(OPTION, _ES),
    "LOG_LEVEL": E(OPTION, _ES),
    "LOG_DEBUG_BIS": E(ZUSTAND),
    "LOG_RETENTION_DAYS": E(OPTION, _ES),
    "AENDERUNGEN_RETENTION_DAYS": E(OPTION, _ES),
    "SMTP_ARBEITER": E(OPTION, _ES),
    "SMTP_MAX_EMPFAENGER": E(OPTION, _ES),
    "SMTP_MAX_VERBINDUNGEN": E(OPTION, _ES),
    "SMTP_MAX_JE_ADRESSE": E(OPTION, _ES),
    "LOG_TIMEZONE": E(OPTION, _ES),
    "STOERUNG_AN": E(OPTION, "/api/stoermeldung"),
    "STOERUNG_EMPFAENGER": E(OPTION, "/api/stoermeldung"),
    "STOERUNG_HOST": E(OPTION, "/api/stoermeldung"),
    "STOERUNG_PORT": E(OPTION, "/api/stoermeldung"),
    "STOERUNG_USER": E(OPTION, "/api/stoermeldung"),
    "STOERUNG_PW": E(GEHEIMNIS, "/api/stoermeldung"),
    "STOERUNG_ABSENDER": E(OPTION, "/api/stoermeldung"),
    "STOERUNG_STAND": E(ZUSTAND),
    "WEBUI_USERNAME": E(OPTION, _ES),
    "ADMIN_PASSWORD_HASH": E(GEHEIMNIS, "/api/password"),
    "SESSION_SECRET": E(GEHEIMNIS, grund="Entsteht beim ersten Start, signiert die Anmeldung und wird nie "
                                         "angezeigt oder eingegeben; ein neuer Wert meldet alle ab."),
    "SETUP_COMPLETE": E(ZUSTAND),
    "EINRICHTUNG_VON_HAND": E(OPTION, "/api/setup/von-hand"),
    "CONNECTOR_VON_HAND": E(OPTION, "/api/setup/von-hand"),
    # ── Anbindung an Entra und Exchange Online ──────────────────────────────
    "TENANT_DOMAIN": E(OPTION, _ES),
    "CLIENT_ID": E(OPTION, _ES),
    "TENANT_ID": E(ZUSTAND),
    "BOOTSTRAP_CLIENT_ID": E(ZUSTAND),
    "BOOTSTRAP_REDIRECT_URIS": E(ZUSTAND),
    "AZURE_APP_CREATED": E(ZUSTAND),
    "APP_EIGEN": E(ZUSTAND),
    "APP_OBJECT_ID": E(ZUSTAND),
    "APP_SP_ID": E(ZUSTAND),
    "APP_NAME": E(ZUSTAND),
    "AUTH_KEY_ID": E(ZUSTAND),
    "AUTH_KEY_ALT": E(ZUSTAND),
    "AUTH_CERT_LAUF": E(ZUSTAND),
    "RECHTE_LAUF": E(ZUSTAND),
    "RECHTE_LESEGRUPPE": E(ZUSTAND),
    "RECHTE_HERABGESTUFT": E(ZUSTAND),
    "RECHTE_MESSUNG": E(ZUSTAND),
    "RECHTE_WIRKSAM": E(ZUSTAND),
    "ADRESSEN_ZUSAETZLICH": E(OPTION, _ES),
    "EXO_ABFRAGE_AN": E(OPTION, _ES),
    "EXO_CONNECTOR_CREATED": E(ZUSTAND),
    "EXO_CONNECTOR_LAUF": E(ZUSTAND),
    "TESTMAIL_LAUF": E(ZUSTAND),
    # ── Rückweg zu Exchange Online ──────────────────────────────────────────
    "EXO_SMARTHOST": E(OPTION, _ES),
    "EXO_PORT": E(OPTION, _ES),
    "EXO_SUBMIT_MODE": E(OPTION, _ES),
    "SUBMIT_HOST": E(OPTION, _ES),
    "SUBMIT_PORT": E(OPTION, _ES),
    "SUBMIT_USER": E(NOTNAGEL, grund="Altbestand von „Port 587 mit Basic Authentication“ (entfallen): Beim Start in die "
                                     "Geheimablage gesichert und geleert, nie ohne Kopie gelöscht; die Oberfläche kennt kein Feld mehr."),
    "OAUTH_CLIENT_ID": E(OPTION, _ES),
    "OAUTH_TENANT": E(OPTION, _ES),
    "OAUTH_USER": E(OPTION, _ES),
    "OAUTH_ABSENDER": E(OPTION, _ES),
    "OAUTH_APP_AUTH": E(OPTION, _ES),
    "OAUTH_SP_ID": E(OPTION, _ES),
    "SUBMIT_PASSWORD": E(GEHEIMNIS, grund="Altbestand von „Port 587 mit Basic Authentication“ (entfallen): Beim Start in die "
                                          "Geheimablage gesichert und geleert; es gibt kein Eingabefeld mehr."),
    "SUBMIT_CLIENT_ID": E(NOTNAGEL, grund="Altbestand der entfallenen OAuth2-Anmeldung des Rückwegs: bleibt "
                                          "beim Laden und Speichern erhalten (nie still gelöscht), wird aber "
                                          "nicht mehr benutzt; die Oberfläche weist darauf hin."),
    "SUBMIT_CLIENT_SECRET": E(GEHEIMNIS, grund="Gehört zu SUBMIT_CLIENT_ID (entfallene OAuth2-Anmeldung) und "
                                               "bleibt wie dieses als Altbestand erhalten, ungenutzt."),
    "REINJECT_MODE": E(NOTNAGEL, grund="Fest `smtp` (settings_store.FIXED_KEYS): Das Relay gibt Post immer "
                                       "per SMTP zurück; die Oberfläche meldet den Wert, ändert ihn nicht."),
    "LOOP_HEADER": E(NOTNAGEL, grund="Eigene Markierung des Relays gegen Schleifen (FIXED_KEYS): Ein "
                                     "anderer Name ließe Relay und Exchange-Regel auseinanderlaufen."),
    # ── Relay: wer einliefern darf ──────────────────────────────────────────
    "SMTP_RELAY_ENABLED": E(OPTION, _ES),
    "SMTP_QUELL_NETZE": E(OPTION, _ES),
    "SMTP_QUELL_NETZE_VORBELEGT": E(ZUSTAND),
    "SMTP_PROXY_QUELLEN": E(OPTION, _ES),
    "SMTP_RELAY_LERN_NETZE": E(OPTION, "/api/relay/lernmodus"),
    "SMTP_RELAY_EXTERN_VORGABE": E(OPTION, "/api/relay/lernmodus"),
    "SMTP_RELAY_VON_ABLEHNEN": E(OPTION, "/api/relay/von-ablehnen"),
    "SUBMISSION_ENABLED": E(OPTION, "relay.html"),
    "RELAY_IDENT_DEFAULT_DOMAIN": E(OPTION, "/api/relay/identitaet"),
    "SMTP_RELAY_LERN_BIS": E(ZUSTAND),
    # ── Direktversand, DKIM, Mail-Routing ───────────────────────────────────
    "DIREKT_ENABLED": E(OPTION, "/api/direkt/einstellungen"),
    "EXO_SMARTHOST_ANNAHME": E(OPTION, "/api/exo-annahme"),
    "DIREKT_MODUS": E(OPTION, "/api/direkt/einstellungen"),
    "DIREKT_AUSSEN_IP": E(OPTION, "/api/direkt/einstellungen"),
    "DIREKT_SMARTHOST": E(OPTION, "/api/direkt/einstellungen"),
    "DIREKT_SMARTHOST_PORT": E(OPTION, "/api/direkt/einstellungen"),
    "DIREKT_SMARTHOST_USER": E(OPTION, "/api/direkt/einstellungen"),
    "DIREKT_SMARTHOST_PW": E(GEHEIMNIS, "/api/direkt/einstellungen"),
    "DIREKT_AUSSEN_IP_MESSUNG": E(ZUSTAND),
    "DIREKT_HELO": E(NOTNAGEL, grund="Fest leer (FIXED_KEYS): Der HELO-Name ist der Hostname des Relays "
                                     "(PUBLIC_HOSTNAME); ohne Hostname bleibt der Direktversand gesperrt."),
    "DKIM_DOMAINS": E(STRUKTUR, "/api/dkim/erzeugen"),
    "DKIM_WECHSEL": E(STRUKTUR, "/api/dkim/umstellen"),
    "DKIM_ALT": E(STRUKTUR, "/api/dkim/verwerfen"),
    "DOMAIN_ROUTES": E(STRUKTUR, "/api/routing/route"),
    "EXTERN_ROUTE": E(OPTION, "/api/routing/extern"),
    # ── Zertifikat (Let's Encrypt, DNS-01) ──────────────────────────────────
    "LE_DOMAIN": E(OPTION, _LE),
    "LE_EMAIL": E(OPTION, _LE),
    # Methode HTTP-01 ist eingefroren: läuft unverändert weiter, nichts Neues, Fehler werden behoben.
    "LE_METHODE": E(OPTION, _LE),
    "LE_AUTO_RENEW": E(OPTION, _LE),
    "LE_RENEW_DAYS": E(OPTION, _LE),
    "ACME_HTTP_PROXY": E(OPTION, _LE),
    "LE_LAUF": E(ZUSTAND),
    "DNS01_PROVIDER": E(OPTION, _LE),
    "DNS01_WARTEN_S": E(OPTION, _LE),
    "DNS01_IONOS_PREFIX": E(OPTION, _ALLG),
    "DNS01_IONOS_SECRET": E(GEHEIMNIS, _ALLG),
    "DNS01_AZURE_SUBSCRIPTION": E(OPTION, _ALLG),
    "DNS01_AZURE_RESOURCE_GROUP": E(OPTION, _ALLG),
    "DNS01_AZURE_ZONE": E(OPTION, _ALLG),
    "DNS01_AZURE_AUTH": E(OPTION, _ALLG),
    "DNS01_AZURE_TENANT": E(OPTION, _ALLG),
    "DNS01_AZURE_CLIENT_ID": E(OPTION, _ALLG),
    "DNS01_AZURE_CLIENT_SECRET": E(GEHEIMNIS, _ALLG),
    "DNS01_AZURE_ZERTIFIKAT": E(GEHEIMNIS, _ALLG),
    "AZURE_DNS_APP_OBJEKT_ID": E(ZUSTAND),
    "AZURE_DNS_APP_KEY_ID": E(ZUSTAND),
    "AZURE_DNS_APP_KEY_ALT": E(ZUSTAND),
    "AZURE_DNS_APP_LAUF": E(ZUSTAND),
    # ── Aktualisierung ──────────────────────────────────────────────────────
    "UPDATE_KANAL": E(OPTION, "aktualisierung.html"),
    "UPDATE_PRUEF_STUNDEN": E(OPTION, "aktualisierung.html"),
}


def nach_art(art: str) -> list[str]:
    return sorted(k for k, e in REGISTER.items() if e.art == art)
