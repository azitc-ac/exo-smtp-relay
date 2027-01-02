# Changelog — EXO SMTP Relay

## 0.8.1-beta.13 — 2027-01-02 — Python-Pakete: neuer Stand innerhalb der Linie

- **Relay (Windows und Docker):** 19 Python-Pakete auf den neuesten Stand ihrer Linie, darunter cryptography 50.0.2 (mit OpenSSL 4.0.3), msal 1.40.0, starlette 1.11.2 und FastAPI 0.139.2. Dieselben Fassungen wie im Gateway
- Installiert wird weiterhin nur mit geprüften Prüfsummen

**Zu tun:** nichts. Das Update bringt die Pakete mit.

## 0.8.1-beta.12 — 2027-01-02 — Versand-Container auf Alpine 3.22.8

- **Versand-Container:** neuer Stand von `alpine:3.22` (Alpine 3.22.8) mit den Updates seit dem letzten Bau. Postfix bleibt 3.10.15

**Zu tun:** nichts. Das Update bringt das neue Abbild mit.

## 0.8.1-beta.11 — 2027-01-02 — Betriebssystem: automatische Updates und Docker-Engine genauer

- **Betriebssystem:** Der Hinweis zu den automatischen Updates nennt jetzt ihren Umfang: ab Werk Sicherheitsupdates und Punktversionen von Debian. Kommt die Docker-Engine aus der Paketquelle von Docker, sagt das Relay, dass die automatischen Updates sie nicht erfassen, und wie du sie einspielst.
- **Versand-Container:** Er meldet zusätzlich die Fassung von Alpine und des Postfix-Pakets. Der Start von Postfix hängt davon nicht ab.

**Zu tun:** nichts. Die neuen Angaben erscheinen nach dem Update, spätestens nach sechs Stunden.

## 0.8.1-beta.10 — 2026-12-31 — Sichtbares „Von“ prüfen, Absender und Empfänger je Gerät begrenzen

- **Neu: Das Relay prüft das sichtbare „Von“ jeder Mail eines Geräts.** Trägt es eine Domäne, die nicht zu deinem Tenant gehört, oder fehlt es, meldet die Übersicht das mit Gerät und Domäne. Die Mail kommt weiter an. Unter Geräte → „Mails mit fremder Absenderdomäne im Von ablehnen“ lehnt das Relay solche Mails ab, das Gerät bekommt dann die Antwort `550 5.7.1`. Ab Werk ist der Schalter aus. Bei mehreren Adressen im „Von“ müssen alle passen, Subdomänen zählen wie beim Absender als eigene Domäne nur, wenn sie zum Tenant gehören
- **Neu: Absender und Empfänger je Gerät begrenzen.** In der Geräteliste hat jedes Gerät die Felder „Nur diese Absender“ und „Nur an diese Empfänger“, je mit Adressen oder `@domäne`. „Nur diese Absender“ gilt für den Absender und für das sichtbare „Von“: Ein Scanner mit `scan@…` kann dann nicht im Namen einer anderen Person senden. Passt ein Empfänger nicht, lehnt das Relay die ganze Mail ab. Leere Felder begrenzen nichts. Unter „Abgewiesen“ steht der Grund, und „Zum Feld“ führt zur Einstellung
- **Automatische Sicherung, OneDrive und Dropbox:** Unter Windows scheiterten „Rücksicherung proben“ und das Holen einer Sicherung vom Ziel mit einem internen Fehler. Jetzt gelingen sie.

**Zu tun:** Es ist nichts zu tun. Bestehende Geräte senden wie bisher: Der Schalter ist aus, und die Felder sind leer. Sieh nach dem Update in der Übersicht nach, ob ein Gerät ein fremdes „Von“ zeigt, bevor du den Schalter einschaltest. Gehst du auf eine ältere Fassung zurück, gelten Schalter und Listen dort nicht, und deine Geräte senden wieder ohne diese Grenzen. Gespeichert bleiben sie und wirken nach dem nächsten Update wieder.

## 0.8.1-beta.8 — 2026-12-31 — Automatische Sicherung: ohne Anmeldung nur die Anmeldung

- **Automatische Sicherung:** Ohne Anmeldung antwortet jede Schnittstelle der automatischen Sicherung mit der Anmeldung, auch für ein Ziel, das diese Fassung nicht anbietet. Bisher verriet die Antwort ohne Anmeldung, dass es das Ziel nicht gibt.

**Zu tun:** Es ist nichts zu tun.

## 0.8.1-beta.7 — 2026-12-31 — Automatische Sicherung in einen Ordner unter Windows

- **Automatische Sicherung, Ziel Ordner:** Unter Windows scheiterte jede Sicherung mit „Die Sicherung ließ sich nicht in den Ordner schreiben: Bad file descriptor“. Das Relay schreibt die Datei vor dem Umbenennen fest auf die Platte, und Windows erlaubt das nur über eine zum Schreiben geöffnete Datei. Jetzt gelingt es.

**Zu tun:** Es ist nichts zu tun. Die nächste Sicherung läuft wieder.

## 0.8.1-beta.6 — 2026-12-31 — Automatische Sicherung: nicht angebotenes Ziel fällt nicht still aus

- **Automatische Sicherung:** Ist ein Ziel gespeichert, das diese Fassung nicht anbietet, scheitert die tägliche Sicherung mit genau diesem Grund und erscheint als Störung, statt still auszufallen. Unter *Ändern* wählst du ein anderes Ziel. Was am alten Ziel liegt, bleibt dort.

**Zu tun:** Nur wenn die Sicherung mit diesem Grund scheitert: unter *Ändern* ein anderes Ziel wählen.

## 0.8.1-beta.4 — 2026-12-30 — Automatische Sicherung

- **Update & Backup → Backup → Automatische Sicherung:** Das Relay legt jeden Tag ein Backup an, verschlüsselt es mit deinem Kennwort und bringt es an einen anderen Ort: in dein OneDrive, deine Dropbox oder einen Ordner. Es bleiben die letzten 30 Tage und je Monat eine, 12 Monate lang. Ab Werk ist das ausgeschaltet
- „Rücksicherung proben“ holt die neueste Sicherung und prüft sie mit dem Kennwort, das du eintippst. Am laufenden Stand ändert sich nichts
- Scheitert die Sicherung oder fehlen am Ziel Dateien, meldet es die Störungsmail
- „Backup wiederherstellen“ nimmt auch die verschlüsselten Dateien der automatischen Sicherung an

**Zu tun:** Es ist nichts zu tun. Willst du die Sicherung nutzen, schalte sie ein und bewahre das Kennwort außerhalb des Servers auf. Ohne es lässt sich keine Sicherung öffnen.

## 0.8.1-beta.3 — 2026-12-30 — Protokollstufe DEBUG endet nach 24 Stunden von selbst

- **Einstellungen → Allgemein → Betrieb, Protokollstufe:** DEBUG ist zur Fehlersuche gedacht und füllt den Datenträger. Nach 24 Stunden gilt von selbst wieder INFO. Bis wann DEBUG läuft, steht neben dem Feld, der Rücksprung unter Protokolle → Änderungen. Steht dein Relay schon auf DEBUG, beginnen die 24 Stunden mit diesem Update
- Bei DEBUG fehlen jetzt die Meldungen der Bibliotheken asyncio, httpcore, msal und urllib3. Sie füllten die Datei und halfen bei der Fehlersuche nicht. Ihre Warnungen bleiben

**Zu tun:** Es ist nichts zu tun.

## 0.8.1-beta.2 — 2026-12-29 — „Vorschau“ statt „Preview“

- Funktionen, die noch nicht überall erprobt sind, tragen jetzt das Kennzeichen „Vorschau“. Bisher stand dort „Preview“.

**Zu tun:** Es ist nichts zu tun.

## 0.8.1-beta.1 — 2026-12-26 — Störungen per Mail, Einrichtung ohne Microsoft-Anmeldung, Suche in der Übersicht

- **Neu: Störungen per Mail melden.** Einstellungen → Allgemein → „Störungen per Mail melden“: Das Relay schreibt dir, wenn die Zustellung an Exchange gestört ist, Postfachadressen fehlen, das Relay länger als eine Stunde ausgeschaltet ist, das TLS-Zertifikat abläuft oder der Speicher knapp wird, und noch einmal, wenn es behoben ist. Trag dort einen zweiten Mailserver außerhalb deines Tenants ein, sonst kommt die Meldung bei einer gestörten Zustellung nicht an. Ab Werk ist die Meldung aus
- **Neu: Einrichtung ohne Microsoft-Anmeldung bis zum Ende.** In Schritt 3 wählst du „Ohne Anmeldung von Hand einrichten“, trägst Smarthost und Domänen ein und bekommst in Schritt 4 den Befehl für den Connector fertig zum Kopieren. Bisher blieben beide Schritte offen, und den Smarthost musstest du unter Einstellungen suchen
- **Neu: Die Übersicht ist schon vor dem Abschluss der Einrichtung erreichbar.** So siehst du beim ersten Gerät, was ankommt. Fehlt zum Abschließen noch das TLS-Zertifikat, steht das jetzt vorher in Schritt 6
- **Neu: Einlieferungen in der Übersicht durchsuchen.** Such nach Gerät, Absender, Empfänger oder Betreff, zeig nur Fehler, und blättere mit „Ältere anzeigen“ weiter. Bisher standen dort nur die letzten 25 Mails
- **Seite Aktualisierung:** „Neustart des Hosts nötig“ sagt jetzt, dass die Updates schon installiert sind und erst nach dem Neustart wirken, welche Pakete betroffen sind und seit wann der Neustart aussteht. Bei ausgeschalteten Sicherheitsupdates und voller Platte steht dabei, was zu tun ist

**Zu tun:** Es ist nichts zu tun.

## 0.8.0 — 2026-12-25 — Stable: Übersicht sagt, ob alles läuft; Protokoll der Änderungen; keine verlorenen Mails bei Geräten ohne Date und Message-ID

Diese Fassung enthält alles seit 0.7.0. Eine Aktualisierung ist empfohlen, zeitnah bei Geräten, die keine `Message-ID` mitschicken, etwa Alarmmeldern: Dort konnte eine zweite gleiche Mail verloren gehen.

- **Neu: Die Übersicht (bisher „Dashboard“) sagt in der ersten Zeile, ob Post angenommen und zugestellt wird.** „Alles in Ordnung“ steht dort nur, wenn die letzte Zustellung gelungen und keinen Tag alt ist. Hinweise liegen darunter in einem Kasten
- **Neu: Die Übersicht nennt bei jeder Einlieferung den Namen des Geräts, und die Seite „Geräte“ sagt, was am Gerät einzustellen ist.** Schritt 3 der Einrichtung zählt auf, was ohne Microsoft-Anmeldung von Hand nötig ist
- **Neu: Protokolle → Änderungen zeigt, wer wann was geändert hat.** Einstellungen, Geräte und Sende-Identitäten stehen dort mit altem und neuem Wert, dazu Anmeldungen und Aktionen in Microsoft 365. Kennwörter und Schlüssel sind verdeckt. Einträge bleiben 365 Tage, einstellbar unter Einstellungen → Allgemein → Betrieb; ein eingespieltes Backup löscht sie nicht
- **Neu: Nach dem Wiederherstellen eines Backups startest du das Relay mit „Jetzt neu starten“ neu.** Den Befehl für die Konsole brauchst du nur noch, wenn das nicht klappt
- **Preview: Azure DNS einrichten geht auch, wenn die Zone in einem anderen Tenant liegt als dein Konto.** Unter Einstellungen → Allgemein → DNS-Provider → Azure DNS gibst du dessen Tenant-ID oder Domäne an. Der Weg ist noch nicht in allen Umgebungen erprobt; prüfe danach, ob das Zertifikat ausgestellt wird
- **Behoben: Mails konnten verloren gehen, wenn ein Gerät ohne `Date` und `Message-ID` innerhalb einer Stunde zweimal genau dieselbe Mail schickte, etwa ein Alarmmelder.** Das Relay hielt die zweite für eine Wiederholung, antwortete `250` und stellte sie nicht zu. Jetzt stellt es sie zu. Echte Wiederholungen erkennt es weiter an diesen Kopfzeilen und nennt sie in der Übersicht
- **Behoben: Mails mit rohen Umlauten in der Betreffzeile, wie sie ältere Kopierer schreiben, lehnte das Relay mit `500` ab.** Der Scan kam nicht an, und die Übersicht zeigte nichts. Jetzt kommen sie an. Ein Fehler im Relay selbst steht künftig in der Übersicht, und das Gerät bekommt `451` zum Wiederholen
- **Behoben: Port 25 bot nach STARTTLS eine Anmeldung an, die immer mit `535` scheiterte.** Geräte mit gespeicherten Zugangsdaten konnten deshalb nicht senden, und nichts zeigte es an. Die Anmeldung wird dort nicht mehr angeboten. Versucht ein Gerät sie trotzdem, sagt die Übersicht, was am Gerät zu ändern ist
- **Behoben: Hat eine deiner Domänen kein einziges Postfach in Exchange Online, sondern nur im lokalen Exchange, bekamen ihre Geräte 550, und Post an sie nahm den Weg für externe Empfänger.** Geräte mit „nur intern“ erreichen jetzt auch Postfächer im lokalen Exchange. Einen Eintrag wie `@example.com` unter „Adressen von Hand“ brauchst du dafür nicht mehr
- **Behoben: Lehnt Exchange nur einen Teil der Empfänger ab, konnte der `Unzustellbarkeitsbericht` an den Absender scheitern.** Das geschah, wenn eine Kopfzeile der Mail rohe Umlaute enthielt, wie sie manche älteren Geräte schreiben. Die übrigen Empfänger bekamen die Mail, der Absender erfuhr nichts. Scheitert ein Bericht, sagt es jetzt die Übersicht
- **Behoben: „Connector nachziehen“ löschte die öffentliche IP, wenn das Feld leer war.** Das Feld zeigt jetzt die eingetragene IP, und der Wechsel auf die Erkennung am Zertifikat fragt nach
- **Behoben: Ein abgelaufenes TLS-Zertifikat ließ sich hochladen und ersetzte das gültige.** Es wird jetzt abgelehnt
- **Behoben: Unter „Betrieb“ ließen sich eine negative Aufbewahrung und eine erfundene Zeitzone speichern, unter „Adressen von Hand“ Text, der keine Adresse ist.** Bei einer negativen Aufbewahrung leerte der tägliche Aufräumlauf die Liste der Mails. Die Seite nennt jetzt den Fehler und speichert nichts, und ein schon gespeicherter unbrauchbarer Wert gilt als Vorgabe (30 Tage)
- **Behoben: Waren die `Geräte` in zwei Fenstern offen, schrieb das ältere beim Speichern alte Werte zurück, auch „Darf extern senden“.** Gespeichert wird nur noch, was du geändert hast. Trägst du ein Gerät ein, das es schon gibt, sagt es die Seite
- **Geändert: Die Geräte stehen nur noch auf der Seite „Geräte“ (bisher „Relay“), dort mit ihren Zahlen für den gewählten Zeitraum.** Ein Vermerk zeigt, welche seit 90 Tagen nicht genutzt wurden
- **Geändert: Die Kacheln der Übersicht zählen nur noch Post von Geräten und Logins, nicht mehr die aus Exchange Online (Smarthost-Modus).** Nimmt dein Relay Post aus Exchange Online an, sinken die Zahlen; diese Post steht im Hinweis „Sonderbetrieb“
- **Geändert: Einstellungen übersichtlicher.** Lastgrenzen, „Exchange Online als Absender“ und „Vorgeschaltete Firewall“ sind eigene Karten unter Erweitert, Mail-Routing und DKIM erscheinen mit dem Direktversand. Für App und Connector siehst du auf einen Blick, ob sie eingerichtet sind
- **Geändert: „Rückweg“ heißt „Zustellung an Exchange“, „Extern erlaubt“ heißt „Darf extern senden“, „herabstufen“ heißt „auf Leserechte zurücksetzen“.** „Update & Backup“ fasst Aktualisierung und Backup zusammen, alte Adressen gelten weiter
- **Geändert: Der Bericht über nicht zustellbare Post ist für Mitarbeiter verständlich.** Er nennt den Betreff der Mail, sagt in Worten, was los ist („Diese Adresse gibt es dort nicht.“) und was zu tun ist. Der Fehlercode steht darunter für die IT. Bisher stand dort „an alle übrigen zugestellt“, auch wenn das Gerät es bei anderen Empfängern noch versuchte. Er rät passend zum Grund, etwa bei vollem Postfach oder zu großer Mail
- **Geändert: Unter `Abgewiesen` stehen jetzt auch Geräte aus privaten Netzen, die nicht unter „Erlaubte Netze“ eingetragen sind.** „Übernehmen“ trägt das Gerät ein und lässt seine Adresse zu. Adressen aus dem Internet erscheinen dort weiterhin nicht
- **Geändert: Der `Lernmodus` nimmt nur noch gültige Bereiche bis zur Größe /8 und 1 bis 120 Minuten an.** Bisher startete er auch mit unlesbaren Angaben und öffnete auf Wunsch jedes Netz
- **Geändert: Die Antwort an ein abgewiesenes Gerät nennt den Grund: gesperrt, Relay ausgeschaltet oder nicht eingetragen.** Eine zu große Mail (über 32 MB) steht jetzt im Mail-Protokoll
- **Geändert: `Smarthost-Adresse`, Port und Adressen von Hand werden beim Speichern geprüft**
- **Geändert: Schritt 4 der Einrichtung bleibt offen, bis die App auf Leserechte zurückgesetzt ist.** Bisher stand dort schon vorher „Eingerichtet“. Auch der Abschluss zeigt so lange „Schritt 4 offen“. Schritt 3 nennt die nötige Rolle: Globaler Administrator
- **Geändert: „Smarthost testen“ sagt in Worten, was los ist: Name nicht gefunden, keine Antwort, Verbindung abgelehnt.**
- **Geändert: `Senden wie dieses Gerät` heißt bei der Testmail jetzt, was bisher „Regeln von Gerät“ hieß.** Nach einer geglückten Testmail zeigt Schritt 6 der Einrichtung „Testmail ok, noch abschließen“ statt „Ausstehend“. In Schritt 4 steht der Hinweis zur leeren IP nur noch einmal, und der Knopf heißt „Verbindung zu Exchange prüfen“ statt „Modul und Anmeldung prüfen“
- **Geändert: Neue Installationen beginnen beim Zertifikat mit DNS-01.** Bestehende behalten ihre Methode
- **Geändert: Funktionen, die noch nicht überall erprobt sind, tragen einheitlich das Abzeichen „Preview“**
- **Geändert: Löst der Name des Relays noch nicht auf, nennt Schritt 2 der Einrichtung den Weg für ein vorhandenes Zertifikat.**
- **Geändert: In der Übersicht sind abgelehnte und gescheiterte Mails rot.** Die Anmeldeseite sagt, was bei vergessenem Passwort zu tun ist
- **Behoben: Scheiterte die Übergabe an Exchange, stand in der Übersicht, die Post sei angenommen und nichts verloren.** Tatsächlich weist das Relay sie vorläufig ab (`451`), und nicht jeder Drucker sendet erneut. Das steht jetzt so da, die Ursache in Worten
- **Behoben: „Relay nimmt Post an“ stand auch da, wenn Rückweg, Postfachadressen, erlaubte Netze oder Geräte fehlten.** Einstellungen und Übersicht sagen jetzt übereinstimmend, ob Post angenommen wird und was sonst fehlt
- **Behoben: Lehnte das Relay eine Mail ab, weil sie ohne Größenansage zu groß war oder eine überlange Zeile enthielt, stand das nirgends.** Jetzt zeigt es die Übersicht mit Grund. Fehlt am Gerät die Absenderadresse, sagt die Meldung das
- **Behoben: Im Protokoll stand „Zustellung OK“ auch für Empfänger, die Exchange abgelehnt hat.** Abgelehnte stehen jetzt in einer eigenen Zeile mit dem Grund. Am Bericht an den Absender ändert sich nichts
- **Behoben: War das Relay ausgeschaltet, nannte das Protokoll das Gerät „nicht in der Geräteliste“.** Eine abgelehnte Testmail erschien in der Übersicht zusätzlich wie eine echte Mail
- **Behoben: Der Lernmodus trug auch Geräte ein, deren Mail abgelehnt wurde, etwa weil sie nach außen ging.** Eingetragen wird jetzt nur, wessen Mail zulässig war
- **Behoben: Schritt 5 der Einrichtung überschrieb ein Gerät, das schon in der Liste stand; das Recht, extern zu senden, blieb dabei erhalten.** Jetzt sagt die Seite, dass es das Gerät schon gibt. Bei gesperrten Geräten nennt „Abgewiesen“ die Sperre als Grund
- **Behoben: Getippte Namen und „Extern erlaubt“ in der Geräteliste gingen bei Hinzufügen, Sperren, Übernehmen und Namen auflösen verloren.** Sie bleiben stehen, bis du speicherst
- **Behoben: „Smarthost testen“ prüfte die gespeicherte Adresse, auch wenn im Feld schon eine andere stand.** Jetzt bittet der Knopf, zuerst zu speichern
- **Behoben: Schritt 4 der Einrichtung erkennt gekaufte Zertifikate einer öffentlichen CA, nicht nur Let's Encrypt.** Fehlen in der Datei Zwischenzertifikate, sagt die Seite das
- **Behoben: Die Backup-Seite nennt jetzt auch Sende-Identitäten und DKIM-Schlüssel und sagt, was fehlt:** Zertifikat und Secret der OAuth-App für Port 587 trägst du nach dem Wiederherstellen neu ein
- **Behoben: Kleinere Fehler der Oberfläche.** Enter löst in Kennwortfeldern den Knopf daneben aus. Speichern-Knöpfe sind danach wieder gesperrt, und lehnt das Relay einen Wert ab, bleibt der Grund neben dem Knopf stehen. Schalter und Löschen auf der Seite „Geräte“ melden am Ort, ob es geklappt hat. Die Übersicht sagt es, wenn weniger Tage aufbewahrt werden, als der gewählte Zeitraum umfasst. Hinweise und Links nennen die richtigen Seiten

**Zu tun:** Sieh nach dem Update in der Einrichtung nach, ob bei Schritt 4 „Rechte zurücksetzen“ steht, und klick dann auf den Knopf dort. Hast du mit 0.7.0 oder früher „Connector anlegen / nachziehen“ mit leerem IP-Feld gedrückt und erkennt Exchange dein Relay an der IP, prüfe unter Einstellungen → EXO-Anbindung → Connector, ob die IP noch eingetragen ist. Sonst ist nichts zu tun.

## 0.7.0 — 2026-12-23 — Stable: Update-Dienst prüft Updates selbst auf dem Host, Obergrenzen am SMTP-Eingang, Betriebssystem im Blick

Diese Fassung enthält 0.6.1-beta.1 und alles danach. Eine Aktualisierung ist empfohlen.

- **Neu (Docker): Der Update-Dienst prüft die Signatur jedes Updates selbst auf dem Host.** Er lädt die Prüfsummen des Releases und prüft sie dort mit openssl, bevor er etwas einspielt. Bisher ließ er sie im laufenden Container prüfen. Auch die laufende Fassung liest er aus dem Abbild. Voraussetzung ist openssl ab Fassung 3 auf dem Host; `install.sh` prüft das und richtet den Dienst sonst nicht ein
- **Neu: Der SMTP-Eingang hat Obergrenzen für Empfänger je Mail, gleichzeitige Verbindungen und Verbindungen je Adresse.** Ab Werk 1000, 500 und 100, änderbar unter Einstellungen. Darüber lehnt das Relay vorläufig ab, der Absender versucht es erneut. Hinter einer PROXY-Firewall und einem vorgelagerten Gateway gilt nur die Gesamtzahl
- **Neu (Docker): Die Seite „Aktualisierung“ zeigt, wie aktuell das Betriebssystem des Hosts ist.** Der Update-Dienst liest alle sechs Stunden Pakete, Kernel und Docker-Version, nur lesend. Die Seite vergleicht sie mit einem mitgelieferten Vergleichsstand (Debian 12 und 13, ARM und x86). Sie warnt, wenn ein Neustart aussteht, die automatischen Sicherheitsupdates fehlen, die Unterstützung der Debian-Fassung endet oder die Platte voll wird (gelb ab 85 %, rot ab 95 %)
- **Geändert (Docker): Der Update-Dienst schreibt im Ordner `data/` nur noch eigene Dateien und folgt dort keinen Verweisen.** Die `docker-compose.yml` eines Updates prüft und verwendet er außerhalb von `data/`
- **Geändert (Docker): Der Hinweis „Update-Dienst veraltet“ nennt den vollständigen Befehl zum Erneuern.** Er funktioniert auch bei einer Installation vom Release; `git pull` bricht dort ab
- **Geändert: Schreibende Anfragen an die Oberfläche mit einer Anmeldesitzung brauchen eine Herkunftsangabe, wie jeder Browser sie mitschickt.** Skripte, die sich mit Benutzername und Kennwort anmelden, sind nicht betroffen
- **Geändert: Der Live-Protokollstrom trägt seine Zugangsmarke nicht mehr in der Adresse**
- **Geändert (Windows): Installer und Deinstallation schreiben echte Umlaute**
- **Geändert (Docker): Der DKIM-Zustand je Domäne steht in Farbe.** Grün: Schlüssel vorhanden und Eintrag im DNS passend. Gelb: Der Eintrag fehlt im DNS. Rot: Im DNS steht ein anderer Wert, oder der Schlüssel fehlt
- **Geändert: Reine Informationen stehen hellblau, Gelb bleibt Warnungen und Rot Fehlern vorbehalten.** Im dunklen Design sind Code-Stellen, gesperrte Knöpfe und Datumsfelder besser lesbar. Auf dem Telefon steht über Tabellen, die seitlich weitergehen, ein Hinweis, und die Dateiauswahl hat einen deutschen Text
- **Geändert: Unter Adressquelle steht, was es bedeutet, wenn keine Adressen bekannt sind oder der Abruf nicht möglich ist**
- **Behoben: Absender- und Empfängeradressen mit Steuerzeichen weist das Relay ab**
- **Behoben: Die Einrichtung von Azure DNS zeigte bei Fehlern nur eine Nummer statt der Erklärung**
- **Behoben: Das Löschdatum eines alten DKIM-Eintrags steht in der eingestellten Zeitzone**
- **Behoben (Docker): Nach „DNS prüfen“ blieb die Aufforderung, den TXT-Eintrag zu veröffentlichen, auch bei passendem Eintrag stehen**
- **Behoben (Docker): Die Karten „Spezialfunktionen“ und „Direktversand“ konnten den Zustand des Direktversands verschieden anzeigen, wenn der Postfix-Container nicht erreichbar war**
- **Behoben: Beim Start der Protokollsuche sprang die Seite, und die übrigen Suchknöpfe blieben bedienbar**

