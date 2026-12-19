# Leitfaden: Exchange Online als Absender einrichten und prüfen

Gilt für das **EXO SMTP Relay** im Smarthost-Modus unter Docker. Exchange Online schickt seine ausgehende Post über einen Outbound-Connector (Typ Partner) an das Relay; das Relay stellt sie über den Direktversand zu.

> **Stand: eingefroren.** Diese Betriebsart bleibt, wie sie ist. Es gibt keine Karte im Relay, die den Connector anlegt; du richtest ihn mit den Befehlen unten selbst in Exchange ein. Für Drucker, Scanner und Anwendungen brauchst du das nicht.

## Ziel

Post, die Benutzer deines Mandanten an externe Empfänger senden, läuft von Exchange Online über das Relay ins Internet, mit der IP-Adresse und der DKIM-Signatur des Relays. Am Ende zeigt der Nachrichtenverlauf in Exchange den Connector, und das Relay zählt die angenommene Post.

## Wann brauche ich das

Nur wenn Exchange Online selbst über dieses Relay senden soll, etwa weil ausgehende Post eine feste IP-Adresse oder eine eigene Signatur braucht. Der Regelfall ist der umgekehrte Weg: Geräte liefern am Relay ein, das Relay übergibt an Exchange.

## Voraussetzungen

- Docker-Variante, Rückweg „Smarthost, Port 25“, Direktversand läuft (Leitfaden Direktversand).
- Die Mandanten-ID ist im Relay bekannt (Einrichtung).
- Das Relay hat unter seinem Hostnamen ein Zertifikat einer öffentlichen CA und ist aus dem Internet auf Port 25 erreichbar. Exchange prüft dieses Zertifikat.
- Du hast in Exchange Online eine Rolle, die Connectors und Transportregeln anlegen darf (Exchange-Administrator), und das Modul ExchangeOnlineManagement.

## Schritte

1. **Im Relay einschalten.** Reiter Erweitert, Karte „Spezialfunktionen“, Eintrag „Exchange Online als Absender“, Haken bei „Post von Exchange Online annehmen“, Speichern. Ist der Haken gesperrt, steht darüber der Grund (Mandanten-ID fehlt oder der Direktversand läuft nicht).
2. **Mit Exchange Online verbinden** (PowerShell, `<relay.example.com>` ist der Hostname des Relays):

   ```powershell
   Connect-ExchangeOnline
   ```

3. **Outbound-Connector Partner → Relay anlegen.** Der Connector gilt nur für Post, die eine Transportregel auswählt, sonst ginge die ganze ausgehende Post darüber:

   ```powershell
   New-OutboundConnector -Name "Relay ausgehend" -ConnectorType Partner `
       -SmartHosts "<relay.example.com>" -UseMXRecord $false `
       -TlsSettings DomainValidation -TlsDomain "<relay.example.com>" `
       -IsTransportRuleScoped $true
   ```

   `DomainValidation` prüft laut Microsoft zusätzlich zu Verschlüsselung und Zertifikatskette, ob der Name im Zertifikat des Relays zu `-TlsDomain` passt. `-TlsDomain` hat nur mit diesem Wert eine Wirkung. `CertificateValidation` prüft nur die Kette und den Sperrstatus, nicht den Namen. Deshalb ist `DomainValidation` hier die bessere Wahl. Es braucht auf Port 25 ein Zertifikat einer öffentlichen CA, dessen Name zum Hostnamen passt.

   **Zwei Wege, die Post zu steuern.** Entweder über eine Transportregel (dieser Schritt und der nächste, `-IsTransportRuleScoped $true`) oder über Zieldomänen: Dann lässt du `-IsTransportRuleScoped` weg und gibst `-RecipientDomains "<ziel.example.com>"` an, und der Connector gilt für Post an diese Domänen. Der Regelweg lässt dich nach Absender, Gruppe oder weiteren Bedingungen auswählen. Der Domänenweg ist einfacher, wenn nur bestimmte Zieldomänen über das Relay laufen sollen. Microsoft warnt davor, den Connector auf alle Domänen auszudehnen, wenn du nur testen willst. Achtung: `-RecipientDomains "*"` ohne Bindung an eine Transportregel (`IsTransportRuleScoped $false`) macht den Connector für die gesamte externe Post des Mandanten wirksam. Dann läuft alles, was die Organisation nach außen schickt, über das Relay. Nimm für Tests eine einzelne Zieldomäne oder die Transportregel mit `-From`.

4. **Transportregel anlegen**, die ausgehende Post an externe Empfänger über diesen Connector leitet:

   ```powershell
   New-TransportRule -Name "Relay ausgehend" `
       -FromScope InOrganization -SentToScope NotInOrganization `
       -RouteMessageOutboundConnector "Relay ausgehend"
   ```

   Willst du zuerst nur einen Absender testen, ergänze `-From "<testbenutzer@example.com>"`.

## Was du danach siehst

- Im Relay zeigt das Dashboard einen Hinweis auf die Spezialfunktion; die Karte meldet „eingeschaltet“.
- In Exchange stehen Connector und Regel aktiv in der Liste. Eine Testmail eines Benutzers an eine externe Adresse kommt dort an, und im Nachrichtenverlauf steht der Connector.

## So prüfst du es

```powershell
Get-OutboundConnector "Relay ausgehend" | Format-List Name, Enabled, ConnectorType, SmartHosts, TlsSettings, IsTransportRuleScoped
Get-TransportRule "Relay ausgehend" | Format-List Name, State, RouteMessageOutboundConnector
Get-MessageTraceV2 -SenderAddress "<testbenutzer@example.com>" -StartDate (Get-Date).AddHours(-1) -EndDate (Get-Date) |
    Format-Table Received, SenderAddress, RecipientAddress, Status
```

Status Delivered heißt: Das Relay hat die Post angenommen und weitergegeben. Das Protokoll im Relay zeigt die Verbindung von Exchange Online.

## Typische Fehlerbilder und Lösung

- **Status Pending oder Failed mit TLS-Fehler:** Exchange prüft das Zertifikat des Relays. Der Name im Zertifikat muss zu `-TlsDomain` passen (bei `DomainValidation`) und von einer öffentlichen CA stammen; Port 25 muss aus dem Internet erreichbar sein.
- **Das Relay antwortet mit 550:** Der Mandant im Kopf der Post passt nicht zur bekannten Mandanten-ID, oder der Empfänger gehört dem eigenen Mandanten. Post an den eigenen Mandanten nimmt das Relay nicht an.
- **Die ganze Post läuft über das Relay:** Der Connector ist nicht auf die Regel beschränkt. Prüfe `IsTransportRuleScoped`; es muss `True` sein.
- **Mailschleife erkannt (554):** Eine Regel in Exchange leitet Post zurück an das Relay. Diese Regel prüfen.
- **Der Haken im Relay bleibt gesperrt:** Mandanten-ID eintragen und den Direktversand einschalten (Leitfaden Direktversand).

Hinweis: Die Befehle sind aus der Dokumentation von Microsoft zusammengestellt und nicht gegen einen echten Mandanten geprüft.

## Rückbau

```powershell
Remove-TransportRule "Relay ausgehend" -Confirm:$false
Remove-OutboundConnector "Relay ausgehend" -Confirm:$false
```

Danach im Relay den Haken bei „Post von Exchange Online annehmen“ entfernen und speichern.
