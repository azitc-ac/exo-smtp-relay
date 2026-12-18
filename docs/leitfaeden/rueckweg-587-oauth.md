# Leitfaden: Rückweg auf Port 587 mit OAuth einrichten und prüfen

Gilt für das **EXO SMTP Relay**. Das Relay meldet sich bei `smtp.office365.com` auf Port 587 mit OAuth an
(SASL XOAUTH2), statt Post über den Smarthost auf Port 25 zu übergeben.

## Ziel

Das Relay übergibt angenommene Post an Exchange Online über Port 587 und meldet sich dabei mit einem OAuth-Token an,
nicht mit Konto und Kennwort. Am Ende weißt du: Die Anmeldung funktioniert, jede Absenderadresse der Geräte ist
berechtigt, und du kannst alles zurücknehmen.

## Wann brauche ich das

- Dein Standort hat keinen ausgehenden Port 25, der Smarthost scheidet also aus.
- Du willst den Rückweg nicht über den Inbound-Connector auf Port 25 führen.

Nicht nötig, wenn der Smarthost auf Port 25 läuft. Das ist der Regelfall und braucht kein SMTP AUTH.

Stand der Rückweg bisher auf „Port 587 mit Basic Authentication“: Diesen Weg gibt es nicht mehr. Das Relay hat Konto und
Kennwort gesichert, stellt nichts mehr zu (die Geräte wiederholen) und zeigt in der Karte „Rückweg“, dass er umzustellen ist.
Wähle „Smarthost, Port 25“ oder „Port 587 mit OAuth“ (dieser Leitfaden).

**Stand der Prüfung:** Die Anmeldung ist bisher nur gegen Testserver geprüft, nicht gegen einen echten
Mandanten. Prüfe sie vor dem Betrieb mit „Anmeldung prüfen“ und einer Testmail.

## Voraussetzungen

| Was | Warum | Wo du es prüfst |
|---|---|---|
| Eigene App-Registrierung in Entra | Sie stellt die Token aus. Nicht die Exchange-App der Einrichtung: Der Rückweg bekommt eine eigene App mit eigenen Rechten. | Entra Admin Center → App-Registrierungen |
| Recht in der App | App-Anmeldung: Anwendungsrecht `SMTP.SendAsApp`. Browser und Gerätecode: delegiertes Recht `SMTP.Send`. Beides unter „Office 365 Exchange Online“, mit Administratorzustimmung. | Entra Admin Center → App → API-Berechtigungen |
| Nur App-Anmeldung: Zertifikat oder Secret | Nur die App-Anmeldung braucht einen Nachweis der App. Browser und Gerätecode laufen als öffentlicher Client ohne Zertifikat und ohne Secret. | Karte Rückweg, „Nachweis der App“ |
| SMTP AUTH am Postfach | Ohne die Freigabe lehnt Exchange mit 535 ab, auch bei gültigem Token. Die Freigabe wirkt nach bis zu einer Stunde. | „Anmeldung prüfen“ |
| Nur App-Anmeldung: Dienstprinzipal in Exchange Online | Exchange muss die App kennen. | „Absender prüfen“ zeigt den Befehl |
| Nur Gerätecode: „Öffentliche Clientflows zulassen“ | Ohne den Schalter lehnt Microsoft den Gerätecode ab. | Entra Admin Center → App → Authentifizierung |
| Nur Browser: Umleitungs-URI | Microsoft schickt den Administrator nach der Anmeldung dorthin zurück. | Karte Rückweg, Zeile „Rückleitungsadresse“ |

## Schritte

Alle Namen in „Anführungszeichen“ sind Beschriftungen der Oberfläche.

### 1. Weg wählen

Einstellungen → Rückweg → „Port 587 mit OAuth“. Darunter erscheint der Bereich der Anmeldung mit der Statuszeile oben.

### 2. Anmeldeart wählen

Bei „Anmeldeart“:

- **App-Anmeldung** meldet das Relay mit dem Zertifikat oder dem Secret der App an, ganz ohne Benutzer. Für unbeaufsichtigten
  Dauerbetrieb ist das der robusteste Weg. Der Absender der Nachricht muss ein Postfach sein, auf das die App Vollzugriff hat.
- **Anmeldung im Browser** nutzt einmal die Anmeldung eines Administrators; danach hält das Relay sie selbst am Leben.
  Die Nachrichten laufen im Namen dieses Benutzers, andere Absender brauchen für ihn das Recht „Senden als“.
- **Gerätecode** wie die Anmeldung im Browser, aber die Anmeldung geschieht auf einem anderen Gerät.

### 3. App eintragen

Bei „App-ID der OAuth-App“ die Anwendungs-ID der eigenen App eintragen, bei „Mandant“ die Mandanten-ID oder -Domäne (bei
Browser und Gerätecode darf der Mandant leer bleiben), dann „Speichern“.

