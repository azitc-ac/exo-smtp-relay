# Windows-Abgleich des Relays — reine Daten, gelesen von tests/test_windows_abgleich.py (ast.literal_eval).
#
# Das Relay läuft als Docker-Abbild UND als Windows-Dienst (windows\install.ps1). Was nur in der Docker-Fassung
# gepflegt wird, fiele sonst erst in der Windows-CI auf main auf. Dieses Register macht die Entscheidung je Funktion
# sichtbar; die Tests prüfen, dass sie getroffen ist und dass die Belege stehen.
#
# FUNKTIONEN   je Funktion des Relays: windows = portiert | bewusst_nicht | offen.
#              portiert       `beleg`: Dateien, die existieren müssen (Installer, Test)
#              bewusst_nicht  `grund` (gibt es unter Windows nicht und soll es nicht geben)
#              offen          `grund` (bekannte Lücke; wird gelistet, nicht stillschweigend geduldet)
# PORTS        je Port in docker-compose.yml (Container-Seite): Firewall-Regel in windows\install.ps1
#              (`regel` = Anzeigename der Regel) oder bewusst_nur_docker/offen mit Grund.
# ORDNER       je Host-Ordner in docker-compose.yml: die Härtung in windows\install.ps1 (`aufruf` kommt dort vor)
#              oder bewusst_nur_docker mit Grund. Ordner mit Geheimnissen brauchen die Härtung.
# EINSTELLUNGEN_BESTAND
#              alle bei Einführung dieses Registers vorhandenen Einstellungen, ohne Windows-Eintrag.
#              Eine NEUE Einstellung steht in EINSTELLUNGEN (Windows-Wirkung geprüft) — sonst ist der Test rot.
FUNKTIONEN = {
    "smtp_annahme_25": {"windows": "portiert", "beleg": ["windows/install.ps1", "tests/test_windows_upgrade_meldungen.py"]},
    "weboberflaeche": {"windows": "portiert", "beleg": ["windows/install.ps1", "tests/test_windows_upgrade_meldungen.py"]},
    "sende_identitaeten_587": {"windows": "portiert", "beleg": ["windows/install.ps1", "tests/test_windows_587.py", "app/sende_identitaeten.py"]},
    "geheimablage_schluessel": {"windows": "portiert", "beleg": ["windows/install.ps1", "tests/test_windows_587.py", "app/geheimspeicher.py"]},
    "tls_je_identitaet_587": {"windows": "portiert", "beleg": ["app/main.py", "app/sende_identitaeten.py", "tests/test_einlieferung_mit_login.py"]},
    "zertifikat_pflicht_einrichtung": {"windows": "portiert", "beleg": ["app/webui/routen/einrichtung.py", "app/webui/routen/betrieb.py", "tests/test_zertifikat_pflicht.py"]},
    "herabstufen_hinweis_identitaeten": {"windows": "portiert", "beleg": ["app/identitaet_postfach.py", "app/webui/routen/relay.py", "tests/test_identitaeten_oberflaeche.py"]},
    "ausweichports_installation": {"windows": "portiert", "beleg": ["windows/install.ps1", "tests/test_windows_ports.py", "linux/docker-installieren.sh", "tests/test_docker_installieren.py"]},
    "rueckweg_587_oauth": {"windows": "portiert", "beleg": ["app/smarthost.py", "app/oauth_app.py", "tests/test_oauth_versand.py"]},
    "exchange_anbindung_powershell": {"windows": "portiert", "beleg": ["app/exo_setup.py", "app/config.py", "windows/install.ps1"]},
    "aktualisierung": {"windows": "portiert", "beleg": ["app/update_tausch.py", "app/aktualisierung.py"]},
    "docker_update_dienst_veraltet": {"windows": "portiert", "beleg": ["app/aktualisierung.py", "app/update_auftrag.py", "tests/test_helfer_veraltet.py"]},
    "docker_update_per_knopf": {"windows": "bewusst_nicht", "grund": "Das Update unter Windows tauscht das Paket im Installationsordner (update_tausch); Abbilder und Compose-Datei gibt es dort nicht"},
    "compose_datei_mitliefern": {"windows": "bewusst_nicht", "grund": "Es gibt unter Windows keine Compose-Datei; der Installer legt Dienst, Firewall und Rechte selbst an"},
    "direktversand_postfix": {"windows": "bewusst_nicht", "grund": "Der Direktversand braucht den Postfix-Container und ist nur in der Docker-Fassung enthalten (README)"},
    "letsencrypt_http01": {"windows": "bewusst_nicht", "grund": "certbot gibt es für Windows nicht mehr (le_certbot.py), die Erneuerung über HTTP-01 ist dort abgeschaltet (erneuerung.py); Windows nutzt DNS-01 oder ein eingespieltes PFX"},
}

