# Hintergründe zur Oberfläche

Die Hinweise in der Oberfläche sind kurz gehalten. Hier steht die Langfassung. Jede Überschrift
gehört zu einem „Mehr dazu“-Link in der Oberfläche (geprüft in `tests/test_hinweise_kurz.py`).

## Testmail: was geprüft wird

Die Testmail nimmt denselben Weg wie ein Gerät: Annahme, Prüfung mit den Regeln des gewählten Geräts,
dann Zustellung. Empfänger deines Tenants erreicht sie über Exchange Online, externe Empfänger über den
Direktversand, sobald er läuft (Einstellungen → Erweitert → Direktversand). Kommt sie an, funktioniert der ganze Weg.

Beim Direktversand steht nach dem Senden dort nur, dass der eigene Postfix die Mail übernommen hat. Das ist noch nicht die
Zustellung. Die Zustellung steht darunter und in der Liste „Letzte Zustellungen“ (Einstellungen →
Direktversand). Den Mailkopf der angekommenen Mail prüfst du selbst.

## Testmail ohne Gerät

Die Testmail wird mit den Regeln eines freigegebenen Geräts geprüft. Gibt es noch kein echtes Gerät,
trägst du in Schritt 5 der Einrichtung (oder unter Geräte) von Hand eine Beispieladresse ein, etwa
`192.0.2.10`. Dieser Bereich ist für Beispiele reserviert, kein Gerät sendet von dort. Die Testmail
schickt das Relay selbst; der Eintrag liefert nur die Regeln. Nach dem Test kannst du ihn löschen.

## Rücknahme nachholen

Bei einer Aktualisierung wird die vorige Fassung gesichert. Lässt sie sich nach einem Fehlschlag nicht
vollständig zurückspielen (etwa weil ein Virenscanner Dateien sperrt), merkt sich das Relay das. Es holt
die Rücknahme beim nächsten Dienststart nach, auch wenn die neue Fassung gerade läuft. Sofort geht es mit
dem Knopf „Rücknahme nachholen“.

## Backup: Geheimnisse im Archiv

Das Archiv enthält alle Geheimnisse des Relays: den privaten Schlüssel des TLS-Zertifikats, den
privaten Schlüssel des Auth-Zertifikats für Exchange Online, die Zugangsdaten des DNS-Providers sowie den Hash des
Anmeldepassworts. Nicht dabei sind Zertifikat und Secret der OAuth-App für Port 587: Trag sie nach dem Wiederherstellen neu ein. Ohne Passwort liegen sie im Klartext im ZIP. Ein
unverschlüsseltes Archiv bewahrst du so sicher auf wie die Schlüssel selbst, also nicht in einem
geteilten Ordner oder Postfach.

## Wiederherstellen und Neustart

Ausgewählte Elemente überschreiben die vorhandenen. Mit den Einstellungen gilt auch das Anmeldepasswort
des gesicherten Relays, du wirst abgemeldet. Danach klickst du auf „Jetzt neu starten“, damit Listener und
Zertifikat den neuen Stand nutzen, und meldest dich mit diesem Passwort an. Hast du das Relay von Hand gestartet, beendest
und startest du den Prozess selbst.

## Fehlerseite bei der Anmeldung

Microsoft leitet nach der Anmeldung an `localhost` zurück. Dort antwortet nichts, deshalb erscheint „Die
Website ist nicht erreichbar“. Das ist normal. Die Adresse in der Adressleiste enthält einen
einmaligen Anmeldecode. Er gilt nur wenige Minuten und lässt sich nur von diesem Relay einlösen, denn es hält den
passenden Prüfschlüssel (PKCE). Das Kopieren der Adresse ist deshalb sicher.

## Zustimmung im Namen der Organisation

Fragt Microsoft nach einer Zustimmung („Angeforderte Berechtigungen“ / „Permissions requested“), klickst
du „Akzeptieren“ (Accept). Den Haken „Zustimmung im Namen Ihrer Organisation“ („Consent on behalf of your
organization“) setzt du nicht: Deine eigene Zustimmung reicht, mit dem Haken erteilst du sie für alle
Benutzer des Tenants. Hast du schon einmal zugestimmt, fragt Microsoft nicht noch einmal.

## Name des Relays und DNS