Nur App-Anmeldung, bei „Nachweis der App“:

- „Zertifikat“: „Zertifikat erzeugen“, dann den öffentlichen Teil herunterladen und in Entra bei der App unter Zertifikate hochladen.
  Der private Teil verlässt das Relay nie.
- „Secret“: In Entra ein Clientgeheimnis erzeugen, den Wert bei „Secret“ eintragen und „Secret speichern“ wählen. Das Relay zeigt ihn nie wieder.

Dazu „Objekt-ID der Unternehmens-App“ eintragen, damit „Absender prüfen“ fertige Befehle liefert.

### 4. Anmelden

App-Anmeldung: nichts weiter. Die Statuszeile zeigt, ob App-ID, Mandant und Nachweis da sind.

Browser und Gerätecode: „Anmelden“.

- Im Browser öffnet sich ein Fenster von Microsoft. Nach der Anmeldung schließt es sich, die Statuszeile zeigt den Benutzer.
- Beim Gerätecode zeigt das Relay Adresse und Code. Gib den Code auf einem anderen Gerät ein; die Seite wartet und meldet das Ergebnis.

### 5. Anmeldung prüfen

„Anmeldung prüfen“ führt die Anmeldung bei Exchange Online wirklich durch (ohne Nachricht). Bei der App-Anmeldung trägst du
vorher unter „Absender zum Prüfen“ ein Postfach ein.

### 6. Absender prüfen

Trage bei „Absender der Geräte“ die Adressen ein, die deine Geräte als Absender verwenden, je Adresse eine Zeile. „Absender prüfen“
testet genau diese Adressen. Fehlt ein Recht, steht daneben der fertige PowerShell-Befehl zum Kopieren. Das Relay setzt selbst keine
Rechte: Führe den Befehl in Exchange Online PowerShell aus und prüfe danach noch einmal.

### 7. Testmail

Karte Testmail unter Rückweg. Kommt sie an, funktioniert der ganze Weg.

## Was du danach siehst

Die Statuszeile oben im Bereich zeigt „Angemeldet“ (Browser, Gerätecode) bzw. „App-Anmeldung eingerichtet“. Im Dashboard
verschwindet das Fehlerband „Kein Rückweg konfiguriert“. „Anmeldung prüfen“ meldet die Anmeldung als Benutzer.

## So prüfst du es

1. „Anmeldung prüfen“ meldet Erfolg.
2. „Absender prüfen“ zeigt für jede Adresse „in Ordnung“.
3. Die Testmail kommt beim Empfänger an.

## Typische Fehlerbilder und Lösung

| Meldung | Ursache | Lösung |
|---|---|---|
| SMTP AUTH ist für dieses Postfach oder den Mandanten abgeschaltet | Freigabe fehlt | In Exchange Online `Set-CASMailbox -Identity <Postfach> -SmtpClientAuthenticationDisabled $false`, bis zu eine Stunde warten |
| Das Token ist gültig, aber Exchange lehnt es ab | Freigabe wirkt noch nicht, oder der Benutzer passt nicht zum Token | Warten und erneut prüfen, Anmelde-Benutzer kontrollieren |
| Die App ist nicht als öffentlicher Client freigegeben | Nur Gerätecode: Schalter fehlt | Entra Admin Center → App → Authentifizierung, „Öffentliche Clientflows zulassen“ auf Ja |
| Die Rückleitungsadresse ist in der App-Registrierung nicht eingetragen | Nur Browser: Umleitungs-URI fehlt | Die angezeigte Rückleitungsadresse genau so eintragen |
| Die Zustimmung fehlt | Administratorzustimmung fehlt | In der App unter API-Berechtigungen die Zustimmung erteilen |
| Die Anmeldung ist abgelaufen oder widerrufen | Passwortwechsel, Sitzung widerrufen oder 90 Tage ohne Nutzung | Neu anmelden |
| Dem Konto fehlt das Recht „Senden als“ | Absenderrecht fehlt | „Absender prüfen“, Befehl kopieren und ausführen |

## Rückbau

Karte Rückweg: „Abmelden“ löscht die gespeicherte Anmeldung. Danach den Weg wieder auf den Smarthost stellen und „Speichern“.
Die gespeicherte Anmeldung, das Zertifikat und das Secret der App liegen verschlüsselt in `data/geheim`, der Schlüssel getrennt davon im
Ordner `schluessel` (Docker: Volume `./schluessel:/app/schluessel`). Alles davon ist nicht Teil des Backups; nach einer
Wiederherstellung meldest du dich einmal neu an und erzeugst bzw. trägst den Nachweis der App noch einmal ein.