PORTS = {
    25: {"windows": "portiert", "regel": "EXO SMTP Relay - SMTP 25"},
    587: {"windows": "portiert", "regel": "EXO SMTP Relay - SMTP 587"},
    8080: {"windows": "portiert", "regel": "EXO SMTP Relay - Web"},
    80: {"windows": "bewusst_nur_docker", "grund": "nur für Let's Encrypt über HTTP-01; unter Windows gibt es HTTP-01 nicht (siehe FUNKTIONEN letsencrypt_http01)"},
}

ORDNER = {
    "./data": {"windows": "portiert", "aufruf": "Set-RelayDataAcl -Pfad $dataDir"},
    "./schluessel": {"windows": "portiert", "aufruf": "Set-RelaySchluesselAcl -InstallDir $InstallDir"},
    "./data/mta": {"windows": "bewusst_nur_docker", "grund": "liegt in data\\ und ist dort mitgehärtet; der Postfix-Container gehört nur zur Docker-Fassung"},
}

EINSTELLUNGEN = {
    "LOG_DEBUG_BIS": {"windows": "kein_bezug", "grund": "Zeitpunkt in den Einstellungen, bis zu dem die Protokollstufe DEBUG gilt"},
    "SUBMISSION_ENABLED": {"windows": "portiert", "grund": "Port 587 hat eine Firewall-Regel (PORTS); der Listener läuft im selben Dienst"},
    "RELAY_IDENT_DEFAULT_DOMAIN": {"windows": "kein_bezug", "grund": "Vorauswahl in der Oberfläche"},
    "AENDERUNGEN_RETENTION_DAYS": {"windows": "kein_bezug", "grund": "Frist in der eigenen Datenbank, auf jedem System gleich"},
    "SMTP_RELAY_VON_ABLEHNEN": {"windows": "kein_bezug", "grund": "Prüfung im Mailfluss, auf jedem System gleich"},
    "EINRICHTUNG_VON_HAND": {"windows": "kein_bezug", "grund": "Weg durch den Assistenten, auf jedem System gleich"},
    "CONNECTOR_VON_HAND": {"windows": "kein_bezug", "grund": "Angabe im Assistenten, auf jedem System gleich"},
    "STOERUNG_AN": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "STOERUNG_EMPFAENGER": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "STOERUNG_HOST": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "STOERUNG_PORT": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "STOERUNG_USER": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "STOERUNG_PW": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "STOERUNG_ABSENDER": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "STOERUNG_STAND": {"windows": "kein_bezug", "grund": "Versand und Zustand im Dienst selbst (stoermeldung.py), auf jedem System gleich"},
    "SMTP_MAX_EMPFAENGER": {"windows": "kein_bezug", "grund": "Grenze im Listener selbst, auf jedem System gleich"},
    "SMTP_MAX_VERBINDUNGEN": {"windows": "kein_bezug", "grund": "Grenze im Listener selbst, auf jedem System gleich"},
    "SMTP_MAX_JE_ADRESSE": {"windows": "kein_bezug", "grund": "Grenze im Listener selbst, auf jedem System gleich"},
}

