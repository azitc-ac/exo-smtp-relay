# Einordnung aller Gateway-Dateien mit SMTP-, Relay-, TLS- oder Zustellbezug.
#
# REINE DATEN: Das Gateway (tools/relay_register.py) und tests/test_gateway_register.py lesen diese
# Datei mit ast.literal_eval und führen sie nie aus. Keine Funktionsaufrufe, keine Variablen.
# Gespiegelte Dateien stehen NICHT hier, sondern in tools/driftcheck.py MIRRORED (eine Quelle je
# Tatsache). Was "Bezug" hat, bestimmt das Gateway (relay_register.MERKMALE K1–K4).
#
# status:  portiert       eigene Relay-Fassung unter `ziel`, Gateway-Änderungen von Hand nachziehen
#          bewusst_nicht  gehört nicht ins Relay (Grund)
#          offen          im Relay nicht vorhanden (Grund)
# Maßgeblich für das Format ist der Kopf dieser Datei.
REGISTER = {
    "app/sende_identitaeten.py": {"status": "portiert", "ziel": "app/sende_identitaeten.py", "grund": "Sende-Identitäten: Einlieferung auf Port 587 mit eigenem Login, nur der Hash gespeichert, Anmelde-Bremse"},
    # ── offen ──
    "app/notbetrieb.py":     {"status": "bewusst_nicht", "grund": "Exchange-Schatten für den Notbetrieb: gehört nicht ins Relay, es hat keinen Notbetrieb"},
    "app/notbetrieb_eingang.py": {"status": "bewusst_nicht", "grund": "Annahme von außen im Notfall: gehört zum Notbetrieb, den das Relay nicht hat"},
    "app/web_proxys.py":     {"status": "bewusst_nicht", "grund": "Vertraute Proxys vor der Weboberfläche: die Oberfläche des Relays ist nur im lokalen Netz erreichbar, ein Proxy davor entfällt"},
    "app/tls_auftrag.py":    {"status": "offen", "grund": "Zertifikatsausstellung als Hintergrundauftrag: im Relay nicht enthalten"},
    "app/smtp_cert.py":      {"status": "offen", "grund": "eigenes Listener-Zertifikat fehlt im Relay"},
    "app/eingang_connector.py": {"status": "offen", "grund": "tägliche Prüfung, ob der Eingangs-Connector noch zum TLS-Zertifikat passt: im Relay nicht enthalten, dort liest exo_setup.py ihn nur bei der Einrichtung"},
    "app/relay_stats.py":    {"status": "offen", "grund": "Zähler je Gerät/Ziel fehlen im Relay"},
    "app/arbeiter_pool.py":  {"status": "offen", "grund": "Arbeiterpool für eingelieferte Mails: im Relay nicht enthalten, die Übergabe läuft über den Standard-Executor"},
    # ── portiert (eigene Relay-Fassung) ──
    "app/aenderungen_routen.py": {"status": "portiert", "ziel": "app/aenderungen_routen.py", "grund": "Änderungsprotokoll: eigene Tabelle, das Relay hat andere Routen"},
    "app/exo_erkennung.py":  {"status": "portiert", "ziel": "app/exo_quelle.py", "grund": "eigene Fassung: Erkennung von Exchange Online an Name und Client-Zertifikat gegen smtp_clientzert_wurzeln.pem"},
    "app/scheduler.py":      {"status": "portiert", "ziel": "app/scheduler.py", "grund": "eigene Fassung mit zwei Takten (Postfachliste, Zertifikat, Aufräumen); Berichte und S/MIME-Lebenszyklus des Gateways gehören nicht ins Relay"},
    "app/domain_routing.py": {"status": "portiert", "ziel": "app/direktweg.py", "grund": "Entscheidung je Empfänger über den gespiegelten routing_kern.py; Relay-Nähte in direktweg.aufteilen, Ziele nur exo und direkt"},
    "compose:mta":           {"status": "portiert", "ziel": "docker-compose.yml", "grund": "Postfix-Dienst mit Spool, nur Docker-Variante"},
    "app/smtp_acl.py":       {"status": "portiert", "ziel": "app/smtp_acl.py", "grund": "eigene Fassung: Netze der Geräte als Vorfilter, im Zweifel verweigern"},
    "app/smtp_senden.py":    {"status": "portiert", "ziel": "app/smtp_senden.py", "grund": "eigene Fassung: gleiche Regel (sendmail-Rückgabe immer auswerten), aber ohne stats/ContextVar — liefert die Abgelehnten als Rückgabewert, der Relay-Handler bucht sie in der Empfänger-Bilanz; fängt zusätzlich SMTPRecipientsRefused (alle abgelehnt, 421) ab"},
    "app/ablehnung.py":      {"status": "portiert", "ziel": "app/ablehnung.py", "grund": "eigene Fassung: gleiche Auflagen (5xx, nie an <>, nie auf Auto-Submitted, ein Bericht je Mail), zusätzlich nur an die geprüfte Absenderdomäne des Tenants; Zustellung über direktweg/smarthost statt handler._send_ndr"},
    "app/handler.py":        {"status": "portiert", "ziel": "app/handler.py", "grund": "Relay-eigener Handler; Relay-Zweig (Geräteliste, STARTTLS-Lockerung) von Hand nachziehen"},
    "app/main.py":           {"status": "portiert", "ziel": "app/main.py", "grund": "Listener; STARTTLS-Lockerung (_LenientSMTP) von Hand nachziehen"},
    "app/reinject.py":       {"status": "portiert", "ziel": "app/smarthost.py", "grund": "Smarthost-Rückweg an EXO; Graph/Notbetrieb nicht"},
    "app/settings_store.py": {"status": "portiert", "ziel": "app/settings_store.py", "grund": "eigene DEFAULTS; get_bool/get_int und die Schlüssel der offenen Module fehlen"},
    "app/config.py":         {"status": "portiert", "ziel": "app/config.py", "grund": "eigene config; SMTP_TLS_*/EXO_SMARTHOST gleichnamig halten"},
    "app/tls_cert.py":       {"status": "portiert", "ziel": "app/tls_cert.py", "grund": "eigene Fassung des Listener-Zertifikats im Relay"},
    "app/tls_acme_dns.py":   {"status": "portiert", "ziel": "app/tls_acme_dns.py", "grund": "eigene Fassung im Relay, Staging-Korrektur des Gateways enthalten"},
    "app/tls_erneuerung.py": {"status": "portiert", "ziel": "app/erneuerung.py", "grund": "Erneuerungsentscheidung für Anzeige und Zeitplaner in beiden Produkten, Texte gleich; Relay merkt den letzten Lauf in LE_LAUF statt tls_erneuerung.json"},
    "app/tls_ausgehend.py":  {"status": "portiert", "ziel": "app/tls_vertrauen.py", "grund": "Gegenstück: ein TLS-Weg ausgehend (create_default_context, Prüfung ab Werk); Prüfregeln abgleichen"},
    "app/setup_wizard.py":   {"status": "portiert", "ziel": "app/setup_wizard.py", "grund": "EXO_SMARTHOST-Ermittlung; Rest Gateway-eigen"},
    "app/web_listener.py":   {"status": "portiert", "ziel": "app/https_weiche.py", "grund": "HTTP und HTTPS am selben Web-Port, 301 auf https://; eigene Weiche: SSLProtocol direkt, gelesene Bytes übergeben statt start_tls"},
    "app/webui/app.py":      {"status": "portiert", "ziel": "app/webui/app.py", "grund": "eigene Oberfläche; Listener-/TLS-Teile von Hand"},
    "app/webui/deps.py":     {"status": "portiert", "ziel": "app/webui/deps.py", "grund": "eigene Fassung der Oberflächen-Abhängigkeiten im Relay"},
    "app/webui/routen/relay.py":    {"status": "portiert", "ziel": "app/webui/routen/relay.py", "grund": "Geräteliste-Oberfläche"},
    "app/webui/routen/settings.py": {"status": "portiert", "ziel": "app/webui/routen/einstellungen.py", "grund": "REINJECT_MODE/SMTP_PROXY_QUELLEN-Teile"},
    "app/webui/routen/setup.py":    {"status": "portiert", "ziel": "app/webui/routen/einrichtung.py", "grund": "EXO_SMARTHOST-Teil des Assistenten"},
    "compose:signature-gateway":    {"status": "portiert", "ziel": "docker-compose.yml", "grund": "Relay-eigener Dienst in docker-compose.yml"},
    "app/graph_reinject.py": {"status": "bewusst_nicht", "grund": "Zustellung über Graph sendMail: das Relay hat keinen Graph-Weg, die Zustellung läuft über Smarthost, Direktversand oder 587 mit OAuth"},
    # ── bewusst nicht ──
    "app/abnahme.py":                {"status": "bewusst_nicht", "grund": "Abnahme des Gateway-Tenant-Solls"},
    "app/acme_state.py":             {"status": "bewusst_nicht", "grund": "S/MIME über CASTLE ACME, kein Relay-Thema"},
    "app/einrichtung_hub.py":        {"status": "bewusst_nicht", "grund": "Einrichtungsdaten an den Hub: das Relay hat keine Hub-Anbindung"},
    "app/aussenadresse.py":          {"status": "bewusst_nicht", "grund": "Relay nutzt eigenen Hostnamen als HELO (PUBLIC_HOSTNAME)"},
    "app/dmarc_berichte.py":         {"status": "bewusst_nicht", "grund": "DMARC-Auswertung, Gateway-Funktion"},
    "app/einstellungen_register.py": {"status": "bewusst_nicht", "grund": "Gateway-Einstellungsregister; Relay hat eigenes"},
    "app/ews_onprem.py":             {"status": "bewusst_nicht", "grund": "Hybrid-EWS für Signaturen"},
    "app/ews_organisation.py":       {"status": "bewusst_nicht", "grund": "Hybrid-EWS für Signaturen, mehrere Exchange-Organisationen"},
    "app/notbetrieb_anmeldung.py":   {"status": "bewusst_nicht", "grund": "Notbetrieb gehört nicht zum Relay"},
    "app/notbetrieb_bereitschaft.py":{"status": "bewusst_nicht", "grund": "Notbetrieb gehört nicht zum Relay"},
    "app/notbetrieb_echtheit.py":    {"status": "bewusst_nicht", "grund": "Notbetrieb gehört nicht zum Relay"},
    "app/notbetrieb_direktversand.py": {"status": "bewusst_nicht", "grund": "Notbetrieb gehört nicht zum Relay"},
    "app/notbetrieb_schluessel.py":  {"status": "bewusst_nicht", "grund": "Notbetrieb gehört nicht zum Relay"},
    "app/webui/routen/notbetrieb.py": {"status": "bewusst_nicht", "grund": "Notbetrieb gehört nicht zum Relay"},
    "app/notification.py":           {"status": "bewusst_nicht", "grund": "Admin-Mails des Gateways über Graph/587"},
    "app/ausgang.py":                {"status": "bewusst_nicht", "grund": "Abrufe aus fremden S/MIME-Zertifikaten; das Relay wertet keine aus"},
    "app/tenant_kopf.py":            {"status": "bewusst_nicht", "grund": "Tenant-Kennung der Post aus dem Gateway-Connector; das Relay nimmt keine Post nach Tenant an"},
    "app/pfade.py":                  {"status": "bewusst_nicht", "grund": "Ordner aus Adressen im S/MIME-Speicher; das Relay hat keinen"},
    "app/adress_abgleich.py":        {"status": "bewusst_nicht", "grund": "führt Adressen aus der Exchange-Postfachliste nach; das Relay liest keine"},
    "app/smtp_submit.py":            {"status": "bewusst_nicht", "grund": "587 als Absender/IMAP APPEND für Graph++-Rückwege; Relay hat eigenes 587 in smarthost.py"},
    "app/direktversand_probe.py":    {"status": "bewusst_nicht", "grund": "hängt an Graph/reinject des Gateways"},
}