**Zu tun:** Docker mit Update per Knopf: Erneuere nach dem Update einmal den Update-Dienst. Er kommt nicht mit dem Abbild, und erst der neue prüft die Signatur auf dem Host und liefert die Angaben zum Betriebssystem. Führe im Ordner mit der `docker-compose.yml` aus: `git fetch --tags && git checkout v0.7.0 -- linux app/os_inventar_host.py`, dann `sudo linux/docker-update/install.sh`. Die Seite „Aktualisierung“ zeigt den Befehl auch an. Ohne diesen Schritt läuft alles wie bisher. Sonst ist nichts zu tun.

## 0.6.0 — 2026-12-20 — Stable: Sende-Identitäten am Port 587, Rückweg mit OAuth auf Port 587, TLS je Identität, Update per Knopf bringt die Compose-Datei mit

Diese Fassung fasst 0.5.1-beta bis 0.5.4-beta.6 zusammen.

- **Neu: Die gelben Hinweise im Dashboard (Mailschleifen, Auslastung, abgelehnte Empfänger, Wiederholungen, PROXY-Vorspann, Empfänger-Bilanz) haben einen Knopf „Gesehen“.** Der Hinweis verschwindet sofort und kommt erst wieder, wenn neue Ereignisse dazukommen, und zeigt dann nur die neuen; bisher blieb er 30 Tage stehen. Der Vermerk liegt in `data/bilanz_gesehen.json` und ist Teil der Sicherung.
- **Neu: Läuft der Rückweg auf Port 587 mit Basic Authentication, warnt das Relay vor der Abschaltung durch Microsoft.** Microsoft schaltet SMTP AUTH mit Basic Authentication ab Ende Dezember 2026 in bestehenden Tenants standardmäßig ab. Die Karte Rückweg und das Dashboard weisen darauf hin und nennen den Umstieg auf den Smarthost (Port 25). Die Auswahl heißt jetzt „Port 587 mit Basic Authentication“ statt „Port 587 mit Konto“.
- **Neu: Der Rückweg kann auf Port 587 mit OAuth laufen („Port 587 mit OAuth“ unter Einstellungen → Rückweg).** Dafür gibt es eine eigene App-Registrierung, getrennt von der Exchange-App der Einrichtung. Die Anmeldung ist die App-Anmeldung mit Zertifikat oder Secret der App, ganz ohne Benutzer. „Anmeldung prüfen“ steht in der Karte; „Absender prüfen“ testet je Adresse aus deiner Absenderliste die Anmeldung und zeigt fehlende Rechte mit dem fertigen PowerShell-Befehl zum Kopieren (das Relay setzt selbst keine Rechte). Zertifikat und Secret der App liegen verschlüsselt im Datenordner (`data/geheim/`), stehen nie im Klartext in den Einstellungen, im Backup oder im Protokoll; nach einer Wiederherstellung erzeugst du das Zertifikat neu bzw. trägst das Secret noch einmal ein. Die Anmeldung ist bisher nur gegen Testserver geprüft, nicht gegen einen echten Mandanten; prüfe sie vor dem Betrieb mit „Anmeldung prüfen“ und einer Testmail. Leitfaden: `docs/leitfaeden/rueckweg-587-oauth.md`.
- **Neu: Sende-Identitäten — Geräte liefern am Port 587 mit eigenem Login ein (Seite „Relay“, Karte „Sende-Identitäten“).** Jede Identität sendet nur als ihre Adresse `login@domäne`, einem Postfach ohne Lizenz, das das Relay beim Anlegen in Exchange erzeugt und für die OAuth-App freigibt. Das Passwort wird nur als Hash gespeichert, wiederholte Fehlversuche bremsen die Anmeldung, und ohne Haken „auch an externe Empfänger senden“ bleibt die Post intern. Die Einlieferung ist ab Werk aus (Schalter „Einlieferung mit Login einschalten"); Anmeldung gibt es nur mit TLS. Leitfaden: `docs/leitfaeden/sende-identitaeten.md`.
- **Neu (Docker): Das Update per Knopf bringt die `docker-compose.yml` der neuen Fassung mit.** Der Update-Dienst auf dem Host holt sie aus dem Release, prüft sie gegen die signierte Prüfsumme (`COMPOSE-DIGEST`) und ersetzt damit die Datei im Ordner. Weicht deine Datei von der ausgelieferten ab, bleibt die alte als `docker-compose.yml.vor-<Version>` liegen, die Seite „Aktualisierung“ zeigt den Unterschied, und das Protokoll nennt es. Schlägt der Start fehl, kommt die alte Datei mit der vorigen Fassung zurück. Eigene Änderungen (Ports, Volumes, Umgebung) gehören in die `docker-compose.override.yml`, die das Update nie anfasst. Das gilt, wenn du den Update-Dienst einmal aus dem Ordner der neuen Fassung neu einrichtest (`git pull`, dann `sudo linux/docker-update/install.sh`); ein älterer Dienst kennt den Schritt nicht und lässt die Datei, wie sie ist. Auch beim Wechsel von einer älteren Fassung (zum Beispiel 0.5.3) kommt die Datei dann mit: Der Dienst holt sie notfalls aus dem frisch geladenen Abbild der neuen Fassung.
- **Neu (Windows): Der Installer öffnet Port 587 in der Firewall und härtet den Ordner `schluessel\`.** Die Regel „EXO SMTP Relay - SMTP 587“ wird nur angelegt, wenn es sie nicht gibt; eine vorhandene, eingeschränkte Regel bleibt. `schluessel\` bekommt dieselben Rechte wie `data\`: nur SYSTEM und Administratoren. Das gilt auch für den Aufruf des Updaters.
- **Neu (Windows): Der Installer prüft vor der Installation die Ports 25, 587 und den Web-Port und fragt bei Belegung nach einem Ausweichport.** Er nennt den Prozess, der den Port belegt, und weist darauf hin, dass Geräte das Relay dann nur über eine vorgeschaltete Weiche oder einen Proxy erreichen. Ausweichports gelten in Dienst-Umgebung und Firewall-Regel (`-SmtpPort`, `-SubmissionPort`, `-WebPort`). Mit `-Unattended` bricht der Installer bei belegtem Port ab, statt still einen anderen Port zu vergeben.
- **Neu (Docker): `linux/docker-installieren.sh` prüft vor dem Start, ob die Ports 25, 587, 80 und der Web-Port auf dem Host frei sind.** Bei Belegung nennt es den Prozess, fragt nach einem Ausweichport (mit dem Hinweis auf die vorgeschaltete Weiche oder den Proxy) und schreibt die vollständige Portliste mit `ports: !override` in die `docker-compose.override.yml`. Eine vorhandene Override-Datei bleibt unverändert; mit `--unattended` oder ohne Antwort bricht das Skript ab.
- **Neu (Windows): Bricht der Dienst beim Start mit einer Ausnahme ab, steht der Fehler mit Traceback im Ereignisprotokoll (Anwendung, Quelle „ExoSmtpRelay“).** Bisher meldete Windows nur „dienstspezifischer Fehler 1“ (Ereignis 7024) und die Ursache ging verloren. Das Verhalten des Dienstes ändert sich nicht, er endet wie vorher; der Installer wiederholt den Start weiter bis zu dreimal.
- **Neu: Je Sende-Identität gibt es den Haken „TLS erforderlich“, ab Werk angekreuzt (auch für bestehende Identitäten).** Wählst du ihn bei einer Identität ab, darf sich genau diese Identität ohne TLS am Port 587 anmelden (für alte Geräte, die kein TLS können). Das Kennwort geht dann unverschlüsselt über das Netz; empfohlen bleibt TLS. Ein Gerät, das ohne TLS anmeldet, obwohl der Haken angekreuzt ist, sendet sein Kennwort bis zur Abweisung im Klartext und bekommt dann 535.
- **Neu: Sind die Exchange-Rechte des Relays herabgestuft, sagt die Karte „Sende-Identitäten“ das und verweist aufs Heraufstufen.** Das Anlegen einer Identität lehnt das Relay dann mit der Meldung „erst heraufstufen“ ab, bevor es etwas anlegt; es bleibt keine Identität ohne Postfach zurück.
- **Neu: Wählst du bei einer Sende-Identität „TLS erforderlich“ ab, fragt die Oberfläche nach („Kennwort dann unverschlüsselt“); nach dem Speichern steht die Warnung an der Karte, und der Vermerk „ohne TLS“ steht in der Zeile.** Anwählen meldet zurück, dass TLS wieder verlangt wird
- **Neu (Docker): Konnte die Datei nicht übernommen werden, steht auf der Seite „Aktualisierung“ ein gelber Hinweis, dass die `docker-compose.yml` unverändert blieb.** Den Hinweis schreibt nur der neu eingerichtete Update-Dienst; ein älterer meldet das Übernehmen nicht und zeigt ihn deshalb nicht.
- **Neu (Docker): Die Seite „Aktualisierung“ meldet gelb, wenn der Update-Dienst auf dem Host älter ist, als die laufende Fassung ihn braucht.** Ein veralteter Dienst (jede Fassung vor dieser) ersetzt die `docker-compose.yml` der neuen Fassung nicht und meldet das Update trotzdem als abgeschlossen; neue Einträge darin, zum Beispiel der Port 587, kämen nicht an. Der Hinweis nennt den Weg: einmal `git pull` und `sudo linux/docker-update/install.sh` im Ordner mit der Compose-Datei. Der Dienst legt dazu die Datei `data/.update-helfer` mit seiner Stufe an. Ohne laufenden Update-Dienst (Neuinstallation) bleibt es beim Hinweis „Update-Dienst läuft nicht“.
- **Geändert: Beim Zertifikat über Let's Encrypt steht jetzt der Hinweis „DNS-01 wird empfohlen“** (Einstellungen und Einrichtung, dazu die Dokumentation). DNS-01 braucht keinen offenen Port 80. HTTP-01 läuft unverändert weiter, wird aber nicht weiterentwickelt; Fehler werden weiterhin behoben.
- **Geändert: Lehnt Exchange Online die Anmeldung auf Port 587 ab (535), nennt „Smarthost testen“ und das Protokoll jetzt mögliche Gründe und den Umstieg statt des Rohtexts.**
- **Geändert: „Port 587 mit Basic Authentication“ gibt es nicht mehr** — Microsoft schaltet SMTP AUTH mit Basic Authentication ab. Stand der Rückweg darauf, sichert das Relay Konto und Kennwort beim Start verschlüsselt (nie ohne Kopie gelöscht), stellt nichts mehr zu (die Geräte bekommen 451 und wiederholen) und zeigt in Dashboard und Karte Rückweg, dass er umzustellen ist: „Smarthost, Port 25“ oder „Port 587 mit OAuth“. Stelle den Rückweg vor dem Update um, dann merkst du nichts.
- **Geändert: Der Schlüssel der gespeicherten Anmeldung liegt getrennt von den Daten.** Docker: in der `docker-compose.yml` unter `volumes:` des Dienstes `exo-smtp-relay` die Zeile `- ./schluessel:/app/schluessel` ergänzen und neu starten; ohne sie liegt der Schlüssel neben dem verschlüsselten Bestand, und die Karte weist darauf hin. Weder Schlüssel noch Bestand sind im Backup.
- **Geändert: Jede Instanz braucht ein TLS-Zertifikat.** „Einrichtung abschließen“ geht erst mit Zertifikat (Schritt 2). Ohne Zertifikat bleibt Port 587 zu, Geräte liefern an Port 25 ohne Verschlüsselung ein, und das Dashboard sowie die Karte „Sende-Identitäten“ weisen darauf hin.
- **Geändert: Das Protokoll enthält nicht mehr bei jeder Verbindung auf Port 587 die Warnung „auth_required == True but auth_require_tls == False“.** Sie war gewollt (ob TLS nötig ist, bestimmt die Identität); alle anderen Meldungen bleiben
- **Behoben: Nannte ein Gerät dieselbe Adresse mehrfach in unterschiedlicher Schreibweise (`Chefin@example.com` und `chefin@example.com`), bekam es die Antwort 451, obwohl die Nachricht schon übergeben war.** Das Relay fasst jetzt gleiche Adressen ohne Rücksicht auf Groß- und Kleinschreibung zusammen (die erste Schreibweise bleibt), übergibt die Nachricht einmal, und eine Wiederholung des Geräts bekommt 250, ohne dass sie noch einmal übergeben wird. Im Protokoll steht die Adresse nur einmal.
- **Behoben (Windows): Bei einem Ausweichport trägt die Firewall-Regel jetzt den tatsächlichen Port im Namen („EXO SMTP Relay - SMTP 2525“ statt „… SMTP 25“).** Das gilt für Port 25 und Port 587. Eine vorhandene Regel unter dem Namen des bisherigen Ports wird beim Upgrade umbenannt, nicht neu angelegt; ihre Einschränkungen (Adressen, Profile, abgeschaltet) bleiben.
- **Behoben (Windows): Bei der Erstinstallation entstehen im Protokoll der Installation keine abgefangenen Fehler „Services\ExoSmtpRelay does not exist“ mehr.**
- **Behoben: Das alte Kennwort der entfallenen Anmeldung am Port 587 (Basic Authentication) blieb nach der Umstellung im Klartext in der Sicherungsdatei data\settings.bak stehen.** Das Relay leert jetzt jedes Geheimnis, das der aktuelle Stand bewusst nicht mehr hat, auch in der Sicherung (gilt für alle Kennwörter und Schlüssel der Einstellungen, nicht nur für diesen Weg), und bereinigt eine vorhandene Sicherung beim Start; die Sicherung bleibt zum Wiederherstellen brauchbar, ein Backup enthielt sie schon bisher nie

**Zu tun:** Es ist nichts zu tun, außer in diesen Fällen. Läuft der Rückweg auf Port 587 mit Basic Authentication, stelle ihn unter Einstellungen → EXO-Anbindung → Rückweg auf den Smarthost (Port 25) oder „Port 587 mit OAuth“ um, bevor Microsoft Basic Authentication abschaltet. Docker mit Update per Knopf: Hole die neue Fassung in den Ordner (`git pull`), führe einmal `sudo linux/docker-update/install.sh` aus (die Seite „Aktualisierung“ meldet einen veralteten Update-Dienst gelb), übertrage alle örtlichen Änderungen der `docker-compose.yml` in die `docker-compose.override.yml` und vergleiche die Datei danach mit der des Releases (Port 587, Zeile `- ./schluessel:/app/schluessel`). Belegt auf dem Host schon ein anderer Dienst Port 587, setze die Ports vor dem Update in der `docker-compose.override.yml` mit `ports: !override` und der vollständigen Liste ohne `587:587` (oder mit einem anderen Host-Port wie `1587:587`; Docker Compose ab 2.24, prüfe mit `docker compose config`); sonst startet das Relay nicht, und der Update-Dienst nimmt das Update wieder zurück. Geräte, die sich am Port 587 ohne TLS anmelden, brauchen bei ihrer Identität den abgewählten Haken „TLS erforderlich“, sonst werden sie abgewiesen. Ein Backup, das du vor der Umstellung des Rückwegs erstellt hast, enthält das alte Kennwort noch; lösche solche Backups, wenn du es nicht mehr brauchst.

## 0.5.0 — 2026-12-14 — Beenden und Wiederholen ohne doppelte Post, begrenzte Übergaben, Dateien überstehen Stromausfall

Diese Fassung fasst 0.4.1-beta bis 0.4.3-beta zusammen.

- **Behoben: Wurde das Relay beendet (Neustart, Update), während eine Nachricht gerade an Exchange Online übergeben
  wurde, kam sie doppelt an.** Das Relay schließt beim Beenden den Port 25, führt laufende Übergaben bis zur Antwort
  ans Gerät zu Ende (bis zu 25 Sekunden) und merkt eine an Exchange übergebene Nachricht sofort; eine Wiederholung
  des Geräts geht dann nicht noch einmal an Exchange Online. Docker wartet dafür 40 Sekunden statt 10
  (`stop_grace_period` in der `docker-compose.yml`).
- **Neu: Das Relay bearbeitet nur so viele Nachrichten gleichzeitig, wie du einstellst** (Einstellungen → Betrieb →
  „Gleichzeitige Übergaben“, 1 bis 256, Standard 32, wirkt nach dem Neustart). Bisher teilten sich alle Übergaben an
  Exchange Online und Postfix die wenigen Fäden des Listeners (8 bis 12, je nach Rechner); waren sie belegt, wartete
  jede weitere Nachricht ohne Antwort, bis das Gerät aufgab und wiederholte. Jetzt antwortet das Relay über der Grenze
  sofort mit „451 4.3.2“, das Gerät wiederholt, und das Dashboard zählt diese Fälle.
- **Behoben: Wiederholte das Gerät eine Nachricht, während deren Übergabe noch lief, ging sie doppelt an Exchange
  Online.** Dieselbe Nachricht wird nie zweimal gleichzeitig bearbeitet (die Wiederholung bekommt „451 4.3.2“), und
  nach der Zustellung bleibt sie noch eine Stunde als übergeben vermerkt: Eine späte Wiederholung bekommt 250, ohne
  dass sie erneut übergeben wird. Danach gilt eine byte-gleiche Nachricht wieder als neu.
- **Behoben: Ein Stromausfall mitten im Speichern konnte eine leere Einstellungs- oder Zustelldatei hinterlassen.**
  Das Relay schreibt Dateien (Einstellungen, Schlüssel, Zertifikate, das Gedächtnis der übergebenen Nachrichten) jetzt
  erst auf den Datenträger und gibt ihnen danach den Namen; auch das Umbenennen sichert es ab (nicht unter Windows).
  Jedes Speichern dauert dadurch ein wenig länger.
- **Neu: Ein fehlgeschlagener Zustellversuch steht im Protokoll** (Weg, Absender, Empfänger, Fehler), nicht nur in
  den Letzten Zustellungen.
- **Geändert: Der Postfix-Container rechnet in der eingestellten Zeitzone.** Protokoll, Tageswechsel und Aufräumen
  des Postfix-Protokolls folgen der Ortszeit statt UTC; eine geänderte Zeitzone startet den Container neu, die
  Warteschlange bleibt erhalten.
- **Behoben: Die Einrichtung meldete sich als abgeschlossen, obwohl ein Schritt noch offen war.** Die Seite zeigt
  jetzt den offenen Schritt und lässt den letzten Schritt bedienbar.
- **Behoben: Die Rücknahme eines Updates unter Docker stellte nicht das alte Abbild wieder her, wenn die Umgebungsdatei noch einen Tag statt eines Digests trug.** Der Update-Dienst merkt sich vor dem ersten Update den Digest des laufenden Abbilds.
- **Behoben: Die Speicherleiste nannte bei mehreren Abschnitten in einer Karte den falschen Namen.** Sie nennt jetzt den
  Abschnitt, in dem du etwas geändert hast, nicht den ersten der Karte.
- **Behoben: Das Postfix-Protokoll klebte mit der Beschreibung am Rand.**

**Zu tun:** Unter Docker in der `docker-compose.yml` beim Dienst `exo-smtp-relay` die Zeile `stop_grace_period: 40s`
ergänzen (neu eingerichtete Installationen haben sie schon) und danach `docker compose up -d`. Sonst ist nichts zu tun.
Meldet das Dashboard Ablehnungen wegen Auslastung, erhöhe die Zahl unter Einstellungen → Betrieb → „Gleichzeitige Übergaben“.

## 0.4.0 — 2026-12-14 — Stable: Direktversand und Smarthost für Exchange Online, Update per Knopf unter Docker

Zweite stabile Fassung, die erste seit **0.3.0**. Sie fasst die Fassungen 0.3.1-beta bis 0.3.29-beta zusammen;
Einzelheiten stehen in deren Abschnitten weiter unten.

**Update** (Windows und Docker per Knopf unter *Aktualisierung*, sonst
`docker compose pull && docker compose up -d`). Zu tun: je nachdem, was bei dir zutrifft.

- **Linux (systemd):** Diese Betriebsart und das Linux-Archiv gibt es nicht mehr; die letzte Fassung dafür ist
  0.3.18-beta, und eine Installation mit 0.3.0 kann sich nicht mehr selbst aktualisieren. Auf Docker umsteigen,
  Anleitung „Umstieg von systemd auf Docker“ in der README (Einstellungen, Zertifikate und Schlüssel ziehen mit,
  sie liegen in `data/`).
- **Docker mit selbst gebautem Abbild:** Der Update-Knopf gilt für das fertige Abbild von `ghcr.io`. Wer ihn
  nutzen will, steigt einmal um (README → Docker → „Umstieg vom Selbstbau auf das fertige Abbild“, Dienst mit
  `sudo linux/docker-update/install.sh` einrichten). Wer beim Selbstbau bleibt, muss nichts tun.
- **Erlaubte Netze für Port 25 prüfen** (Einstellungen → Relay). Das Relay nimmt nur Post aus diesen Netzen an,
  und das Gerät muss zusätzlich in der Geräteliste stehen; leer heißt: niemand. Beim ersten Start übernimmt es
  die Adressen deiner Geräte; trage dein LAN ein, sonst antwortet es mit „554 5.7.1 Netz … nicht zugelassen“.
- **Rückweg über Port 587:** Er meldet sich nur noch mit SMTP-Konto und Kennwort an. Lief er bisher nur über OAuth2,
  trage unter Einstellungen → EXO-Anbindung → Rückweg ein Konto ein (SMTP AUTH am Konto, „Senden als“ für die
  Absenderadressen) oder stelle auf den Smarthost (Port 25) um.
- **Direktversand eingeschaltet?** Die Ausgangsadresse gehört in den SPF-Eintrag jeder Absenderdomäne; dazu
  DKIM-Schlüssel und PTR-Eintrag (Leitfaden `docs/leitfaeden/direktversand.md`).
- **Weiche oder Firewall als Container auf demselben Rechner:** Unter Einstellungen → Erweitert → Vorgeschaltete
  Firewall (PROXY-Protokoll) muss bei „Adresse der Firewall“ der Gateway des Docker-Netzes stehen.
- **Kommst du von einer Fassung vor 0.3.0:** Die Hinweise zum selbstsignierten Zertifikat, zu mehreren Relays im
  Tenant und zum Testzertifikat stehen im Abschnitt 0.3.0.

**Was sich ändert**

- **Neu: Direktversand (nur Docker, Vorschau).** Post an Empfänger außerhalb deines Mandanten stellt das Relay
  mit dem mitgelieferten Postfix selbst zu, per MX oder über einen Smarthost, mit Prüfung von SPF, DMARC und PTR,
  Zustellprotokoll („Letzte Zustellungen“, Postfix-Protokoll mit Suche), Testmail mit Ergebnis und
  Erkennen der Ausgangsadresse. Es ist ab Werk aus.
- **Neu: Smarthost für Exchange Online (nur Docker, Vorschau).** Das Relay nimmt Post aus deinem Mandanten an
  (Connector Partner → dieses Relay) und stellt sie direkt ins Internet zu; Exchange Online wird am Zertifikat
  der Verbindung erkannt, dein Mandant an der Kennung im Kopf. Post mit leerem Absender (Unzustellbarkeitsberichte,
  Connector-Test) wird bei diesem Nachweis angenommen.
- **Neu: Mail-Routing und DKIM in der Oberfläche (Vorschau).** Du legst fest, wohin Post an externe
  Empfänger geht, und wechselst DKIM-Schlüssel ohne Signaturlücke: Der neue Schlüssel liegt bereit, bis der
  DNS-Eintrag da ist.
- **Neu: Update per Knopf auch unter Docker.** Ein Dienst auf dem Host holt die neue Fassung nur nach dem
  Digest, den das signierte Release nennt, startet neu und nimmt zurück, wenn sie nicht gesund hochkommt.
  Das Abbild wählst du in der `.env` (`RELAY_IMAGE`, `MTA_IMAGE`); Relay und Postfix gibt es fertig für amd64 und
  arm64.
- **Neu: Einlieferung nur aus Erlaubten Netzen für Port 25** und Betrieb hinter einer Firewall (PROXY-Protokoll); das Dashboard meldet
  PROXY-Vorspann von einer nicht eingetragenen Adresse.
- **Neu: Azure DNS selbst einrichten** für Let's Encrypt; das Zertifikat der App erneuert das Relay selbst.
- **Neu: Anzeige und Warnung für den freien Speicherplatz;** Protokolle werden nach „Aufbewahrung (Tage)“
  aufgeräumt, Postfix-Protokolle früherer Tage gepackt.
- **Neu: Schutz vor Mailschleifen sowie verlorener und doppelter Post:** Jeder Empfänger bekommt genau ein Ergebnis, abgelehnte
  Empfänger lösen eine Unzustellbarkeitsmeldung aus, Mailschleifen werden erkannt, Teilzustellungen überstehen
  einen Neustart.
- **Geändert: Die Einstellungen sind in Reiter geteilt** (Allgemein, EXO-Anbindung, Erweitert); selten gebrauchte
  Funktionen stehen im Reiter „Erweitert“. Knöpfe zeigen, dass sie arbeiten; Zeiten in der Oberfläche folgen der
  eingestellten Zeitzone; neues Zeichen für das Relay.
- **Entfernt: Linux (systemd) und das Linux-Archiv; die OAuth2-Anmeldung des Rückwegs.**
- **Behoben:** Das Postfix-Protokoll füllt sich (es blieb unter Docker leer), der Postfix-Container startet beim
  ersten Start ohne Abbruch, die erste Verbindung zum SMTP-Listener wartet nicht mehr bis zu 35 Sekunden,
  schreibende Anfragen ohne Anmeldung bekommen 401 statt einer Weiterleitung, die Installation unter Windows bricht auf einem frisch
  aufgesetzten Server nicht mehr mit „Python-Installer: Exit 1603“ ab (sie wartet, bis der Windows Installer frei ist),
  dazu mehrere Fehler in der Update-Anzeige und der mobilen Ansicht. Auf dem Rückweg zu Exchange Online wartet
  das Relay jetzt nach RFC 5321 (Befehle bis 5 Minuten, Antwort auf das Datenende bis 10 Minuten statt 30 Sekunden),
  sodass eine späte Antwort nicht mehr als Fehler an das Gerät geht; Post, die über Exchange Online ans Relay
  zurückkehrt (etwa nach einem Signaturdienst, der den Durchlauf-Stempel behält), wird einmal angenommen statt als
  Mailschleife abgewiesen.
- **Hinweis:** Direktversand, Mail-Routing, DKIM und Smarthost für Exchange Online tragen das Kennzeichen
  „Vorschau“; sie sind eingebaut und getestet, ihr Umfang kann sich noch ändern.
- **Bekannte Grenze:** Wird das Relay beendet (Neustart, Update), nachdem Exchange Online die Nachricht angenommen
  hat und bevor das Gerät die Annahme erhält, wiederholt das Gerät und die Nachricht geht ein zweites Mal an Exchange
  Online. Exchange entdoppelt im Postfach über die Message-ID; bei Empfängern außerhalb deines Mandanten kann ein
  Doppel ankommen. Verloren geht dabei keine Post. Bleibt nach dem Datenende die Antwort aus, steht das im Protokoll
  („mögliche Doppelzustellung“) und im Dashboard.

## 0.3.29-beta — 2026-12-13 — Rückweg zu Exchange Online: keine Fehler bei später Antwort, Rückkehr über Exchange erlaubt

- **Behoben: Eine späte Antwort von Exchange Online ging als Fehler an das Gerät, die Post kam doppelt an.** Das Relay
  wartete auf jede Antwort nur 30 Sekunden. Es wartet jetzt nach RFC 5321: auf Befehle bis zu 5 Minuten, auf die Antwort
  nach dem Ende der Daten bis zu 10 Minuten. Das Gerät wartet entsprechend länger auf die Annahme; ein sehr kurzer
  Zeitlimit-Wert am Gerät kann weiterhin zu einer Wiederholung führen.
- **Neu: Bleibt die Antwort nach dem Ende der Daten dennoch aus, steht das im Protokoll und im Dashboard.** Die
  Wiederholung derselben Nachricht geht wie bisher erneut an Exchange Online (es geht keine Post verloren). Das Protokoll
  nennt Zeit und Empfänger („mögliche Doppelzustellung“), das Dashboard zählt diese Fälle.
- **Behoben: Post, die über Exchange Online ans Relay zurückkehrte, wurde als Mailschleife abgewiesen.** Das passiert,
  wenn ein Signaturdienst die Kopfzeilen samt Durchlauf-Stempel behält. Eine solche Rückkehr wird jetzt einmal
  angenommen und geht per Direktversand hinaus; ein zweiter Stempel oder ein Stempel von einem anderen Weg bleibt eine
  Schleife.

**Zu tun:** Es ist nichts zu tun.

## 0.3.28-beta — 2026-12-13 — Installation auf einem frisch aufgesetzten Windows-Server

- **Behoben: `install.ps1` brach auf einem frisch aufgesetzten Windows-Server beim Installieren von Python ab**
  („Python-Installer: Exit 1603“). Beim ersten Start des Servers läuft die Windows-Wartung und hält den Windows
  Installer; der Python-Installer fand ihn belegt. Das Skript wartet jetzt, solange der Windows Installer belegt
  ist (bis zu 10 Minuten, alle 30 Sekunden eine Zeile), und wiederholt den Python-Installer genau einmal, wenn er
  wegen eines belegten Windows Installers scheiterte. Jeder andere Fehler bricht wie bisher sofort ab.
- **Behoben: Ein halb installiertes Python, zum Beispiel nach einem Abbruch, wurde ungeprüft verwendet.** Das Skript
  nutzt ein vorhandenes oder frisch installiertes Python nur noch, wenn auch pip läuft; sonst nennt es den Grund und
  den Weg (in „Apps und Features“ reparieren oder entfernen).

**Zu tun:** Es ist nichts zu tun. Brach eine frühere Installation mit „Python-Installer: Exit 1603“ ab, führe
`install.ps1` erneut aus.

## 0.3.27-beta — 2026-12-12 — Postfix-Protokoll füllt sich, ruhigerer Start unter Docker

- **Behoben: Das dauerhafte Postfix-Protokoll blieb leer.** Postfix schrieb sein Zustellprotokoll in eine Datei
  im Container statt nach `data/mta/log`. Das Postfix-Protokoll mit Suche, die Karte „Letzte Zustellungen“ und
  die Zähler des Postfix-Containers zeigten deshalb nichts, und das Protokoll ging mit jedem Neustart des
  Containers verloren. Der Pfad wird jetzt beim Start des Containers gesetzt, auch bei bestehenden Installationen.
- **Behoben: Der Postfix-Container brach beim allerersten Start einer neuen Installation einmal ab** („maillog_file
  value … does not match any prefix“) und startete danach von selbst neu. Er startet jetzt ohne Fehler.
- **Behoben: Solange noch kein Zertifikat da war, stand alle 30 Sekunden „Invalid HTTP request received“ im
  Protokoll** (die Gesundheitsprüfung des Containers fragte zuerst per HTTPS). Die Warnung „TLS-Zertifikat fehlt“
  beim Start erschien doppelt, jetzt einmal.

**Zu tun:** Es ist nichts zu tun. Zeilen aus der Zeit vor dem Update fehlen im Postfix-Protokoll; sie wurden nie
dauerhaft gespeichert.

## 0.3.26-beta — 2026-12-12 — Exchange-Annahme nimmt Post mit leerem Absender an

- **Behoben: Der Smarthost für Exchange Online wies Post mit leerem Umschlag-Absender ab.** Unzustellbarkeitsberichte,
  Zustellbestätigungen, Abwesenheitsnotizen und die Testmail der Connector-Prüfung im Exchange Admin Center (alle mit
  `MAIL FROM:<>`) bekamen „550 5.7.1“ und gingen verloren; die Prüfung des Connectors blieb rot. Ein leerer Absender
  wird jetzt angenommen, wenn die Sitzung von Exchange Online kommt (Zertifikat geprüft) und die Post die Kennung
  des eigenen Mandanten trägt. Ohne diesen Nachweis bleibt es bei 550. Empfänger im Mandanten und ein nicht bereiter
  Direktversand werden wie bisher abgewiesen. Geräte mit leerem Absender werden weiterhin abgewiesen.

**Zu tun:** Es ist nichts zu tun. Danach die Prüfung des Connectors im Exchange Admin Center wiederholen.

## 0.3.25-beta — 2026-12-12 — PROXY-Hinweis im Dashboard, Signatur bei Post aus Exchange Online

- **Neu: Das Dashboard meldet PROXY-Vorspann von einer nicht eingetragenen Adresse.** Sendet eine
  vorgeschaltete Weiche den Vorspann, ihre Adresse ist aber unter „Adresse der Firewall“ nicht eingetragen
  (z. B. nach dem Neuanlegen eines Docker-Netzes), zeigt das Dashboard die Zahl der letzten 30 Tage und die
  zuletzt gemeldete Adresse, im Protokoll steht eine Zeile mit der Abhilfe. Bisher fiel das nur als abgewiesene
  Verbindung auf.
- **Geändert: Post aus Exchange Online wird nur noch für Domänen des eigenen Mandanten signiert.** Trägt der
  Kopf eine andere Absenderdomäne, geht die Post unsigniert weiter. Post von Geräten bleibt unverändert.

**Zu tun:** Es ist nichts zu tun. Läuft die Weiche als Container auf demselben Rechner, prüfe unter
Einstellungen → Erweitert → Vorgeschaltete Firewall (PROXY-Protokoll), dass bei „Adresse der Firewall“ der Gateway des
Docker-Netzes steht.

## 0.3.24-beta — 2026-12-12 — Reiter Erweitert, OAuth2-Anmeldung des Rückwegs entfällt

- **Geändert: Selten gebrauchte Funktionen stehen im neuen Reiter „Erweitert“ der Einstellungen.** Dort liegen
  Direktversand mit Zustellprotokoll, Mail-Routing, DKIM, Exchange Online als Absender und die vorgeschaltete
  Firewall (PROXY-Protokoll, bisher in der Karte Relay), dazu der Verweis auf das Postfix-Protokoll mit Suche.
  Der Reiter „Mail-Routing“ entfällt, „Erweitert“ steht am Ende der Reiterleiste. Verweise wie `#direkt`,
  `#dkim`, `#exo-annahme` und der frühere `#reiter-routing` öffnen weiter den richtigen Bereich. Neu
  installiert sind diese Funktionen aus; was du schon eingeschaltet hast, bleibt mit allen Einstellungen
  unverändert.
- **Entfernt: Die Anmeldung des Rückwegs per OAuth2 mit einer eigenen App-Registrierung.** Sie ließ sich nur
  über die Konfigurationsdatei einrichten. Der Rückweg auf Port 587 meldet sich nur noch mit SMTP-Konto und
  Kennwort an. Gespeicherte Werte (`SUBMIT_CLIENT_ID` und das zugehörige Geheimnis) bleiben in den
  Einstellungen stehen, werden aber nicht mehr benutzt; steht etwas darin, weist die Karte Rückweg darauf
  hin. Fehlt dann das Konto, zeigt das Dashboard ein Fehlerband, „Smarthost testen“ nennt den Grund, und beim
  Start steht eine Warnung im Protokoll.
- **Geändert: Let's Encrypt über HTTP-01 wird nicht weiterentwickelt.** Es läuft unverändert weiter, Fehler
  werden weiterhin behoben.

**Zu tun:** Es ist nichts zu tun, außer wenn der Rückweg auf Port 587 bisher nur über OAuth2 lief: Dann unter
Einstellungen → EXO-Anbindung → Rückweg ein SMTP-Konto mit Kennwort eintragen (SMTP AUTH am Konto freischalten,
„Senden als“ für die Absenderadressen) oder auf den Smarthost (Port 25) umstellen.

## 0.3.23-beta — 2026-12-11 — Smarthost für Exchange Online

- **Neu: Das Relay kann Post aus deinem Exchange-Online-Mandanten annehmen und direkt ins Internet
  zustellen** (nur Docker, ab Werk aus). Schalter „Post von Exchange Online annehmen“ im Reiter Mail-Routing;
  er lässt sich nur mit bekannter Mandanten-ID und laufendem Direktversand nutzen. Exchange Online wird am
  Zertifikat der Verbindung erkannt (`mail.protection.outlook.com`), dein Mandant am Kopf
  `X-MS-Exchange-CrossTenant-Id`; fehlt er oder weicht er ab, antwortet das Relay mit 550. Ohne
  verschlüsselte Verbindung mit Zertifikat von Exchange gilt alles wie bisher. Angenommen wird nur Post an
  Empfänger außerhalb deines Mandanten, nichts geht zu Exchange Online zurück. Geräte der Geräteliste
  sind nicht betroffen.
- **Hinweis:** Der Absender wird am Umschlag geprüft, nicht am Kopf-From; Weiterleitungen aus Exchange
  (SRS) werden angenommen. DMARC beim Empfänger richtet sich dann nach dem Kopf-From des ursprünglichen
  Absenders, signiert wird mit der Domäne deines Mandanten.
- **Behoben: Das Offline-Paket scheiterte, wenn die Quelle einen Download kurzzeitig sperrte (403, 429,
  5xx).** Der Download wird jetzt mit wachsender Wartezeit wiederholt; nach dem letzten Versuch nennt die
  Meldung Adresse, Grund und Zahl der Versuche. Eine falsche Prüfsumme wird nie übernommen.

**Zu tun:** Es ist nichts zu tun. Wer die Annahme nutzen will, richtet in Exchange Online einen Connector
(Partner → dieses Relay) mit Transportregel für externe Empfänger ein und schaltet sie im Reiter Mail-Routing ein.

## 0.3.22-beta — 2026-12-11 — Abgelehnte Empfänger gehen nicht mehr unter, Schleifenschutz

- **Behoben: Lehnt ein Zielserver (Exchange Online oder der eigene Postfix) nur einzelne Empfänger ab,
  ging das bisher unter.** Die übrigen Empfänger bekamen die Mail, der abgelehnte Empfänger erfuhr
  nichts, und der Absender auch nicht. Jetzt gilt für jeden Empfänger genau ein Ergebnis:
  endgültig abgelehnt (5xx) → der Absender erhält eine Unzustellbarkeitsmeldung (eine je Mail, nie auf
  automatisch erzeugte Post, nie bei leerem Absender, nur an die eigene Absenderdomäne); wurde niemand
  erreicht, antwortet das Relay dem Gerät sofort mit 550. Vorläufig abgelehnt (4xx) → 451, das Gerät
  wiederholt, und die Wiederholung geht nur noch an die übrigen Empfänger. Die Meldung nennt den
  Statuscode des Servers (z. B. 5.1.1 „Postfach unbekannt“).
- **Neu: Prüfung am Ende jeder Verarbeitung.** Hat ein Empfänger kein oder mehr als ein Ergebnis,
  steht „EMPFÄNGER-BILANZ“ im Protokoll, das Dashboard zeigt einen Hinweis, und die Mail wird mit 451
  zurückgewiesen statt bestätigt (nichts geht still verloren).
- **Behoben: Bcc im Direktversand.** Lieferte ein Gerät einen Bcc-Kopf mit, stand er in der Post an alle
  direkt versendeten Empfänger. Bcc und Resent-Bcc werden jetzt vor dem Signieren entfernt.
- **Neu: Schutz vor Mailschleifen.** Post, die das Relay Richtung Exchange Online verlässt, trägt einen
  Durchlauf-Stempel (`X-Relay-Durchlauf`). Kommt eine Nachricht mit diesem Stempel wieder an, weist das
  Relay sie mit 554 ab; das Dashboard zählt das. Wiederholt ein Gerät dieselbe Nachricht 20-mal gegen 451,
  erscheint einmal ein Hinweis (verworfen wird nichts).
- **Geändert: Das Backup enthält nicht mehr die Liste der in den letzten 24 Stunden schon übergebenen
  Empfänger.** Sie gehörte zur Warteschlange des gesicherten Systems; auf einem anderen System zurückgespielt,
  hätte sie eine wiederholte Nachricht als schon übergeben ausgelassen.

**Zu tun:** Es ist nichts zu tun. Löst ein 554 „Mailschleife erkannt“ im Dashboard aus, leitet meist eine
Regel in Exchange Online Post zurück an das Relay — diese Regel prüfen.

## 0.3.21-beta — 2026-12-11 — Postfix-Protokoll durchsucht alles, Warnung bei knappem Speicher

- **Geändert: Die Suche im Postfix-Protokoll durchsucht jetzt die ganze Datei** und die gepackten Tage.
  Bisher wurden von jeder Tagesdatei nur die letzten 20 MB gelesen, ältere Treffer fehlten ohne Hinweis. Die
  Suche ist auf 512 MB und 8 Sekunden begrenzt; wird sie vorher beendet, steht über der Liste „Suche
  unvollständig“ mit einem Link zur Erklärung.
- **Geändert: Postfix-Protokolle früherer Tage werden gepackt** (etwa ein Fünftel der Größe, gerechnet). Das Datum
  der Datei bleibt erhalten, die Aufbewahrung in Tagen gilt unverändert. Der Postfix-Container wird mit der
  Aktualisierung neu gebaut.
- **Neu: Anzeige und Warnung für den freien Speicherplatz.** Das Dashboard zeigt den freien Platz der Datenablage
  und die Größe der Protokolle. Unter 15 % bzw. 2 GB frei erscheint auf jeder Seite ein gelbes Band, unter 5 %
  bzw. 512 MB ein rotes.

**Zu tun:** Es ist nichts zu tun.

## 0.3.20-beta — 2026-12-11 — Postfix-Protokoll, Linux (systemd) entfällt

Die Fassung 0.3.19-beta wurde nicht veröffentlicht; ihre Änderungen stehen hier.

- **Neu: Postfix-Protokoll.** Unter „Protokolle“ gibt es neben dem Live-Protokoll den Reiter „Postfix-Protokoll“:
  alles, was der eigene Postfix des Direktversands protokolliert hat, mit Suche. Das Protokoll bleibt über
  Aktualisierungen und Neustarts erhalten und wird nach der unter „Aufbewahrung (Tage)“ in den Einstellungen
  eingestellten Zahl von Tagen gelöscht. Das Backup enthält es nicht.
- **Entfernt: Die Betriebsart „Linux (systemd)“ und das Linux-Archiv.** Es gibt kein `linux.tar.gz` mehr, und
  das Relay tauscht sich nur noch unter Windows selbst aus (Docker: über den Update-Dienst). Eine bestehende
  systemd-Installation bekommt keine neuen Fassungen mehr; die letzte veröffentlichte Fassung dafür ist
  0.3.18-beta. Die Anleitung „Umstieg von systemd auf Docker“ steht in der README; Einstellungen,
  Zertifikate und Schlüssel ziehen mit, weil alles in `data/` liegt. Unter Docker und Windows ändert sich nichts.
- **Behoben: Beim DKIM-Schlüsselwechsel stand „seit …“ in UTC** statt in der eingestellten Anzeige-Zeitzone.
- **Behoben: Gleichzeitiges Speichern derselben Datei** (z. B. die automatische Zertifikatserneuerung und ein
  Import zur selben Zeit) konnte mit „Datei nicht gefunden“ oder „Zugriff verweigert“ enden. Jeder
  Schreibvorgang arbeitet jetzt über eine eigene Zwischendatei, Schreiber auf dieselbe Datei laufen nacheinander.

**Zu tun:** Betreiber mit Linux (systemd): auf Docker umsteigen, Anleitung „Umstieg von systemd auf Docker“
in der README. Alle anderen: Es ist nichts zu tun.

## 0.3.18-beta — 2026-12-10 — Einstellungen in Reitern, schnellere erste Verbindung

- **Neu: Die Einstellungen sind in drei Reiter geteilt.** „Allgemein“ (Relay, TLS-Zertifikat, DNS-Provider,
  Anmeldung, Betrieb), „Mail-Routing“ (Direktversand, Mail-Routing, DKIM) und „EXO-Anbindung“ (Rückweg,
  App-Anmeldung, Adressquelle, Connector). Jeder Reiter ist kurz genug, um ihn ohne langes Rollen zu überblicken. Der gewählte Reiter bleibt
  nach dem Speichern und beim Neuladen stehen; Verweise aus Bannern und Assistent öffnen den richtigen
  Reiter.
- **Neu: Der DNS-Provider hat eine eigene Karte** im Reiter „Allgemein“ (sichtbar bei Let's Encrypt mit
  DNS-01), mit eigenem Speichern und „DNS-Provider testen“.
- **Geändert: Direktversand und TLS-Zertifikat sind kürzer.** Seltenes (DNS prüfen, letzte Zustellungen,
  Testmail, eigenes PFX-Zertifikat, Erneuerungsfrist, Proxy) liegt hinter einem Aufklappbereich. Die Karten
  heißen kürzer: Rückweg, App-Anmeldung, Connector, DKIM.
- **Geändert: Speichern ist grau, Löschen rot,** Blau steht nur für den nächsten Schritt — auf allen Seiten.
- **Geändert: Zeiten folgen der eingestellten Zeitzone** (Dashboard, Relay, Aktualisierung), Hinweise in der
  Oberfläche sind Kurzfassungen mit Link „Mehr dazu“.
- **Behoben: Die erste Verbindung zum SMTP-Listener konnte bis zu 35 Sekunden warten**, wenn die
  Namensauflösung des Rechners langsam ist. Die Begrüßung nennt jetzt den eingestellten Hostnamen (sonst den
  Rechnernamen) und fragt nie das DNS; dasselbe gilt für Rückweg über Smarthost und Direktversand.
- **Behoben: Ohne Anmeldung gab es bei schreibenden Anfragen eine Weiterleitung** zur Anmeldeseite statt eines
  Fehlers; ein Skript, das ihr folgte, sah „200“ mit der Anmeldeseite. Jetzt antwortet das Relay mit 401
  (bzw. 403), Seiten per Browser leiten weiter wie bisher.
- **Behoben: Ohne Zertifikat zeigte die Karte „TLS-Zertifikat“ zwei widersprüchliche Zeilen** („Kein Zertifikat“ und
  „Zertifikat aktiv, gültig bis .“ mit leerem Datum). Jetzt steht dort „Nichts zu erneuern: Es gibt kein gültiges
  Zertifikat.“
- **Behoben: Mobile Ansicht.** Tabellen von Mail-Routing und DKIM, Auswahlgruppen, Filterzeile im Protokoll,
  Dateifeld im Backup und lange Pfade in Code-Feldern ragen nicht mehr über den Rand.

Es ist nichts zu tun.

## 0.3.17-beta — 2026-12-09 — Zustellprotokoll des Direktversands, Fortschritt beim Update

- **Neu: Karte „Letzte Zustellungen“ im Direktversand.** Sie zeigt, was der eigene Postfix aus jeder
  Mail gemacht hat: Zeit, Empfänger, Zielserver, zugestellt, zurückgestellt oder abgewiesen — mit der
  Antwort des fremden Mailservers im Wortlaut. Häufige Gründe (SPF, fehlender PTR-Eintrag, Sperrliste,
  Port 25 gesperrt, unbekannter Empfänger) erklärt die Karte dazu; andere Antworten stehen ohne
  Deutung da. Es ist ein Ausschnitt aus dem Protokollende des Postfix, nicht die Liste aller
  Versuche; ältere fallen heraus. Der Postfix-Container aktualisiert ihn alle 30 Sekunden. Zurückgestellt
  heißt: Der Postfix versucht es von selbst weiter.
- **Neu: Die Testmail zeigt ihr Ergebnis.** Über den Direktversand steht unter der Übernahme nach wenigen
  Sekunden, ob die Mail zugestellt oder abgewiesen wurde (mit Antwort des fremden Servers). Bisher
  verwies die Seite dafür auf das Protokoll des Containers.
- **Neu: Fehlgeschlagene Webzugriffe stehen im Protokoll.** Zugriffe mit Status ab 400 (unbekannter
  Pfad, fehlende Anmeldung) erscheinen mit Adresse, Pfad und Status im Live-Protokoll und in der
  Protokolldatei — nicht mehr nur auf der Konsole des Containers.
- **Behoben: Aktualisierung zeigt Fortschritt.** Solange ein Update läuft, dreht sich die Anzeige im
  Kasten „Update läuft“ und endet bei Erfolg, Fehler oder Zeitüberschreitung im passenden Zustand. Die
  Protokollzeile und „Letzter Vorgang“ sagen „läuft“ nur noch einmal.
- **Behoben: Während eines Updates ist „Einspielen“ gesperrt** — auch nach dem Neuladen der Seite —, und
  „Letzter Vorgang“ zeigt den laufenden Vorgang nicht ein zweites Mal. Eine Fehlermeldung steht nur noch
  an einer Stelle (mit Folge und Handlung), nicht dreimal.
- **Behoben: Der Name im Kopf der Seite „Relay“** zeigte den Standardnamen statt des eingestellten.
- **Behoben: Weitere Laufanzeigen** (DKIM-Prüfung, Suche im Protokoll, „Verbinde…“, Einrichten der
  Anmeldung) zeigen jetzt wie alle anderen den drehenden Pfeil statt nur Text.
- **Behoben: Das Backup enthielt das Protokollende des Postfix** (Empfängeradressen, Antworten fremder
  Server). Es wird nicht mehr gesichert; es entsteht von selbst neu.
- **Geändert:** „Vorgeschaltete Weiche“ heißt jetzt „Vorgeschaltete Firewall“. Der Hilfetext bei „Erlaubte
  Netze“ nennt die Trennzeichen (Komma oder Leerzeichen, kein Semikolon).

**Zu tun:** Nichts. Die Zustellungen erscheinen, sobald der Postfix-Container das nächste Mal sein
Protokollende schreibt.

## 0.3.15-beta — 2026-12-08 — Fehlgeschlagene Webzugriffe im Protokoll

- **Behoben: Zugriffe auf die Weboberfläche fehlten im Protokoll.** Wer von außen Pfade wie
  `/.env` oder `/admin.php` abfragte, hinterließ nur eine Zeile auf der Konsole des Containers,
  aber nichts im Live-Protokoll und in der Protokolldatei. Jetzt stehen fehlschlagende Zugriffe
  (unbekannter Pfad, fehlende Anmeldung, Status ab 400) mit Adresse, Pfad und Status dort. Erfolgreiche
  Abrufe der Oberfläche selbst bleiben draußen, sonst würden sie das Protokoll füllen.
- **Geändert: „Vorgeschaltete Weiche“ heißt jetzt „Vorgeschaltete Firewall“** (Einstellungen,
  PROXY-Protokoll) und ebenso in den Protokollmeldungen.

**Zu tun:** Nichts. Die Oberfläche gehört nicht ins offene Netz: Wer das Relay aus dem Internet
erreichbar hat, sollte den Web-Port per Firewall auf die eigenen Netze beschränken.

## 0.3.14-beta — 2026-12-07 — Neues Zeichen, Leitfaden Direktversand

- **Neu: eigenes Zeichen für das Relay.** Anmeldeseite und Browser-Tab zeigen einen Umschlag, in den
  Post von unten hineinkommt (graue Winkel) und oben wieder hinausgeht (grüner Winkel). Beim Laden
  fliegen einmalig drei kleine Umschläge hindurch; wer reduzierte Bewegung eingestellt hat, sieht
  sofort das ruhende Bild. Bisher zeigte die Anmeldeseite ein Bild mit Siegel und Schloss, und
  Seiten hatten kein Tab-Symbol.
- **Neu: Leitfaden „Direktversand einrichten und prüfen“** (`docs/leitfaeden/direktversand.md`):
  Schritte, die Statuszeile, was „Selbst zustellen“ bedeutet, welches Gerät für Tests „Extern
  erlaubt“ braucht, Testmail und typische Fehlerbilder.
- **Neu: Testmail auch in der Karte Direktversand.** Das Ergebnis nennt den Weg: bei Direktversand
  „Antwort des eigenen Postfix“ (Übernahme, noch nicht Zustellung — Ergebnis steht im Log des
  Postfix-Containers), sonst wie bisher „Antwort von Exchange“.

**Zu tun:** Nichts.

## 0.3.13-beta — 2026-12-06 — Direktversand: Ausgangsadresse erkennen

- **Neu: Knopf „Erkennen“ neben der Ausgangsadresse** (Einstellungen → Direktversand). Das Relay
  fragt große Mailanbieter per EHLO, von welcher Adresse die Verbindung kommt — genau die Adresse,
  die Empfänger für SPF und PTR prüfen. Es wird keine Mail gesendet. Ist Port 25 ausgehend
  gesperrt, fragt es ersatzweise einen Webdienst und weist darauf hin. Der Wert wird nur
  vorgeschlagen; gespeichert wird erst mit „Speichern“.
- **Neu: Warnung, wenn die gespeicherte Ausgangsadresse nicht mehr stimmt.** Das Relay misst
  täglich und bei „Port 25 prüfen“ nach. Weicht die Adresse ab (etwa nach einem Anbieterwechsel),
  zeigen Direktversand und Mail-Routing beide Werte und den Zeitpunkt der Messung — sonst passen SPF
  und PTR nicht, und Post landet eher im Spam.
- **Behoben: Anzeigen auf der Einstellungsseite folgen jetzt sofort.** Nach „Selbst zustellen“ und
  „Speichern“ zeigte Mail-Routing weiter „Direktversand ist aus“, bis man die Seite neu lud.
  Ebenso blieb nach dem Eintragen des Hostnamens die Sperre beim Direktversand stehen. Jetzt
  zeichnen Mail-Routing und Direktversand nach jeder gespeicherten Änderung neu.
- **Geändert: Jeder Schalter zeigt sein Ergebnis in seiner eigenen Karte.** Ob der Direktversand
  läuft, steht jetzt oben in der Karte Direktversand; Mail-Routing verweist nur noch darauf. Neu
  sind Statuszeilen für „Relay eingeschaltet“ und „Stündlich abrufen“. Ob das Zertifikat
  automatisch erneuert wird, steht auch dann da, wenn noch keines installiert ist.

**Zu tun:** Nichts. Wer den Direktversand nutzt, kann seine eingetragene Adresse einmal mit
„Erkennen“ gegenprüfen.

## 0.3.12-beta — 2026-12-06 — DKIM: Schlüsselwechsel erst nach dem DNS-Eintrag

- **Geändert: „Neu erzeugen“ bei DKIM stellt nicht mehr sofort um.** Der neue Schlüssel liegt
  zunächst nur bereit, signiert wird weiter mit dem bisherigen. Sobald der neue TXT-Eintrag im
  öffentlichen DNS steht, stellt das Relay um — stündlich von selbst oder sofort mit „Jetzt
  umstellen“. Bis dahin fällt die Signatur bei den Empfängern zu keinem Zeitpunkt durch.
- **Neu:** „Verwerfen“ löscht einen bereitliegenden Schlüssel. Nach dem Umstellen zeigt die Karte,
  ab wann der bisherige DNS-Eintrag gelöscht werden darf (7 Tage danach).

**Zu tun:** Nach „Neu erzeugen“ den neuen Eintrag **zusätzlich** ins DNS setzen und den bisherigen
erst zum angezeigten Datum löschen. Sonst ist nichts zu tun.

## 0.3.11-beta — 2026-12-06 — Docker: Update per Knopf

- **Neu: Update per Knopf auch unter Docker** (fertiges Abbild von ghcr.io). Ein kleiner Dienst auf dem
  Host holt die neue Fassung nur nach dem Digest, den das signierte Release nennt, startet neu und
  nimmt zurück, wenn sie nicht gesund hochkommt. Einrichten mit `sudo linux/docker-update/install.sh`
  (README → Docker → „Update per Knopf“).
- **Neu: Das Postfix-Abbild für den Direktversand gibt es fertig** als
  `ghcr.io/azitc-ac/exo-smtp-relay-mta` (amd64 und arm64).
- **Geändert: Das Abbild wählst du in der `.env`** (`RELAY_IMAGE`, `MTA_IMAGE`) statt in
  `docker-compose.yml`. Ohne Angabe wird wie bisher selbst gebaut.
- **Behoben: Der Befehl zum Aktualisieren passt jetzt zur Installationsart.** Für selbst gebaute
  Installationen zeigte die Oberfläche `docker compose pull`, das dort nichts Neues holt; jetzt zeigt
  sie den Weg über den neuen Release-Tag und den einmaligen Umstieg auf das fertige Abbild.

**Zu tun:** Für den Knopf einmal umsteigen und den Dienst einrichten (README → Docker → „Umstieg vom
Selbstbau auf das fertige Abbild“). Wer bleibt, wie er ist, muss nichts tun. Wer das fertige Abbild
bisher in `docker-compose.yml` eingetragen hat, nennt es künftig in der `.env`.

## 0.3.10-beta — 2026-12-06 — Azure DNS einrichten bricht mobil nicht mehr ab

- **Geändert: „Azure DNS einrichten“ läuft im Hintergrund.** Anlegen und Test dauern bis zu drei Minuten.
  Die Seite fragt den Stand jetzt alle drei Sekunden ab und zeigt die verstrichene Zeit. Verliert ein
  Mobilgerät dabei kurz die Verbindung, läuft die Einrichtung trotzdem zu Ende.
- **Geändert: Die App für Azure DNS heißt jetzt wie die Haupt-App mit dem Zusatz „ - AzureDNS“**, z. B.
  „EXO SMTP Relay (relay.example.com) - AzureDNS“ statt „relay-dns (relay.example.com)“. Eine bestehende
  App behält ihren Namen, bis du Azure DNS erneut einrichtest; dann benennt das Relay sie um und verwendet
  sie weiter. Eine fremde App mit demselben Namen übernimmt das Relay nicht mehr.

Es ist nichts zu tun.

## 0.3.9-beta — 2026-12-05 — DKIM-Schlüssel ohne Signaturlücke wechseln

- **Geändert: „Neu erzeugen“ in Einstellungen → DKIM (nur Docker).** Das Relay legt den neuen Schlüssel
  jetzt an, bevor es den alten löscht. Ausgehende Post wird dadurch auch während des Wechsels
  durchgehend signiert. Den neuen DNS-Eintrag musst du wie bisher veröffentlichen.

Es ist nichts zu tun.

## 0.3.8-beta — 2026-12-05 — Mail-Routing in der Oberfläche

- **Neu: Einstellungen → Mail-Routing (nur Docker).** Hier legst du fest, ob Post an externe Empfänger
  selbst zugestellt wird (Vorgabe) oder über Exchange Online geht. Dazu kommen Ausnahmen je
  Empfängerdomäne, etwa eine einzelne Domäne über Exchange Online. Post an die eigenen Domänen des
  Tenants geht immer über Exchange Online; eine solche Ausnahme auf „Selbst zustellen“ weist das Relay ab.
- **Geändert: Direktversand, Mail-Routing und DKIM sind als Vorschau (PREVIEW) gekennzeichnet.** Sie
  können sich in kommenden Fassungen noch ändern. Ab Werk ist der Direktversand aus.

Es ist nichts zu tun.

## 0.3.7-beta — 2026-12-05 — Keine doppelte Zustellung, auch nach einem Neustart

- **Geändert: Das Relay merkt sich Teilzustellungen jetzt in `data/`** (24 Stunden). Scheitert bei einer
  Mail an interne und externe Empfänger der Weg zu Exchange Online, bekommen die externen Empfänger die
  Mail bei der Wiederholung auch dann nicht doppelt, wenn der Relay-Dienst zwischendurch neu startet.

Es ist nichts zu tun.

## 0.3.6-beta — 2026-12-05 — Direktversand: keine doppelte Zustellung bei Teilausfall

- **Geändert: Mail an interne und externe Empfänger zugleich (Direktversand, nur Docker).** Das Relay
  übergibt zuerst den externen Teil an Postfix und dann den internen an Exchange Online. Ist Exchange
  Online dabei nicht erreichbar, antwortet es dem Gerät mit 451. Die Wiederholung geht nur noch an die
  internen Empfänger; die externen bekommen die Mail nicht doppelt, solange der Dienst dazwischen
  nicht neu startet.

Es ist nichts zu tun.

## 0.3.5-beta — 2026-12-05 — Einstellungen: Beschriftung über dem Feld

- **Geändert: In den Einstellungen steht die Beschriftung über dem Feld**, auf jeder Bildschirmbreite.
  Erklärtexte nutzen die volle Breite der Karte, Felder sind höchstens 560 px breit, Knöpfe stehen
  links. Lange Protokollzeilen brechen auf schmalen Bildschirmen um.

Es ist nichts zu tun.

## 0.3.4-beta — 2026-12-05 — DKIM-Schlüssel in der Oberfläche

- **Neu: DKIM-Schlüssel unter Einstellungen → DKIM-Schlüssel (nur Docker-Variante).** Du fügst eine
  Absenderdomäne hinzu, das Relay erzeugt den Schlüssel und zeigt den TXT-Eintrag
  (`<selektor>._domainkey.<domäne>`) zum Kopieren. „DNS prüfen“ sagt, ob der veröffentlichte Eintrag
  zum Schlüssel passt, fehlt oder abweicht. „Neu erzeugen“ wechselt Schlüssel und Selektor; danach
  muss der neue Eintrag ins DNS. Unter Windows und systemd ist die Karte sichtbar, aber gesperrt.
- **Geändert: DKIM-Domänen lassen sich nur noch in dieser Karte ändern**, nicht mehr über die
  allgemeine Einstellungs-Schnittstelle — so steht keine Domäne ohne Schlüssel in der Liste.
- **Geändert:** Beispiele in der Oberfläche nutzen reservierte Domänen und Adressen.

**Zu tun:** Nur wenn du den Direktversand nutzt — für jede Absenderdomäne einen Schlüssel erzeugen,
den TXT-Eintrag beim DNS-Anbieter veröffentlichen und „DNS prüfen“. Ohne Schlüssel geht Post dieser
Domäne unsigniert hinaus.

## 0.3.3-beta — 2026-12-05 — Azure DNS selbst einrichten

- **Neu: „Azure DNS einrichten“.** Unter Let's Encrypt mit DNS-Provider „Azure DNS“ meldest du dich
  einmal bei Microsoft an und wählst die Zone. Das Relay legt eine eigene App mit Zertifikat an (kein
  Geheimnis), gibt ihr die Rolle „DNS Zone Contributor“ nur auf dieser Zone, trägt die Felder ein und
  testet. Dafür brauchst du in Entra „Anwendungsentwickler“ und auf der Zone „Besitzer“ oder
  „Administrator für Benutzerzugriff“; fehlt ein Recht, nennt die Meldung es.
- **Neu: Das Zertifikat dieser App erneuert das Relay selbst**, 30 Tage vor Ablauf. Statt eines
  Eingabefelds steht dort, bis wann es gilt. Scheitert die Erneuerung, wird die Anzeige gelb und nennt
  den Grund.
- **Geändert: Das Client-Geheimnis steht nur noch bei der Anmeldung `app`.**

Es ist nichts zu tun. Wer Azure DNS schon mit Geheimnis nutzt, kann so bleiben; das Einrichten über
den Knopf ersetzt diesen Weg, wenn du willst.

## 0.3.2-beta — 2026-12-05 — Direktversand (Docker), erlaubte Netze für Port 25, Betrieb hinter einer Weiche

- **Neu: Erlaubte Netze für Port 25.** Unter Einstellungen → Relay legst du fest, aus welchen
  Netzen überhaupt jemand einliefern darf; das Gerät muss zusätzlich in der Geräteliste stehen.
  Leer heißt: niemand. Adressen von außerhalb werden abgewiesen, ohne die Liste der abgewiesenen
  Geräte zu füllen. **Zu tun:** Beim ersten Start übernimmt das Relay die Adressen deiner Geräte
  und die Lern-Netze — prüfe die Liste danach und trage dein LAN ein (z. B. 192.0.2.0/24).
- **Neu: Betrieb hinter einer Weiche oder Firewall (PROXY-Protokoll).** Schreibt sie die
  Absenderadresse um, trägst du ihre Adresse unter Einstellungen → Relay ein; die Geräteliste
  sieht dann das echte Gerät. Es ist nichts zu tun, solange du keine Weiche nutzt.
- **Neu: Direktversand (nur Docker-Variante).** Post an Empfänger außerhalb deines Tenants kann
  das Relay selbst zustellen, per MX oder über einen Smarthost; Post an deine eigenen Domänen geht
  weiter über Exchange Online. Einstellungen → Direktversand, dort auch „Port 25 prüfen“ und die
  DNS-Prüfung (SPF, DMARC, PTR). Zugestellt wird über den mitgelieferten Postfix-Container; er meldet
  sich mit dem Hostnamen des Relays, ohne Hostname bleibt der Direktversand gesperrt. Unter Windows
  und systemd ist der Abschnitt sichtbar, aber gesperrt. Es ist nichts zu tun, solange du ihn
  nicht einschaltest. **Zu tun beim Einschalten:** die Ausgangsadresse in den SPF-Eintrag jeder
  Absenderdomäne aufnehmen.

## 0.3.1-beta — 2026-12-05 — Knöpfe zeigen, dass sie arbeiten

- **Geändert: Knöpfe, die etwas beim Relay auslösen, sind während der Arbeit gesperrt und zeigen einen
  drehenden Pfeil.** Das gilt auf allen Seiten, z. B. für Speichern, Testen, Anmelden, Connector und
  Zertifikat. Ein zweiter Klick löst nichts doppelt aus.
- **Geändert: Knöpfe und Eingabefelder stehen in der Schrift der Seite.** „Datei auswählen“ beim
  PFX-Import sieht aus wie ein kleiner grauer Knopf, auch im dunklen Modus.

Es ist nichts zu tun.

## 0.3.0 — 2026-12-04 — Stable: Let's Encrypt über DNS, automatisch HTTPS, Testmail, überarbeitete Einrichtung

Erste stabile Fassung seit **0.2.56**. Einzelheiten stehen in den Abschnitten weiter unten.

**Zu tun beim Update**

Update per Knopf unter *Aktualisierung*, mit `install.ps1` bzw.
`docker compose pull && docker compose up -d`. Zu tun: nur in diesen Fällen etwas.

- **Kein selbstsigniertes Zertifikat mehr.** Lief dein Relay bisher mit dem selbstsignierten
  Zertifikat, entfernt die neue Fassung es beim ersten Start. Die Oberfläche ist danach unter
  `http://` erreichbar (der Startmenü-Link folgt), Lesezeichen mit `https://` gehen nicht mehr,
  und Geräte liefern ohne STARTTLS ein, bis ein Zertifikat da ist. Stell unter *Einstellungen →
  TLS* ein Zertifikat aus (Let's Encrypt) oder importiere ein PFX einer internen CA; danach
  wechselt das Relay selbst auf HTTPS.
- **Mehrere Relays im selben Tenant:** Jedes Relay hat jetzt eine eigene App-Registrierung und
  einen eigenen Inbound-Connector mit dem Hostnamen im Namen. Auf jedem Relay einmal
  *Einrichtung → Schritt 3* („Erneut anmelden“) und *Schritt 4* („Connector nachziehen“)
  ausführen. Danach die alte App „EXO SMTP Relay“ und den alten Connector „EXO SMTP Relay -
  Inbound“ im Tenant löschen, sobald kein Relay sie mehr benutzt.
- **Rückweg über Port 587 mit Konto:** Exchange lehnt eine Mail ab, wenn das Konto kein
  „Senden als“ für die Absenderadresse hat. Prüfe „Senden als“ für jede Geräteadresse am Konto.
- **Update per Knopf von 0.2.56 aus:** Die Seite kann nach dem Tausch auf „Dienst startet
  neu …“ stehen bleiben. Das Update ist trotzdem durch; lade die Seite neu.
- **Testzertifikat (Staging) in Betrieb?** Unter *Einstellungen → TLS → Let's
  Encrypt* neu ausstellen oder die nächste Erneuerung abwarten; sie holt immer ein echtes.

**Was sich ändert**

- **Neu: Let's-Encrypt-Zertifikat automatisch über DNS (DNS-01).** Du wählst einen DNS-Provider
  (IONOS oder Azure DNS) und hinterlegst den Zugang; das Relay stellt das Zertifikat selbst aus
  und erneuert es, ohne dass Port 80 offen sein muss. Damit gehen auch Wildcards und mehrere Namen.
  Für Azure DNS gibt es die Anleitung `docs/azure-dns.md`.
- **Neu: Nach dem ersten Zertifikat wechselt das Relay selbst auf HTTPS.** Es startet neu, der
  Browser folgt auf die neue Adresse, auch unter Docker auf dem Port, über den du die Oberfläche
  aufrufst. Die alte `http://`-Adresse leitet danach weiter. Ein erneuertes Zertifikat übernimmt
  die Oberfläche ohne Neustart.
- **Neu: Zertifikat in der Einrichtung.** Schritt 2 prüft den Hostnamen im DNS und stellt danach
  das Zertifikat aus: Let's Encrypt (empfohlen) oder ein eigenes PFX einer internen CA. Der
  Schritt ist erst mit Zertifikat erledigt.
- **Neu: Testmail.** In Schritt 6 der Einrichtung bzw. unter *Einstellungen → Rückweg* schickt
  das Relay eine Testmail wie von einem deiner Geräte und zeigt die Antwort von Exchange samt
  Message-ID für die Nachrichtenablaufverfolgung. Ohne echtes Gerät: in Schritt 5 die Adresse
  `192.0.2.10` eintragen.
- **Neu: Antwort von Exchange im Protokoll** zu jeder zugestellten Mail, mit dessen interner
  Kennung.
- **Neu: Anzeige der Erneuerung.** Grün mit dem nächsten Termin, sonst gelb mit Grund und Frist;
  schlug die letzte Erneuerung fehl, steht der Fehler dort.
- **Neu: Eintrag unter „Einstellungen → Apps“ (Windows)** zum Deinstallieren.
- **Neu: Fußzeile** mit Version, Lizenz, Impressum und Datenschutz. Die Oberfläche lädt nichts
  von außen nach.
- **Geändert: Einfachere Anmeldung bei Microsoft (Schritt 3).** „Jetzt anmelden“, dann die
  Adresse aus dem Anmeldefenster einfügen; es geht von selbst weiter. Der Schritt nennt vorher
  jedes Recht mit Microsofts Beschriftung. Er fragt `Directory.Read.All` statt
  `Directory.ReadWrite.All` und nicht mehr `offline_access`.
- **Geändert: Verständliche Fehler beim Connector.** Ein kurzer Netzfehler wird einmal
  wiederholt; bleibt er, steht ein Satz mit Ursache und nächstem Schritt da, die Ausgabe von
  PowerShell ist aufklappbar.
- **Geändert: Das Relay meldet sich bei Exchange Online mit seinem Hostnamen**, nicht mit dem
  internen Rechnernamen. Die SMTP-Begrüßung nennt keine Software und Fassung mehr.
- **Geändert: Klare Antwort an nicht freigegebene Geräte:** sofort „554 5.7.1“ statt einer
  STARTTLS-Forderung.
- **Geändert: Aktualisieren mit Fortschritt und Abschlussdialog**, der nur einmal erscheint.
- **Geändert: Staging ist nur noch eine Probe** und ersetzt das laufende Zertifikat nicht.
- **Geändert: Texte der Oberfläche durchgesehen,** Zeitangaben in der eingestellten Zeitzone,
  Datumsangaben als TT.MM.JJJJ.
- **Behoben: Unter Linux füllte PowerShell das Journal** mit dem Quelltext des Exchange-Moduls.
- **Behoben: Postfachliste und Connector unter systemd** scheiterten am Heimatverzeichnis des
  Dienstkontos.
- **Behoben: „Too many open files“ unter Debian 13 (Python 3.13).**
- **Behoben: Deinstallation unter Windows** ließ Reste zurück oder brach im Installationsordner ab.

**Unterstützt:** Windows Server 2025, Linux mit systemd, Docker, Offline-Installation unter
Windows; Knopf-Update direkt ab 0.2.42.

## 0.2.82-beta — 2026-12-04 — HTTPS-Wechsel unter Docker auf dem richtigen Port

- **Behoben: Unter Docker sprang die Seite beim Wechsel auf HTTPS auf den falschen Port.** Ziel war
  der Port im Container (8080), nicht der, über den du die Oberfläche aufrufst (z. B. 8443). Jetzt
  bleibt die Seite auf deinem Port. Ebenso nennt das Band „Neustart nötig“ die Adresse mit deinem Port.
- **Geändert: Einrichtung Schritt 3, Adresse einfügen.** Nach dem Einfügen geht es von selbst weiter;
  der Knopf „Einrichtung fortsetzen“ verschwindet dann. Nur nach einem Fehler erscheint er wieder
  als „Erneut versuchen“.

Es ist nichts zu tun.

## 0.2.81-beta — 2026-12-04 — Verständliche Fehler beim Connector, Schritt 2 erst mit Zertifikat erledigt

- **Geändert: Connector anlegen wiederholt einen kurzen Netzfehler selbst.** Bricht die Verbindung zu
  Exchange Online unterwegs ab, versucht das Relay es nach 20 Sekunden einmal erneut. Bleibt es beim
  Fehler, steht ein Satz da, was passiert ist und was zu tun ist; die Ausgabe von PowerShell ist nur
  noch aufklappbar. Dasselbe gilt für „Anmeldung testen“ und „Connector prüfen“.
- **Geändert: Schritt 2 der Einrichtung ist erst mit Zertifikat erledigt.** Bis dahin zeigt sein Kopf
  gelb „Zertifikat fehlt“ statt grün den Hostnamen.
- **Behoben: „Letzter Vorgang“ unter Let's Encrypt zeigte das Datum noch als JJJJ-MM-TT** und Kürzel
  wie „DNS01“ und „ionos“. Jetzt steht dort etwa „DNS-01 über IONOS … gültig bis 04.03.2027“, auch für
  einen Eintrag aus einer älteren Fassung.
- **Geändert: Der Hilfetext zur Smarthost-Adresse nennt die Form, die die Einrichtung einträgt**
  (`firma.mail.protection.outlook.com` aus der Erstdomäne), und daneben die MX-Form einer eigenen Domäne.
- **Behoben: Auf der Seite Relay standen die Beschriftungen „Bereich“ und „Minuten“ versetzt.** Das
  Feld für den Handeintrag hat jetzt wie in der Einrichtung je eine Beschriftung für IP und Name.

Es ist nichts zu tun.

## 0.2.80-beta — 2026-12-04 — Azure DNS erprobt, Statuszeilen sofort aktuell, ein Datumsformat

- **Geändert: Azure DNS ist erprobt.** Die Auswahl nennt es nicht mehr „vorbereitet“. Neben dem Provider
  steht ein Link auf die Anleitung „Azure DNS vorbereiten“ (`docs/azure-dns.md`). Das Feld „Tenant-ID“
  sagt jetzt, welcher Tenant gemeint ist: der Tenant der Azure-Subscription mit der DNS-Zone, nicht
  zwingend der Microsoft-365-Tenant des Relays. Es ist nichts zu tun.
- **Geändert: Eine Reihenfolge für Let's Encrypt** an allen Stellen: erst „DNS-Provider testen“, dann
  ausstellen. Jeder Ausstellweg speichert vorher selbst, auch HTTP-01 und DNS-01 von Hand.
- **Behoben: Nach dem Ausstellen stand neben der Erfolgsmeldung noch „Kein Zertifikat“.** Die
  Statuszeilen zeigen das neue Zertifikat sofort. Der Kasten zur Erneuerung folgt sofort dem
  „Speichern“; bisher blieb er bis zum Neuladen grün, auch nach dem Wechsel auf Provider „keiner“.
- **Geändert: Der Hinweis beim Wechsel auf HTTPS verdeckt nichts mehr.** Er steht als Band unter der
  Kopfleiste, und die Seite rückt um seine Höhe nach unten. Seine zwei Teile heißen „Wechsel auf
  HTTPS, Teil 1 von 2“ und „Teil 2 von 2“.
- **Geändert: Datumsangaben überall als TT.MM.JJJJ**, auch „gültig bis“ der Zertifikate.
- **Geändert: Schritt 3 nennt neben jedem Recht die Beschriftung aus Microsofts Zustimmungsdialog** und
  erklärt die drei Standardeinträge, die Microsoft bei jeder Anmeldung dazusetzt.
- **Geändert: Testmail ohne echtes Gerät** — Schritt 6 und die README sagen, wie: in Schritt 5 die
  Adresse `192.0.2.10` von Hand eintragen.
- **Geändert: Kopieren-Knöpfe melden sich immer.** Antwortet die Zwischenablage nicht, markiert der
  Knopf den Text nach zwei Sekunden, statt stumm zu bleiben.

## 0.2.79-beta — 2026-12-03 — Erneuerungsanzeige mit Grund und Frist, HELO mit eigenem Hostnamen, breitere Protokollseite

- **Behoben: „Automatisch erneuern“ blieb nach der Wahl eines DNS-Providers leer**, und „Speichern“
  schaltete die automatische Erneuerung damit aus. Der Haken zeigt jetzt den gespeicherten Wert (ab Werk an).
  **Zu tun:** Hast du mit 0.2.78 DNS-01 mit Provider eingerichtet, prüfe unter Einstellungen → TLS, ob
  „Automatisch erneuern“ angehakt ist.
- **Geändert: Die Oberfläche zeigt, ob das Zertifikat automatisch erneuert wird** — grün mit dem
  Erneuerungstermin, sonst gelb mit Grund und Frist (z. B. „DNS-01 von Hand: DNS-Provider eintragen oder bis
  … von Hand erneuern“). Anzeige und Zeitplaner entscheiden mit derselben Prüfung. Schlug die letzte
  Erneuerung fehl, steht der Fehler dort.
- **Geändert: Das Relay meldet sich bei Exchange Online mit dem Hostnamen aus Schritt 2** statt mit dem
  internen Rechnernamen. Der interne Name steht damit nicht mehr in den Kopfzeilen jeder Mail.
- **Geändert: Der Hinweis zur Zustimmung nennt Microsofts Beschriftungen deutsch und englisch.**
- **Geändert: Die Rechte der Anmeldung in Schritt 3 stehen vollständig da**, nicht hinter „mehr“.
- **Geändert: Die Protokollseite ist breiter, und ihre Bildlaufleiste ist immer sichtbar.** Lange Zeilen
  (z. B. „Rechte im Token“) waren abgeschnitten.
- **Geändert: Nach dem Wechsel auf HTTPS** kündigt die Seite an, dass du dich einmal neu anmeldest; die
  Statuszeile nennt den Aussteller ausgeschrieben („Aussteller: Let's Encrypt YR1“).
- **Geändert: Kleinere Texte** — ein Satz zum DNS-Bedarf von Let's Encrypt in Oberfläche und Anleitung,
  der schwebende Hinweis nennt „Let's Encrypt“ statt „Hostname“, der Hinweis zum Herabstufen der Rechte
  ohne Widerspruch, Beschriftungen für alle Eingabefelder, Felder der Anmeldeseite so breit wie der Knopf,
  aktive und gesperrte Knöpfe deutlicher unterscheidbar.

## 0.2.78-beta — 2026-12-03 — Let's Encrypt empfohlen, Directory.Read.All, Seite bleibt beim Schritt, klarere Texte

- **Geändert: Zertifikat in Schritt 2 — Let's Encrypt steht oben und ist „Empfohlen“, das Zertifikat
  einer internen CA darunter als „2. Wahl“.** Gleich bei der Wahl steht die Folge: Mit einem internen
  Zertifikat erkennt Exchange Online das Relay nur an einer festen öffentlichen IP. Es ist nichts zu tun.
- **Geändert: Die Anmeldung in Schritt 3 fragt nach `Directory.Read.All` statt `Directory.ReadWrite.All`.**
  Das Relay schreibt nicht ins Verzeichnis; App-Registrierung und Dienstprinzipal deckt
  `Application.ReadWrite.All`. Das Protokoll nennt nach der Anmeldung die Rechte, die das Token wirklich
  trägt. Es ist nichts zu tun.
- **Geändert: Nach einer Aktion (Testmail, Gerät eintragen, Anmeldung …) bleibt die Seite bei dem
  Schritt, in dem du gearbeitet hast.** Bisher sprang sie nach dem Neuladen zu Schritt 1.
- **Geändert: Hinweis während des Neustarts nach dem ersten Zertifikat** — fest unter der Kopfleiste,
  mit Laufanzeige und der Adresse, auf die die Seite dann selbst wechselt.
- **Geändert: Nach dem Import eines Zertifikats einer internen CA** zeigt die Oberfläche den
  SHA-256-Fingerabdruck und sagt, wann du die Warnung des Browsers für die Einrichtung übergehen kannst.
- **Geändert: Die Testmail trägt Datum und Uhrzeit im Betreff.**
- **Geändert: Das Dashboard sagt, dass Testmails nicht in den Zahlen stehen**, und kennzeichnet sie in
  der Tabelle.
- **Geändert: Eindeutige Feldbeschriftungen** (z. B. „TLS-PFX-Datei“, „Auth-PFX-Datei“, „IP-Adresse
  des Geräts“, „Smarthost-Port“).
- **Geändert: Die Anmeldung erklärt die localhost-Fehlerseite** — warum sie kommt und warum das Kopieren
  der Adresse sicher ist. Der Hinweis zur Zustimmung gilt nur, wenn Microsoft danach fragt.
- **Geändert: Der Windows-Installer nennt die Adresse für andere Rechner mit vollem DNS-Namen**
  (z. B. `http://relay01.firma.local:8443/`) statt des NetBIOS-Namens.
- **Behoben: Das Protokoll beim Anlegen des Connectors war kaum lesbar** (hellgrau auf weiß).

Es ist nichts zu tun.

## 0.2.77-beta — 2026-12-03 — Eigenes PFX in der Einrichtung, Weiterleitung auf HTTPS, Zeitangaben in eigener Zeitzone

- **Neu: Eigenes Zertifikat (PFX) direkt in Schritt 2 der Einrichtung**, gleichrangig neben Let's
  Encrypt. Bei internen Namen (z. B. `.local`, `.lan`) empfiehlt der Assistent Let's Encrypt nicht
  mehr — es kann für sie nicht ausstellen — und bietet zuerst das PFX an. Es ist nichts zu tun.
- **Neu: Die alte `http://`-Adresse leitet nach dem Wechsel auf HTTPS weiter.** Bisher kam am selben
  Port nur eine leere Antwort, alte Lesezeichen wirkten wie ein ausgefallener Dienst. Es ist nichts zu tun.
- **Neu: Hinweis bei Zertifikaten einer internen CA.** Nach dem Import und unter Einstellungen → TLS
  steht, welche CA an die Arbeitsplätze verteilt werden muss, damit der Browser nicht warnt.
- **Neu: Schritt 3 nennt vor der Anmeldung die Rechte, nach denen Microsoft fragt,** und wozu jedes dient.
- **Neu: Neues Passwort zweimal eingeben**, dazu ein Hinweis, wie man ein vergessenes zurücksetzt.
- **Neu: Schritt 5 listet die eingetragenen Geräte.**
- **Geändert: PFX hochladen in festen Schritten** — Kennwort, Datei, dann der Knopf
  „TLS-Zertifikat (PFX) hochladen“ bzw. „Auth-Zertifikat (PFX) hochladen“. Bisher startete der Import
  schon bei der Dateiauswahl, wer das Kennwort danach eingab, importierte ohne. Die Statuszeile zeigt
  das neue Zertifikat sofort.
- **Geändert: Zeitangaben in der eingestellten Zeitzone** (Einstellungen → Betrieb → Zeitzone) statt
  in UTC, z. B. „03.12.2026 00:53“. Das gilt auch für die Ereignisse auf dem Dashboard.
- **Geändert: Die SMTP-Begrüßung nennt keine Software und Fassung mehr** („220 relay.example.com ESMTP“).
- **Geändert: „Automatisch erneuern“ (Let's Encrypt) ist nur wählbar, wenn es auch wirkt** — mit
  certbot (HTTP-01) oder einem DNS-Provider (DNS-01).
- **Geändert: Eindeutige Knöpfe** — „Smarthost testen“ und „DNS-Provider testen“ statt zweimal
  „Verbindung testen“, „Suche leeren“ und „Anzeige leeren“ im Protokoll.
- **Behoben: Ein Sprung auf einen Abschnitt (z. B. nach der Anmeldung zu Schritt 1) verdeckte die
  Überschrift unter der Kopfleiste.**
- **Behoben: Schritt 5 — Beschriftungen ungleich hoch, Feld „Name/Bemerkung“ ohne Beschriftung,
  Fehlermeldungen blieben nach der Korrektur stehen.**
- **Behoben: Der Windows-Installer nannte am Ende `.\uninstall.ps1`**, das es im Paketordner nicht gibt.
  Jetzt mit vollem Pfad und zusätzlich der Adresse für andere Rechner.

Es ist nichts zu tun.

## 0.2.76-beta — 2026-12-03 — Zeitangaben einheitlich

- **Behoben: Der Stand der Postfachliste stand im Rohformat da** („2026-12-02T23:33:57Z“). Jetzt wie
  überall „2026-12-02 23:33 UTC“. Es ist nichts zu tun.

## 0.2.75-beta — 2026-12-03 — Protokoll unter Linux nicht mehr mit PowerShell-Quelltext gefüllt

- **Behoben: Unter Linux füllte PowerShell das Systemprotokoll (Journal).** Bei jedem Abruf der
  Postfachliste und beim Connector schrieb PowerShell den Quelltext des Exchange-Moduls ins Journal —
  mehrere Megabyte pro Stunde. Das Relay ruft PowerShell jetzt mit eigenen Einstellungen auf, die das
  verhindern. Es ist nichts zu tun.
- **Behoben: Schritt 3 der Einrichtung zeigte den App-Namen ohne Hostnamen.** Es ist nichts zu tun.

## 0.2.74-beta — 2026-12-03 — Anmeldefenster links, Knopfzeile springt nicht mehr

- **Geändert: Das Anmeldefenster bei Microsoft öffnet sich links am Bildschirmrand.** So bleiben
  Anleitung und Eingabefeld der Einrichtung daneben sichtbar. Es ist nichts zu tun.
- **Behoben: Nach „Speichern“ sprang die Knopfzeile kurz zur Seite.** Der Hinweis „✓ gespeichert“
  steht jetzt am Ende der Zeile. Beim Ausstellen über DNS-01 sah das aus, als würde die Verbindung
  neu getestet. Es ist nichts zu tun.

## 0.2.73-beta — 2026-12-03 — Mehrere Relays in einem Tenant, Postfachliste unter systemd

- **Geändert: Jedes Relay hat seine eigene App-Registrierung und seinen eigenen Inbound-Connector.**
  Beide tragen jetzt den Hostnamen im Namen, z. B. „EXO SMTP Relay (relay.example.com)“. So stört ein
  zweites Relay im selben Tenant das erste nicht mehr (Auth-Zertifikat, Postfachliste, Connector). **Zu tun, wenn
  mehrere Relays im selben Tenant laufen:** auf jedem Relay Einrichtung → Schritt 3 („Erneut
  anmelden“) und Schritt 4 („Connector nachziehen“) einmal ausführen. Danach die alte App
  „EXO SMTP Relay“ und den alten Connector „EXO SMTP Relay - Inbound“ im Tenant löschen, sobald kein
  Relay sie mehr benutzt. Mit nur einem Relay im Tenant ist nichts zu tun.
- **Geändert: Weitere Texte berichtigt.** Unter anderem: Für die
  Zertifikatsvariante des Connectors genügt jedes Zertifikat einer öffentlichen CA, nicht nur Let's
  Encrypt; für STARTTLS genügt auch eines einer internen CA; einheitlich „Extern erlaubt“ und
  „Erledigt“/„Ausstehend“. Es ist nichts zu tun.
- **Behoben: Postfachliste und Connector unter systemd scheiterten.** PowerShell brach ab, weil es
  im Heimatverzeichnis des Dienstkontos nicht schreiben durfte. Die Aktualisierung zieht die Unit
  von selbst nach. Es ist nichts zu tun.
- **Behoben: Fehlermeldungen der Postfachliste begannen mitten im Text.** Jetzt steht die Ursache
  vorn. Es ist nichts zu tun.
- **Behoben: Der DNS-Vorschlag in Schritt 2 nannte auch interne Adressen** (z. B. die von Docker).
  Jetzt nur die Adresse, unter der Geräte den Server erreichen. Es ist nichts zu tun.

## 0.2.72-beta — 2026-12-02 — Texte der Oberfläche durchgesehen und berichtigt

- **Geändert: Texte der Oberfläche durchgesehen.** Einheitliche Begriffe (Auth-Zertifikat,
  Startpasswort, Banner, Relay), verständlichere Hinweise und Zeitangaben überall im selben Format.
  Es ist nichts zu tun.
- **Geändert: Protokoll-Schalter heißen „Live“, „Mitlaufen“ und „DEBUG zeigen“.** „Live“ hält nur die
  Anzeige an, nicht das Protokollieren. Es ist nichts zu tun.
- **Geändert: Dashboard-Kachel „Abgewiesene Geräte“** statt „Unbekannte Absender“ — gezählt wurden
  schon immer Geräte, nicht Absenderadressen. Es ist nichts zu tun.
- **Behoben: Port 587 mit Konto (Rückweg).** Der Hinweis behauptete, Exchange schreibe den Absender
  um. Tatsächlich lehnt Exchange die Mail ab, wenn das Konto kein „Senden als“ für die
  Absenderadresse hat. **Zu tun, falls du diesen Weg nutzt:** „Senden als“ für jede
  Geräteadresse am Konto prüfen.
- **Behoben: Falsche oder irreführende Meldungen rund um die Anmeldung bei Microsoft.** „Erneut
  anmelden“ sagt jetzt, dass die App wieder Exchange-Administrator bekommt; nach dem Herabstufen steht
  nicht mehr „mit Rolle Exchange-Administrator“; das Anmeldefenster meldet je nach Zweck das Richtige.
  Es ist nichts zu tun.
- **Behoben: Die Anmeldeseite nennt `admin`/`admin` nur noch, solange das Startpasswort gilt.**
  Es ist nichts zu tun.

## 0.2.71-beta — 2026-12-02 — Update-Dialog erscheint nur einmal

- **Behoben: Nach einem Update lief die Anzeige nach „Neu laden“ ein zweites Mal.** Das Update selbst
  lief nur einmal; die Seite hielt den Abschluss des Austauschs für ein neues Update und zeigte den
  Dialog erneut. Jetzt bestätigt „Neu laden“ bzw. „Später“ die neue Fassung, und der Dialog kommt
  nur einmal. Es ist nichts zu tun.

## 0.2.70-beta — 2026-12-02 — Einfachere erste Anmeldung, klarere Texte, Knopfzeilen mittig

- **Geändert: Verständlicher Text zu den Rechten der App (Einrichtung, Schritt 4).** Er erklärt
  sachlich, wozu das Herabstufen dient, und sagt je nach Stand, ob die App noch Admin-Rechte hat oder
  schon herabgestuft ist. Es ist nichts zu tun.
- **Geändert: Erste Anmeldung bei Microsoft einfacher (Einrichtung, Schritt 3).** Nach „Jetzt
  anmelden“ steht die Anleitung direkt am Eingabefeld, das Feld ist schon ausgewählt. Sobald du die
  Adresse aus dem Anmeldefenster einfügst, geht es von selbst weiter, und das Anmeldefenster
  schließt sich. Es ist nichts zu tun.
- **Geändert: „Banner“ statt „Band“** für die Hinweise oben auf der Seite. Es ist nichts zu tun.
- **Geändert: Hostname (Einrichtung, Schritt 2) klarer erklärt.** Einen öffentlichen DNS-Eintrag
  braucht nur Let's Encrypt über HTTP-01 — nur dabei wird das Relay von außen angesprochen.
  Es ist nichts zu tun.
- **Behoben: Text neben Knöpfen stand oben statt mittig.** Etwa das Ergebnis von „Verbindung testen“
  (DNS-01) oder „Fenster zeigt eine Fehlerseite?“ neben „Jetzt anmelden“ — jetzt überall vertikal
  zentriert. Es ist nichts zu tun.
- **Behoben: Nach „Anmelden und herabstufen“ stand immer „Eingerichtet“.** Jetzt erscheint das
  Ergebnis des Herabstufens, auch wenn es nicht geklappt hat. Es ist nichts zu tun.

## 0.2.69-beta — 2026-12-02 — Seite folgt dem Wechsel auf HTTPS, „DNS erneut prüfen“ nach dem Speichern

- **Behoben: Nach dem ersten Zertifikat blieb die Seite stehen.** Das Relay startete richtig neu und
  lief über HTTPS, die Seite zählte aber „seit … s“ und meldete nach 90 Sekunden, die Adresse sei
  nicht erreichbar. Jetzt: Die Seite sagt „Dienst wird neu gestartet“, wartet, bis
  der alte Dienst beendet ist, und öffnet dann die neue Adresse von selbst. Es ist nichts zu tun.

- **Behoben: Nach dem ersten Speichern des Hostnamens fehlte „DNS erneut prüfen“ (Einrichtung,
  Schritt 2).** Löste der Name beim Speichern noch nicht auf, gab es keinen Weg, nach dem
  DNS-Eintrag erneut zu prüfen — „Speichern“ blieb bei gleichem Namen gesperrt, und nur ein Umweg
  über einen anderen Namen half. Jetzt erscheint der Knopf direkt nach dem Speichern und ist
  hervorgehoben, solange der Eintrag fehlt. Es ist nichts zu tun.

## 0.2.68-beta — 2026-12-02 — Nach dem ersten Zertifikat selbst auf HTTPS

- **Geändert: Nach dem ersten Zertifikat wechselt das Relay selbst auf HTTPS.** Sobald ein
  Zertifikat vorliegt (Let's Encrypt über HTTP-01 oder DNS-01, PFX-Import), startet das Relay nach
  wenigen Sekunden von selbst neu und läuft danach über HTTPS; der Browser wechselt mit. Der Knopf
  im Band „Neustart nötig“ entfällt dafür. Das Band erscheint nur noch, wenn ein späteres
  Zertifikat einen bisherigen Namen nicht mehr trägt oder das Relay von Hand gestartet wurde
  (dann startet es niemand wieder). Es ist nichts zu tun.

## 0.2.67-beta — 2026-12-01 — Kein selbstsigniertes Zertifikat mehr, Hostname mit DNS-Prüfung, neuer Update-Dialog

- **Neu: Eintrag unter „Einstellungen → Apps“ (Windows).** Das Relay lässt sich wie jedes Programm
  deinstallieren. Dabei fragt es, ob auch die Daten gelöscht werden sollen; das Fenster bleibt bis
  Enter offen. Die angezeigte Version folgt auch Updates über die Oberfläche. Der Eintrag entsteht
  bei der nächsten Installation oder dem nächsten Aufruf von `install.ps1`.
- **Neu: Hostname wird beim Eintragen geprüft (Einrichtung, Schritt 2).** Der Name muss im
  internen DNS auf diesen Server zeigen — Geräte und Browser erreichen das Relay darüber. Fehlt
  der Eintrag, zeigt er auf eine andere Adresse oder nur per hosts-Datei auf 127.0.0.1, nennt der
  Schritt den nötigen Eintrag und bietet „DNS erneut prüfen“; erledigt ist er erst danach, und erst
  dann folgt Let's Encrypt. Im öffentlichen DNS braucht ihn niemand (außer für HTTP-01).
- **Neu: Band „Neustart nötig“ nach einem neuen Zertifikat.** Die Oberfläche übernimmt ein neues
  Zertifikat erst nach einem Neustart. Das Band nennt die neue Adresse und startet per Knopf neu;
  der Browser wechselt danach selbst dorthin, sobald er sie erreicht (neu anmelden). Erreicht er
  sie nicht, sagt die Seite das, statt auf eine tote Adresse zu springen.
- **Geändert: Kein selbstsigniertes Zertifikat mehr.** Ohne Zertifikat läuft die Oberfläche über
  HTTP (`http://localhost:8443`) und SMTP ohne STARTTLS; mit einem Zertifikat von Let's Encrypt
  oder als PFX-Import über HTTPS. Selbstsignierte Zertifikate brachten Warnseiten und wechselten
  beim nächsten Update-Neustart unangekündigt gegen das neue. Bei einer bestehenden
  Installation mit selbstsigniertem Zertifikat wird es beim ersten Start entfernt — die
  Oberfläche ist danach unter `http://` erreichbar (der Startmenü-Link folgt), Lesezeichen mit
  `https://` gehen nicht mehr, und Geräte liefern ohne STARTTLS ein, bis ein Zertifikat da ist.
  Ein PFX mit selbstsigniertem Zertifikat wird abgewiesen; Zertifikate einer internen CA gehen.
- **Geändert: Startmenü-Link folgt dem Zertifikat.** Ohne Zertifikat `http://localhost:<Port>`,
  mit Zertifikat `https://<Hostname im Zertifikat>:<Port>` — nie mehr ein Name, den das Zertifikat
  nicht trägt (bisher der Rechnername, mit Zertifikatswarnung).
- **Geändert: Aktualisieren mit Fortschritt und Abschlussdialog.** Während des Einspielens zeigt ein Kasten die
  vergangene Zeit und jeden Schritt; ist der Dienst nicht erreichbar, steht der Fehler des Browsers
  sofort darin. Am Ende ein Dialog mit Fazit, aufklappbarem Protokoll, „Kopieren“, „Später“ und
  „Neu laden“; er erscheint auch nach einem Neuladen der Seite, bis du ihn bestätigst. Ändert der
  Neustart die Adresse, findet die Seite den Dienst dort.
- **Behoben: Aktualisierungsseite hing nach einem Zertifikatswechsel.** Lag ein neues Zertifikat
  bereit, wurde es erst beim Update-Neustart aktiv; die offene Seite bekam danach drei Minuten
  „Failed to fetch“, obwohl das Update nach Sekunden fertig war.
- **Behoben: Erneuertes Zertifikat in der Oberfläche erst nach einem Neustart.** Nach einer
  automatischen Erneuerung lieferte die Oberfläche das alte Zertifikat bis zum nächsten Neustart
  aus. Jetzt übernimmt sie ein erneuertes (gleiche Namen) von selbst.
- **Behoben: Deinstallation mit `-RemoveData` ließ Reste zurück.** Ein noch laufender
  Python-Prozess des Relays oder eine von Windows weiter geladene `servicemanager.pyd` verhinderten
  das Löschen („Access denied“), auch beim zweiten Aufruf, wenn der Dienst schon entfernt war.
  Jetzt beendet `uninstall.ps1` übrig gebliebene Python-Prozesse des Relays; eine weiterhin geladene
  Programmdatei schiebt es nach `C:\ProgramData\exo-smtp-relay-rest` und lässt sie beim nächsten
  Neustart löschen — der Installationsordner ist danach weg.
- **Behoben: Stand-Tabelle unter Aktualisierung.** Beschriftung und Wert standen nicht auf einer
  Höhe, „Installationsart“ rutschte unter die Beschriftung.

Zu tun: Lief dein Relay mit selbstsigniertem Zertifikat, richte ein Zertifikat von Let's Encrypt
oder per PFX-Import ein; bis dahin läuft die Oberfläche über `http://` und SMTP ohne STARTTLS.

## 0.2.66-beta — 2026-12-01 — Entra-Anmeldung vereinfacht, Deinstallation aus dem Installationsordner

- **Geändert: Entra-Anmeldung im Assistenten vereinfacht.** In Schritt 3 klickst du nur noch
  „Jetzt anmelden“ und fügst danach die Adresse aus dem Anmeldefenster ein. Eine vorhandene
  Login-App des Relays wird dabei erkannt, sonst angelegt. Das gilt auch, wenn eine früher
  eingetragene Login-App im Tenant nicht mehr existiert.
- **Entfernt: Feld für eine fremde Login-App** (z. B. die des Gateways) in Schritt 3 und der
  zusätzliche Link „per Localhost (Copy-Paste)“; der Knopf geht diesen Weg selbst.
  Es ist nichts zu tun. Eine bereits eingetragene Login-App wird weiter für die Rechte-Logins
  benutzt, solange es sie im Tenant gibt.
- **Behoben: Deinstallation aus dem Installationsordner heraus.** `.\uninstall.ps1 -RemoveData`,
  in `C:\ProgramData\exo-smtp-relay\windows` aufgerufen, entfernte Dienst, Startmenü-Eintrag und
  Firewall-Regeln und brach dann rot ab („Cannot remove the item … because it is in use“). Jetzt
  wechselt das Skript vorher in den Elternordner und sagt das an. Hält ein anderes Programm noch
  eine Datei fest, kommt statt der Ausnahme eine gelbe Meldung mit dem Befehl zum Nachlöschen
  (Exit 3).
- **Behoben: `install.ps1` aus der Installation selbst wird abgewiesen.** Quelle und Ziel wären
  derselbe Ordner gewesen. Jetzt bricht das Skript vorher mit einem Hinweis ab und ändert nichts.
- **Behoben: Eine gescheiterte Testmail ist kein Zustellfehler der Geräte.** Bisher erschien
  danach das Band „Zustellfehler … Die Geräte erhielten 451“, obwohl kein Gerät eingeliefert
  hatte. Die Testmail steht weiter im Mail-Protokoll, zählt aber nicht mehr im Band, in den
  Tageszählern und in der Auswertung des Dashboards. Klappt eine Testmail, räumt sie das Band
  weiterhin ab: Der Rückweg ist dann nachweislich offen.
- **Behoben: Hinweise passend zur Betriebsart.**
  - Aktualisieren: Der Hinweis „Wechsel: `windows\install.ps1` aus dem anderen Paket“ erscheint
    nur noch unter Windows. Für Linux gibt es kein Offline-Paket.
  - Backup: Nach der Wiederherstellung nennt die Seite den Neustart-Befehl dieser Installation,
    unter systemd also `sudo systemctl restart exo-smtp-relay`. Bisher fehlte systemd. Das
    README im Archiv nennt alle drei Befehle.
  - Let's Encrypt: Der Hinweis `apt install certbot` erscheint unter Windows nicht mehr.
- **Behoben: Antwort an nicht freigegebene Geräte** zeigte „Relay ? Geraete eintragen“ statt
  eines Pfeils.

## 0.2.65-beta — 2026-11-30 — Staging ist nur eine Probe

- **Geändert: Staging installiert nichts mehr.** Bei Let's Encrypt über DNS-01 (von Hand und über
  einen DNS-Provider) gibt es die Option „Testumgebung (Staging)“. Bisher legte das Relay das
  Testzertifikat am Listener-Pfad ab. SMTP lieferte danach sofort ein Zertifikat aus, dem
  Exchange Online nicht traut, und nach dem nächsten Neustart galt das auch für die Oberfläche.
  Jetzt ist Staging eine **Probe**:
  - Das Zertifikat wird geholt und gelesen, aber nicht installiert. Das bisherige bleibt in
    Betrieb.
  - Die Probe ändert weder Methode noch Domain der automatischen Erneuerung.
  - Sie verlangt keinen Neustart.
  - Die Oberfläche meldet „Probe erfolgreich … nicht installiert“.
- **Geändert: Erneuerung holt immer Produktion.** Liegt noch ein Staging-Zertifikat aus einer
  älteren Fassung, ersetzt die nächste Erneuerung es durch ein echtes. Es ist nichts zu tun. Wer ein
  Staging-Zertifikat in Betrieb hat, stellt unter Einstellungen → Let's Encrypt neu aus oder
  wartet die Erneuerung ab.
- **Geändert: Härtung beim Start nennt die Datei.** Das Relay zieht beim Start die Rechte der
  Geheimnisdateien auf 600 (Ordner 700) nach. Im Protokoll stand bisher nur die Anzahl. Jetzt
  steht jede korrigierte Datei und jeder korrigierte Ordner mit ihrem Pfad relativ zum
  Datenverzeichnis darin (INFO, ohne Inhalt). Es ist nichts zu tun.

## 0.2.63-beta — 2026-11-27 — Datenbankverbindungen werden geschlossen (Python 3.13, Debian 13)

- **Behoben: Offene Datenbankverbindungen.** Unter Debian 13 (Python 3.13) konnte das Relay an
  „Too many open files“ scheitern, weil es Datenbankverbindungen offen ließ. Betrifft die
  Installation per systemd. Es ist nichts zu tun.

## 0.2.62-beta — 2026-11-27 — Testmail über den echten Weg, klare Abweisung nicht freigegebener Geräte

- **Neu: Testmail.** Unter Einrichtung Schritt 6 und Einstellungen → Rückweg schickt das Relay eine
  Testmail, als käme sie von einem deiner Geräte: Du wählst Absender, Empfänger und das Gerät,
  dessen Regeln gelten sollen. Die Nachricht läuft über **denselben Weg wie Post eines Geräts** —
  Annahme am eigenen Listener, Prüfung von Absenderdomäne und Ziel nach den Regeln des gewählten
  Geräts (z. B. „extern erlaubt“), Rückweg zu Exchange Online. Ein „zugestellt“ belegt damit den
  ganzen Weg, nicht nur die Verbindung (dafür gibt es weiter „Verbindung testen“).
  Das Ergebnis bleibt stehen: Zeitpunkt, Absender und Empfänger, **Message-ID** und die **Antwort
  von Exchange** (mit dessen interner Kennung), dazu der Weg zur Nachrichtenablaufverfolgung im
  Exchange Admin Center. Scheitert sie, steht dort der Grund und die Antwort, die ein Gerät bekäme.
  Die Zähler des gewählten Geräts bleiben unberührt. In Schritt 6 ist die Testmail empfohlen,
  nicht Pflicht: Sie braucht ein freigegebenes Gerät und die Postfachliste, und ein frisch
  angelegter Connector greift in Exchange oft erst nach einigen Minuten.
- **Neu: Antwort von Exchange im Protokoll.** Jede Zustellung protokolliert jetzt die Antwort von
  Exchange auf die Nachricht („250 2.6.0 <…> [InternalId=…] Queued mail for delivery“). Damit lässt
  sich eine Gerätemail in der Nachrichtenablaufverfolgung finden.
- **Geändert: Nicht freigegebene Geräte werden klar abgewiesen.** Bis 0.2.61 bekam ein Gerät, das
  nicht in der Liste steht, ohne STARTTLS zuerst „530 Must issue a STARTTLS command first“ und
  danach „554 5.7.1 Access denied“ — wer das las, suchte den Fehler am Zertifikat. Jetzt antwortet
  das Relay schon auf den Empfänger mit „554 5.7.1 Geraet <IP> nicht freigegeben — … Einrichtung
  Schritt 5 bzw. Relay → Geräte eintragen“, ohne STARTTLS zu verlangen. Angenommen wird nach wie
  vor nur von freigegebenen Geräten; bei allen anderen schützte die STARTTLS-Pflicht nur eine
  Sitzung, die ohnehin abgewiesen wurde. Unter *Relay* erscheinen solche Versuche wie bisher mit Absender
  und Empfänger. Es ist nichts zu tun.

## 0.2.61-beta — 2026-11-27 — Einrichtung: nächster Schritt am Kartenende, Ergebnisse bleiben stehen

- **Neu: Zustimmung angekündigt.** Vor jedem Anmeldeknopf (Einrichtung, Herabstufen, Admin-Recht
  holen) steht, dass Microsoft nach einer Zustimmung fragt: „Accept“, ohne den Haken
  „Consent on behalf of your organization“ — die eigene Zustimmung reicht, mit dem Haken gilt sie
  für alle Benutzer des Tenants.
- **Geändert: Schritt 4 (Inbound-Connector) neu geordnet.** Oben die Voraussetzungen (Zertifikat,
  Ergebnis des letzten Rechte-Laufs, „Modul und Anmeldung prüfen“), in der Mitte eingeklappt
  „Postfachliste, Rechte und Schlüssel der App“, ganz unten das Feld für die IP und der einzige
  blaue Knopf.
- **Geändert: Nach dem Anlegen ist Herabstufen der nächste Schritt — und der blaue Knopf.** Am
  Kartenende steht „Nächster Schritt: Rechte der App herabstufen“ mit Erklärung und dem Knopf;
  sonst behielte die App dauerhaft Exchange-Administrator. „Connector nachziehen“ liegt
  eingeklappt in der Pflege. Echte Fehler des letzten Herabstufens bleiben als Warnung sichtbar.
- **Geändert: Ergebnisse bleiben in der Karte stehen**, nicht nur kurz am Knopf: „✓ Connector
  angelegt am … UTC. Exchange erkennt das Relay am Zertifikat für <Hostname>“ (bzw. „an der IP …“),
  „✓ Rechte herabgestuft am … — Rolle Exchange-Administrator entfernt“ samt „Weiter mit Schritt 5“,
  die letzte Rechte-Messung, und in Schritt 5 „✓ Lernmodus läuft noch N Minuten für …“.
  Zeitpunkt und Variante des Connectors werden ab dieser Fassung gespeichert; ein früher
  angelegter Connector zeigt „✓ Connector angelegt.“ ohne Datum.
- **Geändert: Einheitlich in allen Karten:** genau ein blauer Knopf für die nächste nötige Aktion,
  danach kein weiteres Bedienelement. „Speichern“ beim Hostnamen wird grau, sobald einer gesetzt
  ist (dann ist Let's Encrypt der Schritt), „Client-ID speichern“ in Schritt 3 ist optional und grau.
- **Geändert: Platzhalter sehen nicht mehr wie Werte aus:** Beispiele beginnen mit „z. B.“
  (öffentliche IP `z. B. 203.0.113.10`, Hostname, Bereiche, Adressen) in Einrichtung,
  Einstellungen, Relay und Let's Encrypt.
- **Entfernt: `offline_access` bei der Anmeldung.** Das Relay benutzt nur das Zugriffstoken, nie
  ein Refresh-Token; der Scope erschien im Dialog als „Maintain access to data you have given it
  access to“. Es ist nichts zu tun. Eine bereits erteilte Zustimmung bleibt gültig, es wird nur
  weniger angefordert.
- **Behoben: Login endete auf „DNS_PROBE_FINISHED_NXDOMAIN“.** Sobald der öffentliche Hostname an
  der Login-App eingetragen war, nahm das Relay ihn als Rückadresse für jede Anmeldung — auch wenn
  der Browser die Oberfläche über eine andere Adresse aufrief und den Namen nicht auflösen konnte.
  Jetzt gilt die Adresse, über die du die Oberfläche gerade aufrufst; ist sie an der Login-App
  nicht eingetragen, läuft die Anmeldung über localhost mit Einfügen. Neben jedem Anmeldeknopf
  steht zusätzlich „Fenster zeigt eine Fehlerseite? Adresse hier einfügen“. Es ist nichts zu tun.
- **Behoben: Hilfetexte zu Hostname und TLS korrigiert.** Der Hostname muss nur für Let's Encrypt
  über HTTP-01 von außen erreichbar sein.

## 0.2.60-beta — 2026-11-27 — Let's Encrypt im Einrichtungsassistenten, Aktualisierungsseite hängt nicht mehr

- **Neu: Einrichtung, Schritt 2 (Hostname): Let's Encrypt als empfohlener Weg.** Sobald der
  Hostname steht, stellt der Assistent das Zertifikat selbst aus: HTTP-01 (Port 80) oder DNS-01
  mit DNS-Provider (z. B. IONOS), dann „ausstellen“ — mit denselben Möglichkeiten wie unter
  Einstellungen → TLS. Liegt ein Zertifikat von Let's Encrypt vor, steht dort „Ausgestellt von
  Let's Encrypt … gültig bis …“. Die Erkennung über die feste öffentliche IP ist sichtbar als
  Alternative genannt.
- **Geändert: Schritt 4 (Connector)** sagt, welche Variante passt: mit Let's-Encrypt-Zertifikat das
  Feld für die IP leer lassen, ohne Zertifikat geht nur die IP-Variante, mit Verweis auf Schritt 2.
- **Behoben: Aktualisierungsseite hing bei „Dienst startet neu …“.** Bis 0.2.59 zeigte JEDER
  gescheiterte Abruf diesen Text, ohne Zeitlimit: kein Netz, 401, eine Anmeldeseite statt JSON
  und 5xx. Jetzt wird der Abschluss über den **Versionsvergleich** erkannt (gemeldete Fassung ≠
  Fassung beim Laden der Seite), dann erscheint ein Dialog „Update erfolgreich! vX → vY“, „Neu
  laden“ lädt die Seite. 401 oder Anmeldeseite heißt: Dienst ist wieder da, die Seite lädt neu
  (bei abgelaufener Sitzung zur Anmeldung). Ist der Dienst 3 Minuten lang nicht erreichbar oder
  antwortet er weiter mit einem Fehler, steht die echte Meldung samt Pfad des Protokolls da, mit
  „Seite neu laden“. Hinweis: Das greift ab der ersten Seite, die von 0.2.60-beta ausgeliefert
  wurde. Ein Update, das noch von einer älteren Seite aus gestartet wird, läuft mit deren
  JavaScript.
- **Behoben: Log-Seite** stand nach einem Neustart auf „Verbinde…“. Jetzt lädt sie sich selbst neu.

Es ist nichts zu tun.

## 0.2.59-beta — 2026-11-27 — Dateidatum in den Paketen, Hinweis zur localhost-Fehlerseite

- **Geändert: Einrichtung, erster Login:** Die Anleitung für die `localhost`-Fehlerseite steht
  jetzt in einem Warnkasten statt im Fließtext: „**Die Fehlerseite ist normal.** Kopiere die
  **komplette Adresse aus der Adressleiste** dieses Fensters und füge sie unten ins Feld ein.“
  Derselbe Kasten erscheint auch beim Login für Rechte hoch- oder herabstufen. Im Dark Mode lesbar,
  auch auf schmalen Bildschirmen ohne seitliches Scrollen.
- **Geändert: Dateidatum in den Paketen.** Die Dateien in den Paketen tragen das Datum der Fassung
  statt 01.01.2020.

Es ist nichts zu tun.

## 0.2.58-beta — 2026-11-27 — Fußzeile

- **Neu: Fußzeile auf jeder Seite** der Oberfläche (auch Anmeldung und Rückmeldeseite der
  Einrichtung): Logo und Name des Anbieters, Produkt und laufende Version, Links zu
  Produktseite, GitHub, Blog, Lizenz (Apache-2.0), Impressum und Datenschutz. Das Logo wird lokal
  ausgeliefert, das Relay lädt nichts von außen nach (auch offline vollständig).

Es ist nichts zu tun.

## 0.2.57-beta — 2026-11-27 — Let's Encrypt DNS-01 über die DNS-API (IONOS; Azure DNS vorbereitet)

- **Neu: DNS-01 automatisch.** Mit einem DNS-Provider legt das Relay den TXT-Record
  `_acme-challenge.<name>` selbst an, wartet, bis er auf **jedem autoritativen Nameserver** steht
  (Zeitlimit `DNS01_WARTEN_S`, Vorgabe 300 s), löst die Prüfung aus und entfernt **immer** nur
  seinen eigenen Wert wieder, auch wenn etwas scheitert. Fremde TXT-Records unter demselben Namen
  (SPF, Nachweise, ein zweiter ACME-Wert) bleiben stehen. Mehrere Namen (Komma) und **Wildcards**
  (`*.example.com`) gehen nur auf diesem Weg. Keine neue Abhängigkeit; das Offline-Paket bleibt
  unverändert.
  **Grenzen:** Die Sichtbarkeitsprüfung braucht UDP/TCP 53 nach außen. Ist das gesperrt, wartet
  das Relay das Zeitlimit ab und versucht es trotzdem. Ein CNAME auf `_acme-challenge` wird nicht
  verfolgt. HTTP-01 und DNS-01 von Hand nehmen weiter genau einen Namen ohne Wildcard.
- **Neu: Methodenschalter `LE_METHODE`** (`http01` | `dns01`) für Ausstellen UND Erneuern. Der
  Zeitplaner erneuert DNS-01-Zertifikate über die DNS-API, ohne certbot zu fragen. Ein importiertes
  bzw. fremdes Zertifikat überschreibt er nicht. Vorgabe unter Windows `dns01` (dort gibt es kein
  certbot), sonst `http01`. Wer über HTTP-01 bzw. DNS-01 ausstellt, setzt den Schalter mit.
- **Neu: DNS-Provider IONOS und Azure DNS.** IONOS braucht einen API-Schlüssel der Form
  `<Präfix>.<Geheimnis>`. **Azure DNS** (App-Registrierung oder verwaltete Identität) ist
  vorbereitet, aber nicht gegen ein echtes Azure erprobt.
- **Neu: Oberfläche:** Einstellungen → TLS-Zertifikat → Let's Encrypt: Methode, Provider, Felder je
  Provider, „Verbindung testen“ (liest nur die Zonen), „Zertifikat über DNS-01 ausstellen“ (mit
  Testumgebung). DNS-01 von Hand bleibt für „kein Provider“.
- **Neu: Zugangsdaten der DNS-Provider** (`DNS01_IONOS_SECRET`, `DNS01_AZURE_CLIENT_SECRET`) liegen
  in `data/settings.json` wie die übrigen Zugangsdaten. Die Oberfläche zeigt sie nur maskiert.
  Protokoll, Status und API-Antworten enthalten sie nie, auch wenn die API den Schlüssel in ihrer
  Fehlermeldung wiederholt.

Es ist nichts zu tun.

## 0.2.56 — 2026-11-26 — Stable: Korrekturen 0.2.43-beta bis 0.2.56-beta, Lieferkette, Offline-Paket, robuster Installer und Updater

Erste stabile Fassung seit **0.2.42**. Fasst 0.2.43-beta bis 0.2.56-beta zusammen — Einzelheiten in
deren Abschnitten unten. **0.2.52-beta nicht verwenden** (nur als Abbild erschienen) — auf 0.2.53-beta
oder neuer aktualisieren.

**Zu tun beim Update**

Zu tun: nur unter Windows ohne nachgeladene Wurzelzertifikate (einmal `windows\install.ps1`) und
unter Docker mit eigenem `entrypoint:` bzw. `user:` etwas; das Übrige zieht das Update selbst nach.

- **Windows ohne nachgeladene Wurzelzertifikate** (frischer Server, auf dem nie ein Browser GitHub
  aufgerufen hat): Die alte Fassung scheitert bei „Aktualisierung prüfen“ mit
  `CERTIFICATE_VERIFY_FAILED`. Dann **einmal `windows\install.ps1`** aus dem neuen Paket als
  Administrator ausführen; danach geht das Update per Knopf. Das Upgrade per `install.ps1` behält
  Kennwort, Port, Dienst-Umgebung und Firewall-Einschränkungen.
- **Docker:** Das Abbild startet über `docker-entrypoint.sh` als root, macht `/app/data` für
  `appuser` (uid 1000) beschreibbar und wechselt dann auf `appuser`; der Dienst läuft nie als root.
  `docker compose pull && docker compose up -d`. Einen eigenen `entrypoint:` in
  `docker-compose.yml` herausnehmen; mit `user:` muss `./data` diesem Nutzer gehören.
- **Rechte auf `data\`** (Windows) werden erzwungen — durch `install.ps1` UND jetzt auch beim
  Knopf-Update (dieselbe Funktion). Fremde Einträge werden entfernt und im Status gemeldet.
- **Offline-Server:** `exo-smtp-relay-0.2.56-windows-offline.zip` (README → Offline-Installation);
  eine damit installierte Instanz aktualisiert ohne PyPI.
- **systemd-Units und der Dienst-Wrapper werden mitgezogen.** Hat ein älterer Updater getauscht
  (Knopf ab 0.2.42), holt die neue Fassung das beim ersten Start nach (**Nachbereitung, nach ca.
  90 s**): Units nach `/etc/systemd/system` (angepasste bleiben und werden gemeldet), `data\`-Rechte,
  Neustart des Windows-Dienst-Wrappers. Das Ergebnis steht unter *Aktualisierung*.
- **Windows:** Die Wiederherstellung des Dienstes (`sc failure … restart`) wird gesetzt — von
  `install.ps1` und vom Updater, sobald ein Wrapper-Neustart ansteht.

**Das Wichtigste**

- **Lieferkette:** Python-Pakete nur mit Prüfsummen (`pip --require-hashes`); Python-Installer und
  ExchangeOnlineManagement von festen Adressen mit fester SHA256 und geprüfter Authenticode-
  Signatur; kein ungeprüfter Download.
- **Windows-Offline-Paket** für Server ohne Internetzugang.
- **`install.ps1`:** nur atomares Verschieben, Selbstheilung von Resten, Sperrtest, Rücknahme mit
  Merker und Lauf-ID, Lebenszeichen vor „Aktualisiert“, Rücknahme von Abhängigkeiten, Port und
  Firewall; Python 3.11–3.13; Dienst auch ohne Python im PATH; Dienststart mit Wiederholung.
- **Updater:** Rücknahme nur des eigenen Tauschs (Lauf-ID), ehrlich gemeldet und wiederholbar;
  offene Rücknahme wird beim Dienststart (Windows-Wrapper, systemd `ExecStartPre`) oder per Knopf
  nachgeholt; robustes Schreiben, Status wird nachgetragen; Units und Dienst-Wrapper mitgezogen.
- **TLS:** selbstsigniertes Zertifikat für FQDN und Rechnernamen, auch über 64 Zeichen.

**Unterstützt:** Windows Server 2025, Linux mit systemd, Docker, Offline-Installation unter Windows;
Knopf-Update direkt ab 0.2.42.

**Bekannt:** Nach einem Knopf-Update ab 0.2.55 bleibt `sc qfailure ExoSmtpRelay` leer, bis ein
Wrapper-Neustart ansteht oder `install.ps1` läuft — funktional ohne Folgen.

## 0.2.56-beta — 2026-11-25 — Nachbereitung durch die neue Fassung (Bootstrap)

- **Bootstrap-Lücke geschlossen:** Der Knopf-Tausch läuft aus dem
  INSTALLIERTEN Updater. Ein Updater bis
  0.2.54 kennt weder das Mitziehen der Units noch die `data\`-Rechte noch den Wrapper-Neustart; bei
  0.2.54→0.2.55 (und ab 0.2.42) kamen sie also erst beim übernächsten Update. Jetzt bereitet die
  NEUE Fassung selbst nach: Beim ersten Start (90 s verzögert, damit ein laufender alter Tausch
  fertig ist) legt sie, falls `data/update/nachbereitet.json` nicht ihre Fassung nennt, einen
  Auftrag „nachbereiten“ in den bestehenden Auftragsweg. Ausgeführt wird er mit NEUEM Code, auch
  vom Wrapper aus 0.2.54. Die Nachbereitung macht dasselbe wie der Tausch, ist idempotent, läuft einmal je Fassung, stoppt
  den Dienst nicht und meldet ihr Ergebnis im Status; Fehler sind WARNUNGEN. Der neue Tauscher und
  `install.ps1` vermerken die Nachbereitung selbst, dann gibt es keinen zweiten Auftrag.
- **Korrekturen gegenüber 0.2.55-beta:**
  - **systemd, pip in der Rücknahme beim Start:** `ExecStartPre` läuft mit
    `WorkingDirectory=app/`; die Rücknahme tauscht `app/` weg, pip scheiterte.
    Jetzt laufen pip, PowerShell und `systemctl` im Updater immer in der Installationswurzel.
  - **systemd, alte Unit zu früh:** Scheiterte die Rücknahme teilweise, war die ALTE Unit
    (ohne `ExecStartPre`) schon zurück — ein Neustart holte nichts mehr nach; die 0.2.56-
    Nachbereitung deckt das nicht ab (am Platz liegt dann die alte Fassung). Jetzt kommen die
    alten Units erst, wenn die Rücknahme VOLLSTÄNDIG gelungen ist; solange sie offen ist, bleibt
    die Unit mit `ExecStartPre` stehen. `ExecStartPre=-+…`: ein Fehlschlag (etwa
    eine zurückgeholte ältere Fassung ohne den Befehl) blockiert den Start nie.
  - **Windows, Wrapper-Neustart blieb aus:** Die geplante Aufgabe konnte dauerhaft
    „Queued“ bleiben. Jetzt: Der Wrapper beendet sich nach dem Ablauf selbst (nach Anhalten der
    Anwendung, ohne SERVICE_STOPPED), die **SCM-Wiederherstellung** (`sc failure … restart`, setzt
    `install.ps1` und der Tauscher) startet ihn neu — ohne Aufgabenplanung. Bestätigt der neue
    Wrapper den Neustart nicht binnen 5 min, zeigt der Status eine WARNUNG mit
    `Restart-Service ExoSmtpRelay`.
  - **Status blieb auf „startet“:** Ein nicht geschriebener Status wartet in
    `status.ausstehend.json` und wird vor jedem Ablauf, beim Dienststart und bei jeder Abfrage der
    Oberfläche nachgetragen; die Anzeige nimmt ihn sofort.
  - **Bootstrap:** Knopf von ≤0.2.54 auf 0.2.56 löst die Nachbereitung aus
    (kein `nachbereitet.json` vom alten Tauscher).
- Bleibt bestehen und ist so gewollt: Nimmt ein ALTER Updater zurück, stellt er die alte Unit
  ohne `ExecStartPre` wieder her — das ist die alte Fassung; die nächste neue bereitet wieder nach.

Es ist nichts zu tun.

## 0.2.55-beta — 2026-11-25 — Offene Rücknahme: Nachholen überall, robustes Schreiben, BOM

Korrekturen gegenüber 0.2.54-beta.

- **systemd holte eine offene Rücknahme nie nach.** Ohne Weboberfläche gab es keinen Weg;
  `systemctl restart exo-smtp-relay` (das der Status empfahl) half nicht; startete die neue
  Fassung später doch, lehnte der Knopf mit 409 „Keine neuere Fassung bekannt“ ab. Jetzt:
  - **Ein gemeinsamer Pfad beim Dienststart:** Windows über
    den Dienst-Wrapper, systemd über `ExecStartPre=+… update_tausch.py nachholen` (als root, vor
    der Anwendung, blockiert den Start nie).
  - Der **Knopf beauftragt bei offener Rücknahme das Nachholen** („Rücknahme nachholen“) statt
    abzulehnen; die Seite Aktualisierung zeigt die offene Rücknahme an.
  - Der Status nennt den **plattformrichtigen** Befehl (Linux: `systemctl restart`, Windows:
    `Restart-Service` oder `install.ps1`) und kündigt an, dass der nächste Dienststart die vorige
    Fassung zurückspielt — auch wenn die neue inzwischen läuft.
- **Gesperrte status.json brach den Ablauf ab (Windows).** Ein fremder Leser ohne
  FileShare.Delete ließ `os.replace` mit WinError 5 scheitern; die neue Fassung lief dann ohne
  Überwachung bzw. der Status hing auf „startet“. Jetzt wiederholt der Updater das Schreiben mit wachsender
  Pause (bis ≈ 10 s); der Status bricht den Ablauf nie ab (Fehler auf stderr). Kritische Merker
  (Tausch-Merker, `ruecknahme_offen.json`) werden ebenso wiederholt; scheitert der Tausch-Merker
  endgültig, endet der Lauf, bevor etwas getauscht ist.
- **BOM.** `install.ps1` schrieb die offene Rücknahme mit `Set-Content -Encoding UTF8`
  zurück — unter PS 5.1 mit BOM; Python las `{}`, „nichts offen“, das Ereignisprotokoll meldete
  „nachgeholt“. Jetzt schreibt `install.ps1` ohne BOM
  und liest UTF-8 ausdrücklich; der Updater liest beides. **Unlesbar ist nicht „nichts offen“**,
  sondern FEHLER mit Hinweis; „nachgeholt“ nur bei echtem Erfolg. Ebenso
  der Tausch-Merker und die Status-Anzeige.
- **Status nach `install.ps1`:** Nach erfolgreichem `install.ps1` bei offener Rücknahme schreibt der Installer den
  Updater-Status neu (statt weiter „UNVOLLSTÄNDIG“).
- **Windows: was bisher nur `install.ps1` setzte, zieht jetzt auch der Knopf nach.**
  (a) **Rechte auf `data\`** (erzwungen seit 0.2.48-beta): Der Tauscher ruft nach dem Tausch
  `windows\install.ps1 -NurDatenRechte` auf — dieselbe Regel wie die
  Installation. Entfernte Einträge stehen im Status; Scheitern bricht nichts
  ab, steht aber als WARNUNG da. (b) **Dienst-Wrapper:** Den neuen Wrapper lud Windows
  erst beim nächsten Dienstneustart. Der Wrapper meldet beim Start seine Fassung;
  weicht die Datei auf der Platte davon ab — nach einem Tausch oder einer
  Rücknahme —, plant der Tauscher den Neustart des Windows-Dienstes per einmaliger Aufgabe als
  SYSTEM ein (nicht aus dem Dienst heraus), die sich danach löscht. Der neue Wrapper bestätigt im
  Status („Dienst-Wrapper neu gestartet (Fassung …)“), eine falsche Fassung ist eine WARNUNG;
  ist der Neustart nicht einplanbar, nennt der Status `Restart-Service ExoSmtpRelay`.
  Seit v0.2.42 unverändert und daher nicht nachzuziehen: Dienst-Umgebung, Firewall-Regeln,
  Startmenü-Link und Dienstregistrierung; die Python-DLLs (seit 0.2.48-beta) braucht nur, wer Python
  ohne PATH-Eintrag hat — solche Installationen liefen vorher nicht.
- **Der Updater zieht die systemd-Units mit** (Dienst, Update-Service, `.path`). Bisher bekam
  wer per Knopf aktualisierte nie eine neue Unit — das Nachholen beim Start (`ExecStartPre`) wäre
  genau dort wirkungslos geblieben. Der Tauscher (root) vergleicht die Units im Paket mit
  `/etc/systemd/system`: bei Abweichung die alte nach `.update-alt/einheiten`, die neue hinein,
  `daemon-reload` — im selben Merker und mit derselben Lauf-ID wie der Tausch; die Rücknahme
  stellt die alten Units wieder her (ebenfalls mit `daemon-reload`). **Vom Betreiber angepasste
  Units werden nicht überschrieben:** Weicht die installierte Unit von jeder bekannten
  Release-Fassung ab, bleibt sie, und der Status meldet es. Drop-ins unter
  `*.service.d` bleiben immer unberührt.

Es ist nichts zu tun.

## 0.2.54-beta — 2026-11-25 — Updater: Rücknahme nur des eigenen Tauschs, ehrlich und wiederholbar

Korrekturen gegenüber 0.2.53-beta.

- **Fremder Rückfallstand:** Fehlte im Merker von `.update-alt` das Feld
  „nach“ (Updater ≤ 0.2.49, auch 0.2.42 stable), galt er als der eigene. Scheiterte dann das
  Beiseitelegen des alten `.update-alt` (Sperre in `.update-alt\windows`) — bevor der neue
  Merker stand —, holte die Rücknahme `app\` aus der VORVORIGEN Fassung zurück; `windows\`
  scheiterte, gemeldet wurde „läuft weiter“. Jetzt trägt jeder Tausch eine **Lauf-ID** (wie
  `install.ps1`); zurückgenommen wird nur ein Rückfallstand mit genau dieser ID. Fehlt sie oder
  ist sie fremd, wird nichts angefasst („nichts zurückgenommen, nichts verändert“).
- **Rücknahme scheitert selbst (Doppelfehler):** Startete die neue Fassung nicht UND war
  eine Programmdatei in `app\` während der Rücknahme gesperrt, verwarf der Updater das Ergebnis und meldete
  „zurückgerollt … läuft wieder“ — bei neuer VERSION und ohne Listener. Jetzt: Status FEHLER
  („Rücknahme UNVOLLSTÄNDIG“, Fassung am Platz, Hinweis auf `install.ps1`), und
  `data\update\ruecknahme_offen.json` hält die Rücknahme fest. Sie wird beim nächsten
  Dienststart (Windows-Dienst-Wrapper, bevor die Anwendung startet) bzw. vor dem nächsten Auftrag
  erneut versucht; ein neuer Tausch beginnt erst, wenn sie gelang. Die Rücknahme ist
  wiederholbar: schon zurückgeholte Teile werden übersprungen.
- **Abhängigkeiten in der Rücknahme:** `.update-alt` samt Merker verschwindet erst NACH pip —
  scheiterte pip, war der Merker bisher weg und ein Nachholen hätte Erfolg ohne Abhängigkeiten
  gemeldet. Der pip-Bedarf steht im Merker.
- **Reste:** `*.relay-verworfen` gescheiterter Rücknahmen räumt der nächste erfolgreiche Lauf weg;
  was sich nicht löschen lässt, steht im Status.
- **`install.ps1` und offene Rücknahme:** Der Installer verwirft eine offene Updater-Rücknahme
  vor dem Dienststart (sonst spielte der Wrapper beim Start eine ältere Fassung über die gerade
  installierte) und stellt sie bei eigenem Abbruch wieder her.
- **Kosmetik:** `install.ps1` zeigt aus `service.log` nur Zeilen ab dem Startversuch, als
  UTF-8 gelesen (bisher alte Zeilen vom Vortag in falscher Kodierung).
- systemd: Die offene Rücknahme holt der nächste Auftrag nach (Knopf) bzw. ein Aufruf von
  `update_tausch.py ablauf` ohne Auftrag.

Es ist nichts zu tun.

## 0.2.53-beta — 2026-11-25 — 0.2.52-beta nicht verwenden, Dienststart mit Wiederholung

**Zu tun:** 0.2.52-beta nicht verwenden — auf 0.2.53-beta oder neuer aktualisieren.

- **`install.ps1` startet den Dienst bis zu dreimal** (10 s Pause) und meldet
  jeden Fehlschlag mit dem SCM-Ereignis und dem Ende von `service.log`; erst wenn alle Versuche
  scheitern, bricht der Lauf ab (Rücknahme). Ob die Fassung trägt, entscheidet weiter das
  Lebenszeichen. Gilt auch für den Start nach einer Rücknahme.


## 0.2.52-beta — 2026-11-25 — Rücknahme bei gleicher Fassung

- **Behoben: Rücknahme, wenn dieselbe Fassung noch einmal installiert wird und die neue nicht
  startet.** Bisher blieb ein Gemisch aus alter und neuer Fassung zurück. Jetzt legt die Rücknahme
  den neuen Stand dieses Laufs immer ganz beiseite und holt die Sicherung vollständig zurück.
- **Updater nicht betroffen:** Gleiche Fassungen tauscht er nicht, und seine Rücknahme legt das
  Neue immer ganz beiseite und holt das Alte ganz zurück.
- **Außerdem (Windows-Installer):** `install.ps1` verschiebt Ordner nur noch atomar und nie auf
  ein vorhandenes Ziel; Reste früherer Läufe (`*.relay-sperrtest`, `*.relay-verworfen`) führt es zu
  Beginn selbst zurück. Ließ sich die gesicherte Fassung nicht zurückholen, bleibt die neue am
  Platz und die Rücknahme meldet „UNVOLLSTAENDIG“; ein leerer Ordner gilt nie als Sicherung.

Zu tun: 0.2.52-beta nicht verwenden, sondern auf 0.2.53-beta oder neuer aktualisieren.

## 0.2.49-beta — 2026-11-25 — Rücknahme: hash-lose Vorfassung, Sperre während des Lebenszeichens

Korrekturen gegenüber 0.2.48-beta:

- **Rücknahme auf eine Fassung mit Lock-Datei ohne Prüfsummen:** 0.2.42 und 0.2.44-beta
  haben keine Hashes; die Rücknahme installierte deren Lock mit `--require-hashes`, pip brach
  ab („Hashes are required“), die neuen Pakete blieben (idna). Jetzt wird eine Lock ohne
  Prüfsummen so installiert wie damals, ohne den Schalter — in `install.ps1` UND im Updater
  (Rückfall), weiterhin derselbe Weg. Jede Lock ab
  0.2.47 trägt Prüfsummen.
- **Sperre erst während der Lebenszeichen-Wartezeit:**
  a) Dienst-Umgebung und Firewall folgen jetzt EINER Regel: Port zurück, wenn `app\`
     zurückkam (das ist der Code, der läuft), sonst beide nicht — mit Meldung. Bisher ging die
     Firewall zurück, `WEBUI_PORT` nicht.
  b) Merker `.install-alt\zurueckholen.json` (Teile, Fassung, Port): Der nächste Lauf holt
     diese Teile zurück — auch über die verworfene neue Fassung am Platz — oder bricht ab,
     ohne die Sicherung anzufassen. Bisher hielt er die neue `windows\` für „am Platz“ und
     löschte die Sicherung der alten. Jeder kopierte Ordnerteil trägt `.relay-fassung`; die
     Rücknahme meldet, wenn am Platz ein Teil einer anderen Fassung liegt.

Es ist nichts zu tun.

## 0.2.48-beta — 2026-11-25 — Stable-Kandidat: Rücknahme des Windows-Installers korrigiert

- **Gesperrter Ordner beim Upgrade:** Lag ein Programm mit Arbeitsverzeichnis in
  `windows\`, war `app\` schon nach `.install-alt\` verschoben, `windows\` nicht. Die Rücknahme
  meldete fälschlich „unveraendert“, `app\` fehlte, der Dienst startete nicht; ein zweiter Lauf
  **löschte die einzige Sicherung** („Rest eines frueheren Laufs entfernt“). Jetzt:
  Sperrtest VOR dem ersten Verschieben (jeder Teil probeweise umbenannt) — ist einer gesperrt,
  wird nichts verschoben und das stimmt dann auch; die Rücknahme richtet sich nach dem
  tatsächlichen Inhalt von `.install-alt\`; ein Rest früherer Läufe wird erst zurückgeholt,
  gelöscht nur, wenn alle Teile am Platz sind; das Neue wird vor dem Zurückschieben beiseite
  umbenannt statt gelöscht, und eine unvollständige Rücknahme lässt die Sicherung liegen und sagt es.
- **Neue Fassung startet, lauscht aber nicht:** Die neue Fassung brach beim Start ab, der
  Dienst war „Running“, `/health` blieb leer — trotzdem Exit 0 und „Aktualisiert“. Jetzt wartet
  der Installer bis 60 s auf `/health` des wirksamen Ports mit der Soll-Version; sonst Rücknahme
  der Fassung **samt Web-Port in der Dienst-Umgebung und in der Firewall** (bisher nicht
  zurückgenommen).
- **Meldungen zu den Rechten auf `data\`:** „entfernt auf …“ und „Vererbung wieder an …“ erscheinen erst, wenn das
  Zurücksetzen gelungen ist.
- Die Rücknahme installiert in jedem Fall die Lock-Datei der vorigen Fassung neu.
- **Außerdem (Windows-Installer):** Rechte auf `data\` werden erzwungen — genau SYSTEM und
  Administratoren, fremde Einträge werden entfernt und gemeldet. Scheitert ein Schritt nach dem
  Dienststopp, holt `install.ps1` die vorige Fassung samt Abhängigkeiten zurück und startet den
  Dienst wieder; Exit-Codes von venv, pip und Dienstregistrierung werden geprüft. Nur Python
  3.11–3.13; der Dienst startet auch mit Python ohne PATH-Eintrag. `-WebPort` behält die
  Einschränkungen der Firewall-Regel. Das selbstsignierte Zertifikat entsteht auch bei
  Rechnernamen über 64 Zeichen.

Es ist nichts zu tun.

## 0.2.47-beta — 2026-11-25 — Lieferkette gehärtet, Windows-Offline-Paket

**Lieferkette: Beim Kunden wird nichts Ungeprüftes geladen oder ausgeführt.**

- **Python-Installer**: feste Adresse (python.org, 3.12.10 amd64) mit fest eingetragener
  SHA256; vor dem Start Authenticode `Valid` mit Signierer „Python Software Foundation“,
  sonst Abbruch mit klarer Meldung. Bisher lief der Download ungeprüft. Nur noch x64:
  cryptography hat kein Windows-ARM64-Wheel (Windows auf ARM nutzt die x64-Emulation).
- **Python-Pakete nur mit Prüfsummen**: `app/requirements.lock` trägt zu jeder
  Anforderung die SHA-256 ihrer Wheels für win_amd64 und manylinux x86_64/aarch64,
  Python 3.11–3.13 (82 Prüfsummen für 34 Pakete, Quelle PyPI). Installiert
  wird überall mit `pip --require-hashes --only-binary :all:`: `install.ps1`, Updater
  Docker-Abbild, systemd-Einrichtung — nur geprüfte Binärpakete. Keine Quellpakete,
  keine pip-Selbstaktualisierung aus dem Netz mehr. `PyJWT[crypto]` steht mit Extra in der
  Lock-Datei (msal fordert es; im Hash-Modus sonst Abbruch). **`colorama` fehlte in der Lock-Datei**: click
  fordert es unter Windows; pip lud es bisher ungepinnt nach — jetzt 0.4.6 mit Prüfsumme (nur
  Windows).
- **ExchangeOnlineManagement** kommt nicht mehr über `Install-Module` (unpinned, samt
  NuGet-Bootstrap), sondern als festgelegtes nupkg 3.10.1 von der PowerShell Gallery:
  SHA256 fest, jede Skriptdatei mit gültiger Microsoft-Signatur, erst dann nach
  `Program Files\WindowsPowerShell\Modules`. Dieselbe Fassung wie im Docker-Abbild.

**Neu: `exo-smtp-relay-<version>-windows-offline.zip`** (Windows x64, ~91 MB): App, Python-
Installer, alle Wheels für win_amd64 (Python 3.11–3.13), ExchangeOnlineManagement-nupkg und
`inhalt.json`. Steht in `SHA256SUMS`, ist signiert wie die anderen. `install.ps1` erkennt
den Inhalt, meldet „Offline-Installation“ und installiert ohne Internet (`pip --no-index`).
Eine offline installierte Instanz lädt beim Update das Offline-Paket und installiert dessen
Wheels ohne PyPI; Lebenszeichen, Rückfall und `data\` wie gehabt. Anzeige unter
*Aktualisierung → Installationsart*. Einzige Online-Komponente bleibt Exchange Online selbst. Ein Linux-Offline-Archiv folgt später.

Es ist nichts zu tun.

## 0.2.44-beta — 2026-11-24 — Kennwortstand, service.log in UTF-8, Upgrade behält Dienst-Umgebung und Firewall

- **Windows: `install.ps1` meldete nach einem Upgrade weiter „admin / admin -
  bitte aendern“**, obwohl das Kennwort längst geändert war. Der Installer fragt
  jetzt dieselbe Regel wie die Oberfläche (`ADMIN_PASSWORD_HASH` in
  settings.json): mit eigenem Kennwort „Kennwort
  unveraendert“, sonst weiter der Hinweis. Beim Upgrade heißt es außerdem
  „Aktualisiert.“ statt „Fertig.“ und „Dienst aktualisiert (Starttyp
  unveraendert)“ statt „(Autostart)“ — ein Upgrade ändert den Starttyp nicht.
- **Windows: `data\logs\service.log` in UTF-8.** Die Datei nimmt stdout/stderr
  des Anwendungsprozesses auf; ohne Konsole schrieb Python sie in der
  ANSI-Codepage („�bersprungen“). Der Dienst-Wrapper setzt jetzt
  `PYTHONIOENCODING=utf-8` für den Kindprozess. `app.log` war schon UTF-8.
  Nebenbei schließt der Wrapper seinen Handle auf service.log nach dem Start
  des Kindes (vorher blieb je Neustart einer offen).
- **Windows: Upgrade per `install.ps1` verliert nichts mehr.** Bisher schrieb
  der Installer die Dienst-Umgebung (Registry, `Environment`) jedesmal neu:
  eigene Einträge wie `WEBUI_PASSWORD` gingen verloren, und ohne `-WebPort`
  sprang ein eigener Port auf 8443 zurück. Jetzt führt der Installer
  zusammen: gesetzt werden nur `PYTHONPATH` und `WEBUI_PORT`, alles andere
  bleibt. Ohne `-WebPort` bleibt der bisherige Port, 8443 gilt nur bei der
  Erstinstallation. Wichtig, weil bestehende Windows-Installationen ohne
  nachgeladene Wurzelzertifikate für 0.2.43+ einmal `install.ps1` ausführen müssen.
- **Windows: Upgrade öffnet die Firewall nicht mehr weiter als vorher**
  (sicherheitsrelevant). Bisher löschte `install.ps1` die Relay-Regeln und legte
  sie mit allen Profilen und ohne Quelladressen neu an; eigene Einschränkungen
  (RemoteAddress, Profile, Enabled) gingen verloren. Jetzt bleiben bestehende
  Regeln stehen, angepasst wird nur der Port. Nach einem Portwechsel per
  `-WebPort` wird die bisherige Web-Regel umgestellt, sodass genau eine
  übrig bleibt. Die Erstinstallation legt die Regeln wie bisher an.

Es ist nichts zu tun. Die UTF-8-Ausgabe greift nach einem Knopf-Update erst mit
dem nächsten Neustart des Dienstes (der laufende Wrapper bleibt bis dahin der
alte); ältere Zeilen in service.log bleiben in der alten Codierung.

## 0.2.43-beta — 2026-11-24 — Docker mit root-eigenem ./data, TLS-Vertrauen unter Windows, Zertifikat mit Rechnernamen

- **Docker: Start mit root-eigenem `./data`** (Blocker). Fehlte `./data`, legte
  Docker es als root an; das Abbild lief als `appuser` und brach mit
  `PermissionError: '/app/data/logs'` in einer Neustartschleife ab. Neu:
  `docker-entrypoint.sh` startet als root, legt `/app/data` an, setzt den
  Besitz NUR dort, wo er nicht schon `appuser` gehört, und wechselt per
  `setpriv` auf `appuser` (uid jetzt fest 1000). Der Bind-Mount `./data` bleibt
  — bestehende Installationen ändern sich nicht.
- **Windows: „Aktualisierung prüfen“ auf frischem Server** scheiterte mit
  `CERTIFICATE_VERIFY_FAILED` — Windows lädt Wurzelzertifikate erst bei Bedarf
  nach. Jetzt vertrauen alle ausgehenden Verbindungen dem Systemspeicher UND
  certifi: GitHub-API und Downloads, STARTTLS zu Exchange Online bzw. Smarthost,
  Graph und Microsoft-Anmeldung. Eine Firmen-CA aus dem Systemspeicher gilt weiter.
- **Selbstsigniertes Zertifikat passt zum Startmenü-Link:** Es trägt jetzt
  neben dem eingetragenen Hostnamen FQDN und kurzen Rechnernamen als SAN
  (vorher ohne Hostnamen nur `exo-smtp-relay.local`). Im Container bleibt es
  bei `exo-smtp-relay.local`. Bestehende Zertifikate bleiben, bis du sie unter
  *Einstellungen → TLS-Zertifikat des Listeners* neu erzeugst.

Es ist nichts zu tun. Windows: Wer den Link ohne Zertifikatswarnung will, erzeugt
das selbstsignierte Zertifikat einmal neu (*Einstellungen → TLS-Zertifikat des Listeners*).

## 0.2.42 — 2026-11-24 — Release-Schlüssel eingebaut

- **Updates per Knopf werden jetzt eingespielt:** Das Relay prüft jedes Release gegen
  zwei eingebaute öffentliche Prüfschlüssel (Haupt- und Reserveschlüssel).

Es ist nichts zu tun.

## 0.2.40 — 2026-11-24 — Aktualisierung aus fertigen Releases

- **Download:** Windows-ZIP und Linux-Archiv (beide mit `LICENSE.md` und
  `NOTICE`), dazu `SHA256SUMS` und die Ed25519-Signatur `SHA256SUMS.sig`; Abbild
  `ghcr.io/azitc-ac/exo-smtp-relay` für amd64 und arm64 mit den Tags
  `<version>` und `stable` bzw. `beta`.
- **Neue Seite Aktualisierung** mit Band auf jeder Seite, wenn eine neuere
  Fassung im Kanal vorliegt. Einstellungen `UPDATE_KANAL` (stable/beta) und
  `UPDATE_PRUEF_STUNDEN` (0/6/24/168, Vorgabe 24). Geprüft wird über die
  GitHub-Releases-API; eingespielt nur auf Knopfdruck.
- **Einspielen** je Betriebsart: Windows-Dienst über den Dienst-Wrapper,
  Linux über die neue Unit `exo-smtp-relay-update.path/.service` (root),
  beide mit zweiter Prüfung von Prüfsumme und Signatur, Austausch von `app/`
  und Begleitdateien, Neustart, Rückfall, wenn die neue Fassung nicht stabil
  hochkommt. `data/` bleibt unberührt, die venv wird nur
  bei geänderter `requirements.lock` angepasst. Docker: Anzeige von
  `docker compose pull && docker compose up -d` bzw. Hinweis auf Watchtower.
- Ohne eingebauten Prüfschlüssel (in dieser Fassung noch keiner) wird nichts
  eingespielt.
- Backups lassen `data/update/` (geladene Pakete) aus.
- systemd-Unit: Einrichtung aus dem Release-Archiv, `RELAY_BETRIEBSART=systemd`.

**Zu tun:** Windows: einmal `windows\install.ps1` aus diesem Paket ausführen
(neuer Dienst-Wrapper). Linux: `exo-smtp-relay-update.path` einrichten (Kopf
von `linux/exo-smtp-relay-update.service`). Docker: nichts.

## 0.2.39 — 2026-11-24 — Lizenz: Apache License 2.0

- Das Relay steht ab dieser Fassung unter der Apache License 2.0 und ist damit
  Open Source. Bisher galt die PolyForm Internal Use License: kostenlos, aber
  Weitergeben und der Betrieb als Dienst für Dritte waren untersagt. Beides ist
  jetzt erlaubt; Bedingungen sind Lizenztext und `NOTICE` beizulegen und
  Änderungen kenntlich zu machen. Die Lizenz enthält eine Patentlizenz und
  überträgt keine Rechte am Produktnamen.
- Frühere Fassungen bleiben unter der Lizenz, unter der sie erschienen sind.
- Container-Abbild und Windows-Installation enthalten jetzt `LICENSE.md` und
  `NOTICE` (Apache-2.0, Abschnitt 4).

Es ist nichts zu tun.

## 0.2.38 — 2026-11-24 — TLS-Zertifikat von Let's Encrypt

- **Einstellungen → TLS-Zertifikat → Let's Encrypt**, zwei Wege:
  - **HTTP-01 über certbot** mit **automatischer
    Erneuerung** im Zeitplaner (stündlich geprüft, höchstens ein Versuch je
    Tag, ab `LE_RENEW_DAYS` vor Ablauf). Ausstellen und Erneuern nutzen
    dieselben Verzeichnisse unter `data/` und dieselbe Übernahme. Port 80
    öffnet das Relay nur während des certbot-Laufs und liefert dort nur
    `/.well-known/acme-challenge/`. certbot steckt im Docker-Abbild; unter
    Linux ohne Docker `apt install certbot`; **unter Windows gibt es certbot
    nicht mehr** — dort DNS-01 oder PFX.
  - **DNS-01 von Hand** (alle Plattformen, kein offener
    Port): TXT-Record anzeigen, nach dem Setzen ausstellen. Erneuerung von
    Hand.
- Schlüssel immer **RSA 2048**:
  Altgeräte mit nur statischem RSA-Schlüsseltausch bekämen sonst keinen
  Handshake.
- Das neue Zertifikat **nutzt der Listener sofort** (0.2.37), der Rückweg zu
  Exchange ab dem nächsten Versand — ohne Neustart.
- **Connector am Zertifikat:** Ein Zertifikat von Let's Encrypt gilt als
  CA-signiert, die Sperre aus 0.2.33 greift nicht mehr. Eines aus der
  Testumgebung (Staging) wird abgelehnt.
- Eine Erneuerung überschreibt **kein später importiertes Zertifikat**
  (Abgleich mit certbots Zertifikat).
- Neues **Band auf jeder Seite**, wenn das TLS-Zertifikat binnen
  `LE_RENEW_DAYS` abläuft — die Erinnerung für DNS-01 und PFX.
- **Backup:** enthält die offene DNS-01-Bestellung, nicht certbots
  Verzeichnisse. Nach einer Wiederherstellung stellt
  der Zeitplaner bei fälligem Ablauf über HTTP-01 neu aus.
- Neue Einstellungen mit Oberflächenpunkt: `LE_DOMAIN`, `LE_EMAIL`,
  `LE_AUTO_RENEW`, `LE_RENEW_DAYS`, `ACME_HTTP_PROXY`; Zustand `LE_LAUF`.

**Zu tun:** Für HTTP-01 Port 80 aus dem Internet zum Relay freigeben
(`docker-compose.yml` bildet ihn jetzt ab). Ohne Let's Encrypt nichts.

## 0.2.37 — 2026-11-24 — Neues TLS-Zertifikat wirkt ohne Neustart

- Der SMTP-Listener baute seinen TLS-Kontext nur beim Start. Ein neues
  Zertifikat (selbstsigniert neu, PFX-Import, Wiederherstellung) bot er erst
  nach einem Neustart des Dienstes an. Jetzt prüft er vor jeder neuen
  Verbindung, ob sich Zertifikat oder Schlüssel auf der Platte geändert
  haben, und lädt sie dann neu. Passt das Paar (noch) nicht zusammen, bleibt
  das bisherige — STARTTLS fällt nie aus.
- Der Rückweg zu Exchange las das Zertifikat schon bisher bei jedem Versand.
  Nur die Weboberfläche braucht für ein neues Zertifikat weiter einen
  Neustart; die Hinweise sagen das jetzt so.

Es ist nichts zu tun.

## 0.2.36 — 2026-11-24 — Backup: Datenbanken auch bei laufendem Dienst unter Windows

- Die Wiederherstellung tauschte `relay_hosts.db` und `mail_audit.db` als
  Datei aus. Unter Windows scheitert das, solange der Dienst eine Verbindung
  offen hat (WinError 5/32); unter Linux schrieben offene
  Verbindungen in die alte Datei weiter. Jetzt ersetzt SQLite den Inhalt der
  bestehenden Datenbank (Backup-Schnittstelle), Rechte und ACL bleiben.

Es ist nichts zu tun.

## 0.2.35 — 2026-11-24 — Backup und Wiederherstellung, optional mit Passwort

- Neue Seite **Backup**: Das Archiv enthält alles für einen Umzug —
  Einstellungen samt Rechte-Stand der App, Geräteliste
  (`relay_hosts.db`), TLS-Zertifikat mit Schlüssel, Anmeldezertifikat bei
  Exchange Online (`auth.pfx`), Mail-Protokoll und den letzten Stand der
  Postfachliste. Logs und `settings.bak` bleiben draußen.
- **Mit Passwort** verschlüsselt (AES-256-GCM, Schlüssel per scrypt), Datei
  `.relaybak`. **Ohne Passwort** ein ZIP mit allen Geheimnissen im Klartext —
  die Seite warnt deutlich und fragt vor dem Herunterladen nach, das Archiv
  selbst trägt den Hinweis in `README.txt`.
- **Wiederherstellen** zeigt zuerst den Inhalt, dann wählst du aus. Jede
  Datei wird mit Rechten 600 (Verzeichnis 700) geschrieben, unter Windows
  mit der ACL von `data\`. Das TLS-Zertifikat geht an den Pfad, den das
  neue System verwendet — auch wenn er dort per `SMTP_TLS_CERT` abweicht.
  Datenbanken werden über SQLite gelesen, nicht als Datei kopiert.
- Ein Backup des Signature Gateway wird abgelehnt.
- Die Einrichtung weist in Schritt 1 auf den Umzugsweg hin.

Es ist nichts zu tun. Für einen Umzug: Backup auf dem alten Relay ziehen,
auf dem neuen Schritt 1 der Einrichtung abschließen, Backup einspielen,
Dienst neu starten. Danach gilt das Kennwort des alten Relays.

## 0.2.34 — 2026-11-24 — Betriebsbänder auf jeder Seite

- Betriebszustände stehen als Band oben auf jeder
  Seite statt nur in der Übersicht:
  - **Relay abgeschaltet** (gelb) — jede Einlieferung wird abgewiesen.
  - **Keine Postfachadressen bekannt** (rot) — jede Einlieferung bekommt 451.
  - **Zustellfehler** (rot) — Einlieferungen, die Exchange Online seit der
    letzten erfolgreichen Zustellung nicht angenommen hat (höchstens 24
    Stunden zurück). Klappt die nächste Zustellung, verschwindet das Band.
- Beide ersten Bänder erst nach abgeschlossener Einrichtung. Die Hinweise
  darauf in der Übersicht und auf der Geräteseite entfallen.
- Die Anmeldeseite zeigt keinen Betriebszustand mehr; bisher stand dort das
  Band des Lernmodus.

Es ist nichts zu tun.

## 0.2.33 — 2026-11-24 — Connector am Zertifikat nur mit CA-Zertifikat

- Mit selbstsigniertem Zertifikat und ohne öffentliche IP legt das Relay den
  Connector nicht mehr an, weder über die Einrichtung noch über die
  Einstellungen, sondern sagt, was fehlt. Bisher entstand ein Connector, der
  das Relay nicht erkennt: Microsoft verlangt dafür ein CA-signiertes Zertifikat,
  dessen Subject oder SAN eine akzeptierte Domäne enthält.

Es ist nichts zu tun. Ein bestehender Connector bleibt unverändert.

## 0.2.32 — 2026-11-24 — SMTP-Antworten nur in ASCII

- Antwortzeilen des SMTP-Listeners gehen nur
  noch in ASCII hinaus (RFC 5321). Umlaute werden umgeschrieben
  (`Absenderdomaene fuer …`), andere Zeichen durch `?` ersetzt. Bisher kamen
  die Ablehnungen des Relays („Absenderdomäne … nicht zulässig“, „Relay
  temporär nicht verfügbar“ u. a.) als UTF-8 an; manche Geräte und Outlook
  zeigen das verstümmelt an.

Es ist nichts zu tun.

## 0.2.31 — 2026-11-24 — Postfachliste: „abgelaufen“ auch kurz nach dem Systemstart

- Der Zeitstempel der Postfachliste steht für
  „abgelaufen“ jetzt auf minus unendlich statt 0. Die Zeitbasis zählt ab
  Systemstart; in der ersten Stunde nach einem Neustart galt 0 noch als
  frisch. Dann wirkte „neu abfragen“ (z. B. nach dem Ändern der
  Handeinträge) nicht, und ein von der Platte geladener Stand wurde nicht
  sofort nachgeladen.

Es ist nichts zu tun.

## 0.2.30 — 2026-11-24 — Protokollstufe wirkt sofort

- Die Protokollstufe aus Einstellungen → Betrieb
  gilt jetzt für das ganze Relay, beim Start und sofort beim Speichern.
  Bisher setzte der Start die Stufe nur aus
  der Umgebungsvariable `LOG_LEVEL`; die Einstellung erreichte nur den
  Webserver und erst nach einem Neustart.

Es ist nichts zu tun.

## 0.2.29 — 2026-11-24 — Keine Seite in einen Suchindex

- Jede Antwort der Weboberfläche trägt
  `X-Robots-Tag: noindex, nofollow`. Als Kopfzeile, nicht als
  `robots.txt`-Sperre: Eine gesperrte Adresse ruft ein Suchdienst nicht mehr
  ab und sieht das `noindex` nie.

Es ist nichts zu tun.

## 0.2.28 — 2026-11-24 — Pakete mit bekannten Lücken angehoben

- `cryptography` 50.0.0, `certifi` 2026.10.18,
  `PyJWT` 2.15.0, `urllib3` 2.8.0. Der alte Stand hatte 22 bekannte Lücken in
  diesen vier Paketen, der neue keine.

**Zu tun:** Relay aktualisieren (neue Paketstände im Container bzw. in der
Windows-Installation).

## 0.2.27 — 2026-11-24 — PowerShell-Werte nur als Literal

- Jeder Wert, der in ein PowerShell-Skript für Exchange Online
  eingesetzt wird (Relay-Name, App-ID, Organisation, Zertifikatspfad,
  Rollen- und Cmdlet-Listen), steht jetzt als Literal in
  einfachen Anführungszeichen. Bisher standen Relay-Name, App-ID,
  Organisation und Zertifikatspfad ungeschützt im Skript; ein Apostroph im Relay-Namen brach die
  Connector-Prüfung.

Es ist nichts zu tun.

## 0.2.26 — 2026-11-24 — Sitzungen enden beim Kennwortwechsel

- Jedes Sitzungsmerkmal trägt eine Kennung des
  gerade gültigen Kennworts. Ein Kennwortwechsel, auch über `WEBUI_PASSWORD`
  in der Umgebung, beendet alle älteren Sitzungen sofort. Bisher galt eine
  Sitzung ihre vollen 8 Stunden weiter. Wer das Kennwort ändert, bleibt selbst
  angemeldet (neues Merkmal mit der Antwort).

Es ist nichts zu tun. Nach dem Update muss sich jeder einmal neu anmelden, weil
ältere Merkmale noch keine Kennung tragen.

## 0.2.25 — 2026-11-24 — Mit dem Auslieferungs-Kennwort nur Kennwort ändern

- Wer mit dem Auslieferungs-Kennwort (`admin`,
  auch `changeme` oder leer) angemeldet ist, erreicht nur noch die
  Einrichtung (Schritt 1) und das Ändern des Kennworts. Andere Seiten leiten
  dorthin, API-Aufrufe bekommen 403. Bisher wies nur das Kopfbanner darauf
  hin, gesperrt war nichts. Das gilt für Sitzung und HTTP-Basic gleichermassen
  und auch für den Rückruf der Microsoft-Anmeldung.
- Ein eigenes Kennwort über `WEBUI_PASSWORD` in der Umgebung zählt jetzt als
  geändert; das Banner „Vorgabepasswort aktiv“ erscheint dann nicht mehr.

**Zu tun:** Läuft ein Relay noch mit `admin`, nach dem Update einmal das
Kennwort in der Einrichtung (Schritt 1) setzen.

## 0.2.24 — 2026-11-24 — Ziel nach der Anmeldung geprüft

- Das Ziel nach der Anmeldung (`next`) wird an
  EINER Stelle geprüft. Erlaubt sind nur Pfade
  auf diesem Server; `//fremd.example`, `/\fremd.example`, `javascript:` und
  Steuerzeichen führen auf die Startseite. Bisher setzte die Anmeldeseite das
  Ziel ungeprüft aus der Adresszeile in `location.href`, und eine schon
  angemeldete Sitzung wurde ungeprüft weitergeleitet.

Es ist nichts zu tun.

## 0.2.23 — 2026-11-21 — Lange Hinweise behalten den Schalter „mehr“

- Ein langer Hinweis, dessen
  Text erst nach dem Seitenaufbau gesetzt wird, bekommt bei Überlauf jetzt
  seinen Schalter „mehr“, statt ohne ihn gekürzt zu werden.

Es ist nichts zu tun.

## 0.2.20 — 2026-11-16 — Neu angelegte Datenverzeichnisse mit Rechten 700

- Verzeichnisse, die beim Anlegen einer geschützten Datei mit entstehen,
  bekommen jetzt 700 statt der Systemvorgabe; schon vorhandene bleiben
  unverändert.

Es ist nichts zu tun.

## 0.2.19 — 2026-11-11 — Abgebrochenes TLS: genauer Grund im Protokoll

- Bricht ein
  TLS-Aufbau an einem Zertifikat ab, nennt die Protokollzeile jetzt die
  Prüfmeldung, etwa „unable to get local issuer certificate“ (Wurzel
  unbekannt) oder „unsuitable certificate purpose“ (falscher
  Verwendungszweck). Bisher stand dort nur „SSLCertVerificationError“.

Es ist nichts zu tun.

## 0.2.13 — 2026-10-21 — Online-Punkt in der Kopfleiste eingefärbt

- Der Online-Punkt in der Kopfleiste zeigt seinen Zustand jetzt farbig an.

Es ist nichts zu tun.

## 0.2.11 — 2026-10-21 — Anmeldefenster öffnet sich zuverlässig

- **Die Microsoft-Anmeldung in der Einrichtung konnte blockiert werden.** Das
  Fenster ging erst auf, nachdem das Relay die Anmeldeadresse geliefert hatte.
  Zu diesem Zeitpunkt gilt der Klick für den Browser nicht mehr als Klick des
  Nutzers, und der Browser blockierte das Fenster je nach Einstellung ohne
  Hinweis. Jetzt öffnet es sich im Klick selbst und kommt nach vorn. Blockiert
  der Browser es trotzdem, steht das in der Meldung.

Es ist nichts zu tun.

## 0.2.10 — 2026-10-13 — Dashboard und Geräteseite: nichts mehr abgeschnitten

- **Gerätetabellen liefen rechts über.** Die Tabellen auf Dashboard und
  Geräteseite brauchen 820–1150px, die Seite war auf 960px begrenzt. Die letzte
  Spalte („Extern erlaubt“ bzw. die Namensfelder) stand deshalb abgeschnitten im
  waagerechten Rollbereich, unabhängig von der Fenstergrösse. Beide Seiten
  dürfen jetzt ab 1100px Fensterbreite bis 1600px breit werden.
  Darunter bleibt der Rollbereich.
- **Kachel „davon mit TLS“ brach um.** Der Wert „25 (78 %)“ stand in der grossen
  Kennzahlschrift und brach in einer Sechstel-Kachel dreizeilig um. Der Anteil
  steht jetzt in der Beschriftung („davon mit TLS (78 %)“), die Kennzahl allein
  darüber.

Es ist nichts zu tun.

## 0.2.9 — 2026-10-11 — Alte Geräte bekommen wirklich TLS 1.0/1.1 und statisches RSA

- **STARTTLS scheiterte bei Altgeräten am Handshake.** Der Listener setzte nur
  die Mindestversion auf TLS 1.0. Unter OpenSSL 3 genügt das nicht: Die
  Sicherheitsstufe 2 der Vorgabe verbietet TLS 1.0/1.1 samt deren
  SHA-1-Signaturen, und mit Pythons Cipherliste blieb unter OpenSSL 3.5 — so im
  ausgelieferten Abbild — keine Suite mit statischem RSA-Schlüsseltausch übrig.
  Im Abbild (Python 3.11.15, OpenSSL 3.5.6) bekam ein Client mit nur
  `TLS_RSA_WITH_AES_128_CBC_SHA256` (typisch für ältere HP-Multifunktionsgeräte)
  keinen gemeinsamen Cipher, TLS 1.0 und 1.1 wurden als Protokoll
  abgelehnt. Unter OpenSSL 3.0 ging die RSA-Suite, TLS 1.0/1.1 nicht. Ein Gerät,
  das STARTTLS versucht, weicht danach in der Regel nicht selbst auf Klartext aus
  — es konnte schlicht nicht einliefern.
- **Jetzt:** Die Geräteseite nutzt OpenSSLs `DEFAULT`-Liste auf Stufe 0. Damit
  gehen TLS 1.0, 1.1 und die statischen RSA-Suites wieder. Die Reihenfolge
  bestimmt der Server: Ein moderner Client bekommt weiterhin TLS 1.3, ein Client
  mit TLS 1.2 eine ECDHE-Suite mit AES-GCM; die alten Suites greifen nur, wenn
  das Gerät nichts anderes kann. Unverschlüsselte, anonyme, RC4- und DES-Suites
  sind nicht enthalten.
- Nur die **Geräteseite** ist gelockert. Der Weg zu Exchange und die
  Weboberfläche bleiben bei den strengen Vorgaben.
- Statisches RSA setzt ein RSA-Zertifikat voraus. Das selbstsignierte Zertifikat
  des Relays ist eines; mit einem importierten EC-Zertifikat stehen nur die
  ECDHE-Suites zur Verfügung.

**Zu tun:** Aktualisiere, wenn Geräte mit TLS 1.0/1.1 oder nur statischem RSA
einliefern sollen. Sonst ändert sich nichts.

## 0.2.8 — 2026-10-07 — App nur noch mit Leserechten, Schlüssel erneuert sich selbst

- **Exchange-Administrator nur noch für den Connector.** Bisher behielt die App
  des Relays die Entra-Rolle *Exchange-Administrator* dauerhaft — wer die
  `auth.pfx` kopierte, konnte sich damit von überall als Exchange-Administrator
  anmelden. Jetzt stuft der Assistent sie nach dem Anlegen des Connectors herab:
  Sie kommt in eine Exchange-Rollengruppe *„<Name> - nur lesen“* (*View-Only
  Recipients* + *View-Only Configuration*), danach wird die Entra-Rolle entfernt
  — in dieser Reihenfolge, damit die App nie ganz ohne Recht dasteht. Für spätere
  Änderungen am Connector holst du das Admin-Recht unter *Einrichtung → Rechte der
  App* kurz zurück.
- **Exchange übernimmt das Herabstufen verzögert.** Die Entra-Rolle ist sofort
  weg, Exchange liess die App aber noch über drei Stunden schreiben; eine
  Frist nennt Microsoft nicht. Der Dienst misst deshalb nach dem Herabstufen stündlich
  nach und zeigt unter *Rechte der App*, ob Exchange es übernommen hat und nach
  wie vielen Minuten. *Rechte jetzt messen* prüft den Stand sofort.
- **Schlüssel der App: ein Jahr statt zehn, Erneuerung von selbst.** 30 Tage vor
  Ablauf trägt der Dienst ein neues Schlüsselpaar in Entra ein (Graph `addKey`),
  stellt erst danach lokal um und trägt den alten Schlüssel im nächsten
  stündlichen Lauf aus (`removeKey`; Entra kennt den neuen Schlüssel in den ersten
  Minuten noch nicht überall). Dafür braucht die App kein zusätzliches Recht.
  Scheitert das Eintragen, bleibt der alte Schlüssel in Gebrauch; gelingt das
  Austragen einen Tag lang nicht, steht es unter *Schlüssel der App*.
- Beides gilt nur für eine App, die der Assistent selbst angelegt hat. Nutzt das
  Relay über ein importiertes Zertifikat die App des Signatur-Gateways mit, fasst
  es deren Rechte und Schlüssel nicht an — das Gateway braucht Schreibrechte.
- **Betrieb ganz ohne App-Registrierung** ist im README beschrieben: Postfach-
  adressen bzw. `@domäne`-Einträge von Hand, Connector per PowerShell.

**Zu tun:** Bei einer bestehenden Installation meldest du dich unter *Einrichtung*
in Schritt 3 einmal neu an. Das ersetzt den Zehn-Jahres-Schlüssel durch einen
mit einem Jahr Laufzeit und kennzeichnet die App als eigene. Danach unter
*Rechte der App* auf *Jetzt auf Lesen herabstufen*. Ohne diese Schritte bleibt
alles wie bisher.

## 0.2.7 — 2026-10-07 — Domäneneinträge in der Handliste

- Unter *Adressen von Hand* gilt ein Eintrag wie `@example.com` jetzt als ganze
  Domäne: Jede Adresse dieser Domäne zählt als internes Ziel. Wer das Relay ohne
  App-Registrierung betreibt, braucht damit eine Zeile je Domäne statt jeder
  einzelnen Adresse samt Aliasen. Die Grenze ist etwas gröber — auch Adressen, die
  es nicht gibt, gelten dann als intern; Exchange weist sie selbst ab. Sie gilt
  nur, wo sie ausdrücklich eingetragen ist; die abgefragte Postfachliste bleibt
  adressgenau.

Es ist nichts zu tun.

## 0.2.6 — 2026-10-06 — Scanner-Abbrüche wirklich leiser

- Abgebrochene TLS-Handshakes fremder Rechner (meist Port-Scanner) erscheinen jetzt
  wie vorgesehen als einzeilige INFO-Meldung statt als ERROR mit Traceback.
  Echte Fehler bleiben ERROR.

Es ist nichts zu tun.

## 0.2.5 — 2026-10-05 — Verwaltung auf eigener Seite „SMTP-Relay", Dashboard zeigt die Auswertung

- **Neue Seite SMTP-Relay** (`/relay`, Menüpunkt *Relay*): Lernmodus, Geräteliste
  (Kommentar, *Extern erlaubt*, Sperren, Löschen, von Hand hinzufügen, Namen
  auflösen) und *Abgewiesen* (Übernehmen, Liste leeren) stehen jetzt dort.
- **Dashboard**: Kennzahlen, das Aufkommen je Gerät (TLS/Klartext, intern/extern,
  30/90/180/360 Tage) und die letzten Einlieferungen — nur zur Ansicht. Läuft der
  Lernmodus oder wurden unbekannte Absender abgewiesen, weist ein Hinweis auf die
  neue Seite.
- Die Geräteliste lädt sich regelmässig neu, aber nicht, solange ein Kommentar
  ungespeichert ist oder gerade getippt wird.
- Für die Anmeldung per OAuth2 im submit-Modus (*SMTP.SendAsApp*) fehlte die
  Bibliothek `msal` in den Abhängigkeiten; sie ist jetzt enthalten.
- Windows-Installer: Umlaute in Meldungen ersetzt, damit Windows PowerShell 5.1 sie
  korrekt anzeigt.

Es ist nichts zu tun.

## 0.2.0 — 2026-09-05 — Einrichtungsassistent und Dashboard

- **Einrichtung** in sechs Schritten: Passwort, Hostname
  (TLS-Zertifikat wird darauf ausgestellt), Entra-Login, Connector, Geräte,
  Abschluss. Der Entra-Login legt im Hintergrund die App-Registrierung an
  (nur `Exchange.ManageAsApp`, kein Geheimnis), erteilt die Zustimmung, weist
  die Rolle Exchange-Administrator zu, erzeugt das Auth-Zertifikat, lädt es
  hoch, erkennt Tenant und Smarthost und trägt die Rückadresse an der
  Login-App nach. Die Startseite führt dorthin, bis der Abschluss geklickt ist.
- **Dashboard** statt Übersicht und Geräteseite: je Gerät die Einlieferungen im
  gewählten Zeitraum (heute / 7 / 30 / 90 Tage) mit TLS, Klartext, intern,
  extern, abgelehnt — dazu Geräteverwaltung, Abweisungen und Lernmodus.
  Das Mail-Protokoll hält dafür je Einlieferung fest, ob sie verschlüsselt kam
  und ob ein Ziel ausserhalb lag.
- Vier Seiten: Dashboard, Einrichtung, Einstellungen, Protokolle.

Es ist nichts zu tun.

## 0.1.0 — 2026-09-04

Erste Fassung: das SMTP-Relay für Geräte als eigenständiger, schlanker Dienst.

- **Mailpfad**: Geräteliste, Lernmodus, Absender- und Zielgrenze. Der Rückweg geht über den Smarthost auf Port 25 oder
  wahlweise über Port 587 mit Dienstkonto. Gezählt wird zugestellte Post;
  scheitert der Smarthost, antwortet der Dienst mit 451.
- **Adressquelle**: Postfachliste per ExchangeOnlineManagement-Modul, mit
  Plattencache über Neustarts hinweg, ergänzt um Adressen von Hand.
- **Weboberfläche**: Übersicht, Geräte, Einstellungen, Protokolle. Nur örtliche
  Anmeldung, gedrosselt; Herkunftsprüfung und Sicherheits-Header.
- **Zertifikate**: TLS-Zertifikat selbstsigniert oder aus PFX; Auth-Zertifikat
  für die App-Registrierung ohne `openssl`-Binary.
- **Exchange Online**: Anmeldetest und Inbound-Connector (Zertifikat- oder
  Adressvariante) über `scripts/setup_relay_connector.ps1`, PowerShell 5.1 und 7.
- **Verpackung**: Docker (amd64/arm64), systemd-Unit, Windows-Dienst mit
  `windows/install.ps1`.

Es ist nichts zu tun.