EINSTELLUNGEN_BESTAND = [
    "ACME_HTTP_PROXY", "ADMIN_PASSWORD_HASH", "ADRESSEN_ZUSAETZLICH", "APP_EIGEN", "APP_NAME", "APP_OBJECT_ID",
    "APP_SP_ID", "AUTH_CERT_LAUF", "AUTH_KEY_ALT", "AUTH_KEY_ID", "AZURE_APP_CREATED", "AZURE_DNS_APP_KEY_ALT",
    "AZURE_DNS_APP_KEY_ID", "AZURE_DNS_APP_LAUF", "AZURE_DNS_APP_OBJEKT_ID", "BOOTSTRAP_CLIENT_ID",
    "BOOTSTRAP_REDIRECT_URIS", "CLIENT_ID", "DIREKT_AUSSEN_IP", "DIREKT_AUSSEN_IP_MESSUNG", "DIREKT_ENABLED",
    "DIREKT_HELO", "DIREKT_MODUS", "DIREKT_SMARTHOST", "DIREKT_SMARTHOST_PORT", "DIREKT_SMARTHOST_PW",
    "DIREKT_SMARTHOST_USER", "DKIM_ALT", "DKIM_DOMAINS", "DKIM_WECHSEL", "DNS01_AZURE_AUTH", "DNS01_AZURE_CLIENT_ID",
    "DNS01_AZURE_CLIENT_SECRET", "DNS01_AZURE_RESOURCE_GROUP", "DNS01_AZURE_SUBSCRIPTION", "DNS01_AZURE_TENANT",
    "DNS01_AZURE_ZERTIFIKAT", "DNS01_AZURE_ZONE", "DNS01_IONOS_PREFIX", "DNS01_IONOS_SECRET", "DNS01_PROVIDER",
    "DNS01_WARTEN_S", "DOMAIN_ROUTES", "EXO_ABFRAGE_AN", "EXO_CONNECTOR_CREATED", "EXO_CONNECTOR_LAUF", "EXO_PORT",
    "EXO_SMARTHOST", "EXO_SMARTHOST_ANNAHME", "EXO_SUBMIT_MODE", "EXTERN_ROUTE", "GATEWAY_NAME", "LE_AUTO_RENEW",
    "LE_DOMAIN", "LE_EMAIL", "LE_LAUF", "LE_METHODE", "LE_RENEW_DAYS", "LOG_LEVEL", "LOG_RETENTION_DAYS", "LOG_TIMEZONE",
    "LOOP_HEADER", "OAUTH_ABSENDER", "OAUTH_APP_AUTH", "OAUTH_CLIENT_ID", "OAUTH_SP_ID", "OAUTH_TENANT", "OAUTH_USER",
    "PUBLIC_HOSTNAME", "RECHTE_HERABGESTUFT", "RECHTE_LAUF", "RECHTE_LESEGRUPPE", "RECHTE_MESSUNG", "RECHTE_WIRKSAM",
    "REINJECT_MODE", "SESSION_SECRET", "SETUP_COMPLETE", "SMTP_ARBEITER", "SMTP_PROXY_QUELLEN", "SMTP_QUELL_NETZE",
    "SMTP_QUELL_NETZE_VORBELEGT", "SMTP_RELAY_ENABLED", "SMTP_RELAY_EXTERN_VORGABE", "SMTP_RELAY_LERN_BIS",
    "SMTP_RELAY_LERN_NETZE", "SUBMIT_CLIENT_ID", "SUBMIT_CLIENT_SECRET", "SUBMIT_HOST", "SUBMIT_PASSWORD", "SUBMIT_PORT",
    "SUBMIT_USER", "TENANT_DOMAIN", "TENANT_ID", "TESTMAIL_LAUF", "UPDATE_KANAL", "UPDATE_PRUEF_STUNDEN", "WEBUI_USERNAME"
]