Unter dem Namen erreichen Geräte und dein Browser das Relay. Er steht im TLS-Zertifikat und, wenn
Exchange das Relay am Zertifikat erkennt, auch im Inbound-Connector. Lege vorher im internen DNS einen
Eintrag auf die Adresse dieses Servers an, der Name wird beim Speichern geprüft. Von außen wird das
Relay nur bei Let's Encrypt über HTTP-01 angesprochen, alle anderen Verbindungen baut es selbst nach
außen auf.

Der Name muss in deiner öffentlichen Domäne liegen. Über DNS-01 genügt die öffentliche DNS-Zone für den
TXT-Record, ein öffentlicher A-Record ist nicht nötig. Nur HTTP-01 braucht einen öffentlichen A-Record
und Port 80 von außen.

## Zertifikat: Methode wählen

Mit einem Zertifikat auf den Namen erkennt Exchange Online das Relay ohne feste öffentliche IP, und
Clients sehen keine Zertifikatswarnung. Die Methode ist HTTP-01 (Port 80) oder DNS-01 über deinen
DNS-Provider. Bei DNS-01 erst „DNS-Provider testen“, dann ausstellen. Gespeichert wird beim Ausstellen
von selbst.

## Port 80 und Lets Encrypt HTTP-01

Let's Encrypt ruft `http://<Name>/.well-known/acme-challenge/…` auf. Das Relay öffnet Port 80 nur
während der Ausstellung bzw. Erneuerung. Der Port muss aus dem Internet erreichbar sein, unter Docker
mit `80:80`.

DNS-01 wird empfohlen, weil es keinen offenen Port 80 braucht. HTTP-01 wird nicht weiterentwickelt; es läuft unverändert weiter, Fehler werden weiterhin behoben.

## Zertifikat ohne öffentlichen DNS-Namen

Geht kein öffentlicher DNS-Name, erkennt Exchange Online das Relay nicht am Zertifikat, sondern an einer
festen öffentlichen IP (Schritt 4). Welche öffentliche IP der Server hat, zeigt etwa `https://ifconfig.me`,
auf dem Server geöffnet; sie muss fest sein. Browser und prüfende Geräte brauchen außerdem die CA. Ein
gekauftes Zertifikat einer öffentlichen CA lädst du ebenfalls hoch, dann erkennt Exchange das Relay am
Namen wie bei Let's Encrypt. Das Zertifikat muss den Namen des Relays enthalten.

## Rechte bei der Anmeldung

Microsoft fragt für dich als Administrator nach diesen Rechten, beim ersten Mal und danach nur, wenn sich
die Rechte ändern. Das Relay nutzt sie nur für die Einrichtung. Das Token hält es befristet im
Arbeitsspeicher, nie auf der Platte. Dazu zeigt Microsoft bei jeder Anmeldung drei Standardeinträge. Sie
gehören zur Anmeldung selbst, das Relay nutzt sie nicht.

## Inbound-Connector

