# Leitfaden: Sende-Identitäten einrichten und prüfen

Gilt für das **EXO SMTP Relay**. Geräte liefern am Port 587 mit eigenem Login ein; jede Identität sendet als genau eine Adresse, `login@domäne`.

## Ziel

Ein Gerät meldet sich mit Benutzer und Passwort über TLS am Relay an und sendet nur als die Adresse seiner Identität. Am Ende weißt du: Anmeldung und Absender werden geprüft, das Postfach in Exchange besteht, und du kannst alles zurücknehmen.

## Wann brauche ich das

Wenn ein Gerät nicht über seine IP-Adresse erkannt werden soll oder kann, aber Benutzer und Passwort beherrscht.

## Voraussetzungen

- Das Relay hat ein TLS-Zertifikat (jede Instanz braucht eines, die Einrichtung ist erst damit fertig). Ohne Zertifikat bleibt der Port 587 zu.
- Die Zustellung an Exchange steht auf „Port 587 mit OAuth“ mit einer eigenen App (siehe [Leitfaden Zustellung an Exchange über Port 587 mit OAuth einrichten und prüfen](rueckweg-587-oauth.md)).
- Docker: In der `docker-compose.yml` ist unter `ports:` die Zeile `- "587:587"` eingetragen (die Datei der Fassung enthält sie; eigene Anpassungen stehen in der `docker-compose.override.yml`). Windows: Der Installer legt eine Firewall-Regel für Port 587 an.

## Schritte

1. Seite **Geräte**, Karte **Sende-Identitäten**: **Anmeldung mit Login (Port 587) einschalten** ankreuzen.
2. Anzeigename, Login, Passwort und Domäne eintragen und **Identität anlegen** wählen. Das dauert bis zu einer Minute: Exchange erzeugt das Postfach ohne Lizenz und gibt es für die OAuth-App frei.
3. Am Gerät als Postausgangsserver `Relay-Name:587` mit STARTTLS und das Login eintragen. Absender ist `login@domäne`.
4. Kann ein altes Gerät kein TLS, wähle bei genau dieser Identität den Haken „TLS erforderlich“ ab. Ab Werk ist er angekreuzt. Beim Abwählen fragt die Oberfläche nach, denn das Passwort dieser Identität geht dann unverschlüsselt über das Netz; empfohlen bleibt TLS. In der Zeile steht danach „ohne TLS“.

## Was du danach siehst

Die Identität steht in der Tabelle, die Spalte „Zuletzt“ zeigt die letzte Zustellung, „Heute / Kontingent“ die Zahl der Mails des Tages.

## So prüfst du es

Sende von dem Gerät eine Mail an ein internes Postfach. Sie erscheint im Protokoll mit der Quelle `587:<login>`. Mit einer anderen Absenderadresse lehnt das Relay die Mail ab.

## Typische Fehlerbilder und Lösung

- **Anmeldung abgelehnt:** Passwort falsch, Identität nicht aktiv, Einlieferung nicht eingeschaltet oder das Gerät meldet sich ohne TLS an, obwohl bei der Identität „TLS erforderlich“ angekreuzt ist (im Protokoll steht `Anmeldung ohne TLS abgewiesen`). Nach mehreren Fehlversuchen bremst das Relay die Anmeldung kurz.
- **Neu angelegte Identität, Mail wird mit 451 zurückgestellt:** Exchange braucht nach dem Anlegen bis zu einer Stunde, bis die Freigabe wirkt, und antwortet bis dahin mit 430 4.2.0. Das Relay meldet dem Gerät 451, das Gerät wiederholt, die Mail geht nicht verloren. Meist genügt Abwarten.
- **Das Anlegen sagt, die App habe nur Leserechte:** Das Relay hat seine Exchange-Rechte nach der Einrichtung auf „nur lesen“ gesetzt und kann kein Postfach anlegen. Unter Einrichtung im Block „Rechte“ **Admin-Recht für Änderungen holen** (Heraufstufen), die Identität anlegen und danach wieder herabstufen. Bis dahin entsteht keine halbe Identität.
- **Postfach nicht bereit:** **Postfach prüfen** wiederholt das Anlegen und die Freigabe in Exchange.
- **Externer Empfänger abgelehnt:** Bei der Identität den Haken „Extern“ setzen.

## Rückbau

**Löschen** entfernt die Identität; das Login meldet sich danach nicht mehr an. Das Postfach in Exchange bleibt bestehen und wird bei Bedarf dort gelöscht. Mit dem Schalter **Anmeldung mit Login (Port 587) einschalten** aus ist der Port für alle Logins gesperrt.
