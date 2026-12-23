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
| Recht in der App | Anwendungsrecht `SMTP.SendAsApp` unter „Office 365 Exchange Online“, mit Administratorzustimmung. | Entra Admin Center → App → API-Berechtigungen |
| Zertifikat oder Secret der App | Der Nachweis, mit dem sich das Relay als App anmeldet. | Karte Rückweg, „Nachweis der App“ |
| SMTP AUTH am Postfach | Ohne die Freigabe lehnt Exchange mit 535 ab, auch bei gültigem Token. Die Freigabe wirkt nach bis zu einer Stunde. | „Anmeldung prüfen“ |
| Dienstprinzipal in Exchange Online | Exchange muss die App kennen, und er braucht Vollzugriff auf jedes Absenderpostfach. | „Absender prüfen“ zeigt die Befehle |

## Schritte

Alle Namen in „Anführungszeichen“ sind Beschriftungen der Oberfläche.

### 1. Weg wählen

Einstellungen → Rückweg → „Port 587 mit OAuth“. Darunter erscheint der Bereich der Anmeldung mit der Statuszeile oben.

### 2. App eintragen

Bei „App-ID der OAuth-App“ die Anwendungs-ID der eigenen App eintragen, bei „Mandant“ die Mandanten-ID oder -Domäne, dann
„Speichern“. Dazu „Objekt-ID der Unternehmens-App“ eintragen, damit „Absender prüfen“ fertige Befehle liefert.

### 3. Nachweis der App

Bei „Nachweis der App“ wählst du:

- „Zertifikat“: „Zertifikat erzeugen“, dann den öffentlichen Teil herunterladen und in Entra bei der App unter Zertifikate hochladen.
  Der private Teil verlässt das Relay nie.
- „Secret“: In Entra ein Clientgeheimnis erzeugen, den Wert bei „Secret“ eintragen und „Secret speichern“ wählen. Das Relay zeigt ihn nie wieder.

Die Statuszeile zeigt danach, ob App-ID, Mandant und Nachweis da sind.

### 4. Absender festlegen

Bei „Absender zum Prüfen“ ein Postfach eintragen, mit dem „Anmeldung prüfen“ und die Testmail senden. Der Absender jeder Nachricht muss
ein Postfach sein, auf das die App Vollzugriff hat.

### 5. Anmeldung prüfen

„Anmeldung prüfen“ führt die Anmeldung bei Exchange Online wirklich durch (ohne Nachricht).

### 6. Absender prüfen

Trage bei „Absender der Geräte“ die Adressen ein, die deine Geräte als Absender verwenden, je Adresse eine Zeile. „Absender prüfen“
testet genau diese Adressen. Fehlt ein Recht, steht daneben der fertige PowerShell-Befehl zum Kopieren. Das Relay setzt selbst keine
Rechte: Führe den Befehl in Exchange Online PowerShell aus und prüfe danach noch einmal.

### 7. Testmail

Karte Testmail unter Rückweg. Kommt sie an, funktioniert der ganze Weg.

## Was du danach siehst

Die Statuszeile oben im Bereich zeigt „App-Anmeldung eingerichtet“. Im Dashboard verschwindet das Fehlerband
„Das Relay nimmt keine Post an, weil kein Rückweg eingerichtet ist“. „Anmeldung prüfen“ meldet die Anmeldung für das eingetragene Postfach.

## So prüfst du es

1. „Anmeldung prüfen“ meldet Erfolg.
2. „Absender prüfen“ zeigt für jede Adresse „in Ordnung“.
3. Die Testmail kommt beim Empfänger an.

## Typische Fehlerbilder und Lösung

| Meldung | Ursache | Lösung |
|---|---|---|
| SMTP AUTH ist für dieses Postfach oder den Mandanten abgeschaltet | Freigabe fehlt | In Exchange Online `Set-CASMailbox -Identity <Postfach> -SmtpClientAuthenticationDisabled $false`, bis zu eine Stunde warten |
| Das Token ist gültig, aber Exchange lehnt es ab | Freigabe wirkt noch nicht, oder der Dienstprinzipal hat keinen Vollzugriff auf das Postfach | Warten und erneut prüfen; „Absender prüfen“ zeigt den Befehl |
| Die Zustimmung fehlt | Administratorzustimmung fehlt | In der App unter API-Berechtigungen die Zustimmung erteilen |

## Rückbau

Danach den Weg wieder auf den Smarthost stellen und „Speichern“. Zertifikat und Secret der App liegen verschlüsselt in `data/geheim`, der
Schlüssel getrennt davon im Ordner `schluessel` (Docker: Volume `./schluessel:/app/schluessel`). Beides ist nicht Teil des Backups; nach
einer Wiederherstellung erzeugst du das Zertifikat neu bzw. trägst das Secret noch einmal ein.
