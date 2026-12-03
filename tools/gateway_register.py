# Einordnung aller Gateway-Dateien mit SMTP-, Relay-, TLS- oder Zustellbezug.
#
# REINE DATEN: Das Gateway (tools/relay_register.py) und tests/test_gateway_register.py lesen diese
# Datei mit ast.literal_eval und führen sie nie aus. Keine Funktionsaufrufe, keine Variablen.
# Gespiegelte Dateien stehen NICHT hier, sondern in tools/driftcheck.py MIRRORED (eine Quelle je
# Tatsache). Was "Bezug" hat, bestimmt das Gateway (relay_register.MERKMALE K1–K4).
#
# status:  portiert       eigene Relay-Fassung unter `ziel`, Gateway-Änderungen von Hand nachziehen
#          bewusst_nicht  gehört nicht ins Relay (Grund)
#          offen          eingeordnet, Port/Entscheidung steht aus (Grund, bis JJJJ-MM-TT, wer);
#                         nach `bis` ist die Gateway-CI rot
# Format abgestimmt mit dem Koordinator (29.11.2026); maßgeblich ist der Kopf dieser Datei.
# Ziele unter `portiert` am 29.11.2026 inhaltlich geprüft (Relay 486aeca, Gateway f1e9cf3).
REGISTER = {
    # ── offen: Phase 1 (bis 31.12.2026, Auflage Koordinator) ──
    "app/direktversand.py":  {"status": "offen", "grund": "Phase 1 Schritt 4: nur Docker mit mta (Alex 29.11.); HELO = PUBLIC_HOSTNAME, ohne Hostname gesperrt", "bis": "2026-12-31", "wer": "Relay-Session"},
    "app/dkim_signatur.py":  {"status": "offen", "grund": "Phase 1 Schritt 2: spiegelbar nach DEFAULTS-Check", "bis": "2026-12-31", "wer": "Relay-Session"},
    "app/domain_routing.py": {"status": "offen", "grund": "Phase 1 Schritt 5: erst nach Entkopplung im Gateway", "bis": "2026-12-31", "wer": "Relay-Session"},
    "app/loop_detector.py":  {"status": "offen", "grund": "Phase 1 Schritt 2: spiegelbar", "bis": "2026-12-31", "wer": "Relay-Session"},
    "app/smtp_proxy.py":     {"status": "offen", "grund": "Phase 1 Schritt 2: spiegelbar, Anschluss in handler/main", "bis": "2026-12-31", "wer": "Relay-Session"},
    "app/smtp_acl.py":       {"status": "offen", "grund": "Phase 1 Schritt 3: im Zweifel verweigern, leere Liste = niemand (Alex 29.11.)", "bis": "2026-12-31", "wer": "Relay-Session"},
    "compose:mta":           {"status": "offen", "grund": "Phase 1 Schritt 4: Postfix-Dienst mit Spool, nur Docker-Variante", "bis": "2026-12-31", "wer": "Relay-Session"},
    # ── offen: ungeklärt, nicht geprüft ──
    "app/tls_auftrag.py":    {"status": "offen", "grund": "prüfen: blockiert die Relay-Ausstellung den POST (Mobilbrowser-Abriss wie Gateway v1.13.17)?", "bis": "2026-12-31", "wer": "Relay-Session"},
    # ── offen: Phase 2 (bis 31.03.2027, Koordinator) ──
    "app/smtp_cert.py":      {"status": "offen", "grund": "Phase 2: eigenes Listener-Zertifikat", "bis": "2027-03-31", "wer": "Relay-Session"},
    "app/relay_stats.py":    {"status": "offen", "grund": "Phase 2: Zähler je Gerät/Ziel", "bis": "2027-03-31", "wer": "Relay-Session"},
    # ── portiert (eigene Relay-Fassung) ──
    "app/handler.py":        {"status": "portiert", "ziel": "app/handler.py", "grund": "Relay-eigener Handler; Relay-Zweig (Geräteliste, STARTTLS-Lockerung) von Hand nachziehen"},
    "app/main.py":           {"status": "portiert", "ziel": "app/main.py", "grund": "Listener; STARTTLS-Lockerung (_LenientSMTP) von Hand nachziehen"},
    "app/reinject.py":       {"status": "portiert", "ziel": "app/smarthost.py", "grund": "Smarthost-Rückweg an EXO; Graph/Notbetrieb nicht"},
    "app/settings_store.py": {"status": "portiert", "ziel": "app/settings_store.py", "grund": "eigene DEFAULTS; get_bool/get_int/Phase-1-Schlüssel fehlen noch"},
    "app/config.py":         {"status": "portiert", "ziel": "app/config.py", "grund": "eigene config; SMTP_TLS_*/EXO_SMARTHOST gleichnamig halten"},
    "app/tls_cert.py":       {"status": "portiert", "ziel": "app/tls_cert.py", "grund": "eigene Fassung des Listener-Zertifikats im Relay"},
    "app/tls_acme_dns.py":   {"status": "portiert", "ziel": "app/tls_acme_dns.py", "grund": "eigene Fassung im Relay; Staging-Fix b37e4e8 in 0.2.65 nachgezogen"},
    "app/tls_erneuerung.py": {"status": "portiert", "ziel": "app/erneuerung.py", "grund": "Erneuerungsentscheidung für Anzeige und Zeitplaner (Klicktest-Befunde 03.12.2026: Relay M5, Gateway M6), Texte gleich; Relay merkt den letzten Lauf in LE_LAUF statt tls_erneuerung.json"},
    "app/tls_ausgehend.py":  {"status": "portiert", "ziel": "app/tls_vertrauen.py", "grund": "Gegenstück: ein TLS-Weg ausgehend (create_default_context, Prüfung ab Werk); Prüfregeln abgleichen"},
    "app/setup_wizard.py":   {"status": "portiert", "ziel": "app/setup_wizard.py", "grund": "EXO_SMARTHOST-Ermittlung; Rest Gateway-eigen"},
    "app/web_listener.py":   {"status": "portiert", "ziel": "app/https_weiche.py", "grund": "HTTP und HTTPS am selben Web-Port, 301 auf https:// (Klicktest M20); eigene Weiche: SSLProtocol direkt, gelesene Bytes übergeben statt start_tls"},
    "app/webui/app.py":      {"status": "portiert", "ziel": "app/webui/app.py", "grund": "eigene Oberfläche; Listener-/TLS-Teile von Hand"},
    "app/webui/deps.py":     {"status": "portiert", "ziel": "app/webui/deps.py", "grund": "eigene Fassung der Oberflächen-Abhängigkeiten im Relay"},
    "app/webui/routen/relay.py":    {"status": "portiert", "ziel": "app/webui/routen/relay.py", "grund": "Geräteliste-Oberfläche"},
    "app/webui/routen/settings.py": {"status": "portiert", "ziel": "app/webui/routen/einstellungen.py", "grund": "REINJECT_MODE/SMTP_PROXY_QUELLEN-Teile"},
    "app/webui/routen/setup.py":    {"status": "portiert", "ziel": "app/webui/routen/einrichtung.py", "grund": "EXO_SMARTHOST-Teil des Assistenten"},
    "compose:signature-gateway":    {"status": "portiert", "ziel": "docker-compose.yml", "grund": "Relay-eigener Dienst in docker-compose.yml"},
    # ── bewusst nicht ──
    "app/abnahme.py":                {"status": "bewusst_nicht", "grund": "Abnahme des Gateway-Tenant-Solls"},
    "app/acme_state.py":             {"status": "bewusst_nicht", "grund": "S/MIME über CASTLE ACME, kein Relay-Thema"},
    "app/aussenadresse.py":          {"status": "bewusst_nicht", "grund": "Relay nutzt eigenen Hostnamen als HELO (PUBLIC_HOSTNAME; Koordinator 29.11.)"},
    "app/dmarc_berichte.py":         {"status": "bewusst_nicht", "grund": "DMARC-Auswertung, Gateway-Funktion"},
    "app/einstellungen_register.py": {"status": "bewusst_nicht", "grund": "Gateway-Einstellungsregister; Relay hat eigenes"},
    "app/ews_onprem.py":             {"status": "bewusst_nicht", "grund": "Hybrid-EWS für Signaturen"},
    "app/notbetrieb_anmeldung.py":   {"status": "bewusst_nicht", "grund": "Notbetrieb nicht im Relay (Übergabe)"},
    "app/notbetrieb_bereitschaft.py":{"status": "bewusst_nicht", "grund": "Notbetrieb nicht im Relay (Übergabe)"},
    "app/notbetrieb_echtheit.py":    {"status": "bewusst_nicht", "grund": "Notbetrieb nicht im Relay (Übergabe)"},
    "app/notification.py":           {"status": "bewusst_nicht", "grund": "Admin-Mails des Gateways über Graph/587"},
    "app/smtp_submit.py":            {"status": "bewusst_nicht", "grund": "587 als Absender/IMAP APPEND für Graph++-Rückwege; Relay hat eigenes 587 in smarthost.py"},
    "app/direktversand_probe.py":    {"status": "bewusst_nicht", "grund": "hängt an Graph/reinject; Relay bekommt eine eigene schmalere Probe"},
}