Exchange Online nimmt Post vom Relay nur über einen Inbound-Connector an. Er erkennt den Dienst am
TLS-Zertifikat (empfohlen; braucht ein Zertifikat einer öffentlichen CA, zum Beispiel von Let's Encrypt)
oder als Alternative an der öffentlichen IP (feste Adresse nötig; ohne Zertifikat einer CA der einzige
Weg). Den Connector legt das Relay selbst an, per Klick. Intern nutzt es dafür PowerShell mit dem Modul
ExchangeOnlineManagement; du tippst nichts.

Gibt es noch kein Zertifikat einer öffentlichen CA (ein PFX einer öffentlichen CA geht auch), erkennt
Exchange das Relay nur an seiner öffentlichen IP. Empfohlen ist, erst das Zertifikat auszustellen und den
Connector danach ohne IP anzulegen.

## Rechte herabstufen

Die Rolle Exchange-Administrator braucht die App nur zum Anlegen des Connectors. Danach liest sie nur
noch die Postfachliste, über eine eigene Rollengruppe mit „View-Only Recipients“ und „View-Only
Configuration“. Sie meldet sich mit dem Auth-Zertifikat dieses Servers an; dessen privater Schlüssel
liegt geschützt auf diesem Server (lesbar nur für den Dienst und lokale Administratoren). Das
Zurücksetzen auf Leserechte (Herabstufen) sichert zusätzlich ab. Exchange übernimmt es erst nach einiger Zeit, bis zu einigen Stunden.
Das Relay misst stündlich und zeigt, ab wann es wirkt.

Für Änderungen am Connector, die Admin-Rechte brauchen, holst du das Recht unter Einrichtung, Schritt 4
mit „Admin-Recht für Änderungen holen“ zurück und setzt die App danach dort wieder auf Leserechte zurück.

## Lernmodus

Nur eingetragene Geräte dürfen einliefern. Kennst du nicht alle, startest du den Lernmodus: Du gibst
einen Bereich für höchstens zwei Stunden frei, und jedes Gerät, das darin gültig einliefert, wird
eingetragen. Löse dann an jedem Gerät eine Test-E-Mail oder einen Scan an eine Mailadresse aus. Die
Geräte stellst du ein auf den Namen des Relays, den SMTP-Port, keine Anmeldung und STARTTLS wenn möglich.
Gelernte Geräte dürfen nur an interne Empfänger senden. „Darf extern senden“ setzt du je Gerät unter Geräte,
beim Lernmodus auch gleich für alle neuen Geräte.

## Erlaubte Netze

Nur aus diesen Netzen darf überhaupt jemand an Port 25 einliefern, zusätzlich muss das Gerät in der
Geräteliste stehen. Leer heißt: niemand. Üblich ist das eigene LAN, etwa `192.0.2.0/24`. Mehrere Netze
trennst du mit Komma oder Leerzeichen (kein Semikolon), eine einzelne Adresse gilt als ein Gerät. Andere
Adressen werden mit 554 abgewiesen. In der Liste der abgewiesenen Geräte erscheinen davon nur solche aus privaten Netzen, nicht Zugriffe aus dem Internet.

## PROXY-Protokoll

Läuft das Relay hinter einer Firewall oder einem Load Balancer, die bei Port 25 die Absenderadresse auf
ihre eigene umschreibt, sieht die Geräteliste nur diese Adresse. Unterstützt sie das PROXY-Protokoll
(Version 1 oder 2), trägst du hier ihre Adresse ein und schaltest es dort ein. Das Relay prüft dann die
mitgelieferte Ursprungsadresse. Von hier eingetragenen Adressen muss der Vorspann kommen, sonst wird die
Verbindung geschlossen. Geräte, die direkt einliefern, sind nicht betroffen. Leer heißt: aus.

Läuft die Weiche als Container auf demselben Rechner wie das Relay, ist die Adresse, die das Relay sieht, der
Gateway des Docker-Netzes (z. B. `192.0.2.1`), nicht die des Rechners. Diese Adresse ist
einzutragen. Sie ändert sich, wenn das Docker-Netz neu angelegt wird; empfohlen ist deshalb ein festes Subnetz
in der Override-Datei von Docker Compose. Kommt ein PROXY-Vorspann von einer Adresse, die nicht eingetragen
ist, wird er nicht beachtet. Die Übersicht zeigt dann einen Hinweis mit der Zahl der letzten 30 Tage und der
zuletzt gemeldeten Adresse, im Protokoll steht eine Zeile mit der Abhilfe (je Adresse höchstens alle fünf
Minuten).

## Smarthost-Adresse

Die Einrichtung trägt in Schritt 3 die Adresse deiner Erstdomäne ein: aus `contoso.onmicrosoft.com` wird
`contoso.mail.protection.outlook.com`. Ebenso lautet der MX-Eintrag einer eigenen Domäne bei Exchange
Online, für `contoso.com` also `contoso-com.mail.protection.outlook.com` (Punkte der Domäne werden zu
Bindestrichen).

## Port 587 mit Basic Authentication entfällt

Microsoft schaltet SMTP AUTH mit Basic Authentication ab Ende Dezember 2026 in bestehenden Tenants standardmäßig
ab. Das Relay bietet „Port 587 mit Basic Authentication“ deshalb nicht mehr an. Die Alternative auf Port 587 ist
„Port 587 mit OAuth“ (Leitfaden `docs/leitfaeden/rueckweg-587-oauth.md`); der Regelfall bleibt der Smarthost auf
Port 25, der kein SMTP AUTH braucht.

Stand die Zustellung an Exchange auf Basic Authentication, passiert beim ersten Start der neuen Version Folgendes: Konto, Passwort
und frühere Client-Werte kommen verschlüsselt in die Geheimablage und werden zurückgelesen. Erst dann werden sie aus
den Einstellungen geleert; gelingt das Sichern nicht, bleibt alles unverändert. Die Zustellung steht danach auf
„umstellung“: Das Relay nimmt keine Post an, die Geräte bekommen 451 und wiederholen, bis unter Einstellungen →
EXO-Anbindung → Zustellung an Exchange „Smarthost, Port 25“ oder „Port 587 mit OAuth“ gewählt ist. Übersicht und Karte
sagen das. Die Zustellung läuft nicht still weiter und nicht still ins Leere.

Die gesicherten Werte kommen nicht in ein Backup. Wer sie braucht, liest sie mit dem Schlüssel aus `./schluessel`
und `./data/geheim`; eine Oberfläche dafür gibt es nicht.

## Reiter Erweitert

Selten gebrauchte Funktionen liegen im Reiter Erweitert der Einstellungen. Ab Werk sind sie aus; wer sie schon
eingeschaltet hat, behält sie und ihre Einstellungen unverändert. Der Reiter enthält die Lastgrenzen, den
Direktversand mit Zustellprotokoll, Mail-Routing und DKIM (beide erscheinen, sobald der Direktversand eingeschaltet ist),
Exchange Online als Absender und die vorgeschaltete Firewall mit PROXY-Protokoll. Das Postfix-Protokoll mit Suche steht
unter Protokolle. Verweise auf frühere
Einstellungsanker wie `#direkt`, `#dkim` oder `#exo-annahme` und der frühere Reitername `#reiter-routing`
öffnen weiter den richtigen Bereich.

## DKIM-Schlüsselwechsel

„Neu erzeugen“ wechselt den Schlüssel ohne Lücke. Der neue liegt zunächst nur bereit, signiert wird
weiter mit dem bisherigen. Sobald sein Eintrag im DNS steht, stellt das Relay um, stündlich von selbst
oder sofort mit „Jetzt umstellen“. Den bisherigen Eintrag löschst du erst einige Tage nach dem
Umstellen; das Datum steht dann bei der Domäne. Post, die vorher signiert wurde, kann verzögert
ankommen und wird dann noch gegen den alten Eintrag geprüft.

## Adressen zusätzlich

Die Adressen stehen durch Komma oder Zeile getrennt. Sie sind für Verteiler und Kontakte gedacht oder
als einzige Quelle, wenn du keine App-Registrierung willst. Ihre Domänen gelten als deine eigenen. Ein
Eintrag `@example.com` lässt die ganze Domäne als internes Ziel gelten. Das ist eine Zeile statt jeder
einzelnen Adresse, dafür etwas gröber: Auch Adressen, die es nicht gibt, gelten dann als intern
(Exchange weist sie selbst ab).

## Zertifikat von einer nicht öffentlichen CA

Browser und prüfende Geräte vertrauen dem Zertifikat nur, wenn die ausstellende CA bei ihnen verteilt ist,
zum Beispiel per Gruppenrichtlinie. Bis dahin warnt der Browser. Vergleiche im Zertifikat den
SHA-256-Fingerabdruck. Für den Connector ohne IP braucht Exchange ein Zertifikat einer öffentlichen CA.

## Lets Encrypt: Voraussetzungen

Let's Encrypt stellt kostenlose Zertifikate einer öffentlichen CA aus. Sie sind nötig, wenn Exchange
Online das Relay am Zertifikat erkennen soll (Connector ohne feste IP). Über HTTP-01 muss der Name von
außen erreichbar sein, über DNS-01 nicht. Microsoft verlangt für das Weiterleiten ins Internet, dass der
Zertifikatsname zu einer akzeptierten Domäne passt oder alle Absenderdomänen akzeptierte Domänen sind.

## Zertifikatswechsel und Neustart

Ein neues Zertifikat nutzt der SMTP-Listener ab der nächsten Verbindung, ebenso die Zustellung an Exchange
(dort dient es als Client-Zertifikat). Die Weboberfläche wechselt beim ersten Zertifikat von selbst auf
HTTPS, das Relay startet dazu neu. Ein erneuertes Zertifikat mit denselben Namen übernimmt sie ohne
Neustart, eines mit anderen Namen nach einem Neustart. Ein Banner oben auf der Seite weist darauf hin.

## Postfix-Protokoll: Suche unvollständig

Die Suche liest das Postfix-Protokoll von hinten, Datei für Datei, und hört auf, sobald genug Treffer da sind.
Bei sehr großen Protokollen (viele hundert Megabyte) ist sie begrenzt: höchstens 512 MB gelesen und höchstens
8 Sekunden. Greift eine Grenze, bevor alle Dateien durchsucht sind, steht „Suche unvollständig“ unter der
Trefferzeile — ältere Einträge können dann fehlen. Abhilfe: einen genaueren Suchbegriff wählen (die Suche
endet dann früher, weil weniger gelesen werden muss, wenn die Treffer neu sind) oder die Aufbewahrung
(Einstellungen → Allgemein → Betrieb) verkürzen.

## Speicherplatz

Das Relay schreibt Protokolle und Sicherungen in den Ordner `data/`. Einstellungen → Allgemein → Betrieb zeigt, wie viel Platz auf dem
Laufwerk dieses Ordners frei ist, und die Größe des Postfix-Protokolls. Unter 15 % oder unter 2 GB frei steht
„Speicher wird knapp“, unter 5 % oder unter 512 MB „Speicher fast voll“ — dann als Band auf jeder Seite.
Abhilfe: „Aufbewahrung (Tage)“ in den Einstellungen verkürzen, alte Sicherungen löschen oder die Platte
vergrößern. Das Postfix-Protokoll wächst mit der Zahl der Zustellungen (rund 540 Byte je Mail).

## Störungen per Mail melden

Einstellungen → Allgemein → „Störungen per Mail melden“. Das Relay sieht alle fünf Minuten nach und schreibt dir bei:

| Störung | Mail nach |
|---|---|
| Zustellung an Exchange gestört | 5 Minuten |
| Keine Postfachadressen bekannt | 15 Minuten |
| Relay abgeschaltet | 1 Stunde |
| TLS-Zertifikat läuft ab oder ist abgelaufen | sofort, sobald die Frist zur Erneuerung läuft; bei automatischer Erneuerung 7 Tage vor dem Ablauf |
| Speicher knapp oder fast voll | sofort |

Solange eine Störung besteht, erinnert dich das Relay einmal am Tag. Ist sie behoben, bekommst du eine Mail „Behoben“. Bei der Zustellung
kommt sie erst, wenn wieder eine Mail durchging.

**Zweiter Weg:** Das Relay versucht zuerst den Mailserver, den du dort einträgst, dann die normale Zustellung über Exchange. Ohne eigenen
Mailserver kommt die Meldung „Zustellung an Exchange gestört“ erst an, wenn die Störung vorbei ist. Mit Login sendet das Relay nur
verschlüsselt (Port 587 mit STARTTLS oder Port 465).

**Was das Relay nicht melden kann:** Steht der Rechner oder der Dienst still, sendet niemand. Hast du eine Überwachung, lass sie
`http://<Relay>:<Port>/health` abrufen, mit Zertifikat `https://<Hostname>:<Port>/health`. Kommt keine Antwort, läuft das Relay nicht.

## Empfänger-Bilanz

Jeder Empfänger einer eingelieferten Mail bekommt genau ein Ergebnis: zugestellt, endgültig abgelehnt (5xx)
oder vorläufig zurückgehalten (4xx). Lehnt Exchange Online oder der eigene Postfix nur einzelne Empfänger
ab, gehen die übrigen weiter, und das Relay verfährt so: Ein 5xx-Empfänger erhält höchstens einen
Unzustellbarkeitsbericht an den Absender (nie bei leerem Absender, nie auf automatische Post, nur an die
eigene Absenderdomäne); ist niemand zugestellt worden, antwortet das Relay dem Gerät sofort mit 550. Ein
4xx-Empfänger löst „451“ aus, das Gerät wiederholt, und die Wiederholung geht nur noch an die Übrigen.
Das Relay rechnet am Ende jeder Verarbeitung nach. Stimmt die Bilanz nicht, steht „EMPFÄNGER-BILANZ“
im Protokoll, die Übersicht zeigt einen Hinweis, und die Mail wird mit 451 zurückgewiesen statt
bestätigt. Treffer in den letzten 30 Tagen zählt die Übersicht; ein Hinweis erscheint nur, wenn es
welche gab. Mit „Gesehen“ am Hinweis nimmst du ihn weg, ohne 30 Tage zu warten: Das Relay merkt sich in
`data/bilanz_gesehen.json`, wie viele Ereignisse je Tag schon gezählt waren, und zeigt den Hinweis erst wieder,
wenn neue dazukommen (dann nur die neuen). Die Zähler selbst und die Hinweise zu Speicher, Zertifikat,
Zustellung an Exchange und „Sonderbetrieb“ bleiben davon unberührt.

Der Bericht über nicht zustellbare Post ist für Mitarbeiter verständlich gehalten: Im Betreff steht „Nicht angekommen:“ und der Betreff
der Mail, darunter je Empfänger der Grund in Worten und was zu tun ist. Fehlercode und Text des Mailservers stehen am Ende für die IT.

## Exchange Online als Absender (Smarthost-Modus)

Nur nötig, wenn Exchange Online seine ausgehende Post über dieses Relay verschicken soll; für Drucker, Scanner
und Anwendungen ist es nicht erforderlich. Der Schalter steht im Reiter Erweitert unter „Exchange Online als Absender (Smarthost-Modus)“,
ist ab Werk aus und gilt nur in der Docker-Variante mit bekannter Tenant-ID und laufendem Direktversand.
Die Betriebsart ist eingefroren: Das Relay bietet keine Karte, die den Connector in Exchange anlegt. Die Schritte mit den
PowerShell-Befehlen stehen im [Leitfaden Exchange Online als Absender](leitfaeden/exo-als-absender.md).

Das Relay nimmt dann Post aus dem eigenen Exchange-Online-Tenant an (Connector „Partner“ → dieses Relay)
und stellt sie über den Direktversand ins Internet zu. Exchange Online wird am Zertifikat der Verbindung
erkannt (`mail.protection.outlook.com`, ohne Platzhalter); ohne STARTTLS oder ohne dieses Zertifikat gilt alles
wie für jeden Fremden. Der eigene Tenant wird am Kopf `X-MS-Exchange-CrossTenant-Id` erkannt; fehlt er, ist er
leer oder weicht er ab, antwortet das Relay mit 550. Post an Empfänger des eigenen Tenants wird nicht
angenommen, und nichts geht zu Exchange Online zurück. Eingeschaltet zeigt die Übersicht einen Hinweis.

**Grenze bei Weiterleitungen:** Der Absender wird am Umschlag (MAIL FROM) geprüft, nicht am Kopf-From. Eine
Weiterleitung aus Exchange (SRS) wird angenommen; das Relay signiert sie mit der Domäne des Tenants, DMARC
beim Empfänger richtet sich aber nach dem Kopf-From des ursprünglichen Absenders.

**Signatur bei Post aus Exchange Online:** Das Relay signiert diese Post nur, wenn die Absenderdomäne im
Kopf (From) zu den Domänen des eigenen Tenants gehört. Trägt der Kopf eine andere Domäne, geht die Post
unsigniert weiter, auch wenn für diese Domäne ein DKIM-Schlüssel hinterlegt ist. Post von Geräten ist davon
nicht betroffen.

## Schutz vor Mailschleifen

Post, die das Relay Richtung Exchange Online verlässt, trägt einen Durchlauf-Stempel (`X-Relay-Durchlauf`). Kommt eine
Nachricht mit diesem Stempel wieder an, weist das Relay sie mit 554 ab (Mailschleife erkannt) und zählt sie; das
Übersicht zeigt die Zahl der letzten 30 Tage. Meist leitet eine Regel in Exchange Online Post zurück an das Relay —
diese Regel ist dann zu prüfen. Wiederholt ein Gerät dieselbe Nachricht 20-mal gegen 451, erscheint einmal ein
Hinweis; verworfen wird nichts.

## Gleichzeitige Übergaben sind begrenzt

Das Relay bearbeitet nur so viele Nachrichten gleichzeitig, wie du in den Einstellungen unter „Gleichzeitige
Übergaben“ einstellst (1 bis 256, Standard 32, wirkt nach dem Neustart). Jede bearbeitete Nachricht belegt einen Faden,
solange die Übergabe an Exchange Online oder Postfix läuft; auf die Antwort nach dem Ende der Daten wartet das Relay
bis zu 10 Minuten. Ist die Zahl erreicht, antwortet das Relay der nächsten Nachricht sofort mit „451 4.3.2“, das
Gerät wiederholt später, und die Übersicht zählt diese Fälle. Dieselbe Nachricht bearbeitet das Relay nie zweimal
gleichzeitig: Wiederholt das Gerät sie, während die erste Übergabe noch läuft, bekommt es ebenfalls „451 4.3.2“. Ist
die erste Übergabe fertig, bleibt sie noch eine Stunde als übergeben vermerkt; eine Wiederholung in dieser Zeit
bekommt 250, ohne dass die Nachricht noch einmal übergeben wird; die Übersicht nennt sie „Wiederholung derselben Mail“.
Das gilt nur für Mails mit `Message-ID` oder `Date`. Schickt ein Gerät beides nicht, stellt das Relay jede Mail zu, auch wenn sie
der vorigen gleicht. Bricht so ein Gerät eine Übergabe ab und wiederholt sie, kann die Mail doppelt ankommen.

## Postfix-Protokolle werden gepackt

Protokolle früherer Tage packt der Postfix-Container (gzip) und behält das Datum der Datei; die Aufbewahrung in Tagen
gilt unverändert. Gerechnet an einer synthetischen Probe von 10.000 Mails im Postfix-Format (gemischte Stati, zufällige
Kennungen, daher eher pessimistisch): 592 Byte je Mail roh, gepackt etwa ein Fünftel (Faktor 5,4). Echte Protokolle mit
wiederkehrenden Zielservern packen meist besser. Die Suche liest gepackte Dateien mit.

## Automatische Sicherung nach Azure

Wählst du unter *Automatische Sicherung → Wohin* „Azure Storage“, meldest du dich einmal mit einem Konto an, das in der gewählten Ressourcengruppe Rollen vergeben darf (Besitzer, oder Mitwirkender zusammen mit Administrator für Benutzerzugriff). Das Relay legt dann an:

- **Speicherkonto:** nur HTTPS, mindestens TLS 1.2, kein öffentlicher Zugriff, keine Kontoschlüssel. Angemeldet wird nur über Microsoft Entra.
- **Container „sicherungen“**, gelöschte Dateien bleiben 14 Tage wiederherstellbar.
- **Löschregel:** Azure entfernt Sicherungen nach der gewählten Zahl von Tagen (Vorgabe 90). Die Regel „30 Tage und 12 Monate“ der anderen Ziele gilt hier nicht, weil das Relay am Ziel nichts löschen darf.
- **App „<Name des Relays> - Sicherung“** mit einem Zertifikat statt eines Geheimnisses. Das Relay erneuert es 30 Tage vor Ablauf selbst.
- **Eigene Rolle** mit genau einem Recht, `Microsoft.Storage/storageAccounts/blobServices/containers/blobs/add/action`, zugewiesen nur auf den Container.

Die App kann damit neue Dateien anlegen und sonst nichts: kein Lesen, kein Überschreiben, kein Auflisten, kein Löschen. Wer den Server übernimmt, kann vorhandene Sicherungen deshalb nicht zerstören. Nach dem Anlegen probiert das Relay jede dieser Handlungen einmal aus und meldet, wenn die App mehr darf, etwa weil sie auf Ebene der Ressourcengruppe oder des Abonnements eine weitere Rolle hat. „Rechte prüfen“ wiederholt das.

Azure prüft beim Anlegen die mitgeschickte Prüfsumme und lehnt eine unterwegs veränderte Datei ab. In einem Stück nimmt Azure höchstens 5000 MB an.

Weil das Relay nichts lesen darf, gibt es für dieses Ziel keine „Rücksicherung proben“. Lade eine Sicherung im Azure-Portal herunter (Speicherkonto → Container → Datei → Herunterladen) und spiele sie unter *Backup wiederherstellen* ein.
