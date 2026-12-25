# Leitfaden: Direktversand einrichten und prüfen

Gilt für die Docker-Variante des **EXO SMTP Relay**.

## Ziel

Das Relay stellt Post an Empfänger **außerhalb deines Tenants** selbst zu: über den mitgelieferten
Postfix-Container direkt an den Mailserver des Empfängers (Betriebsart „Direkt an den Mailserver des Empfängers“)
oder über einen Smarthost. Post an Empfänger deiner eigenen Domänen geht weiter über Exchange Online.

Am Ende weißt du: Der Direktversand läuft, Empfänger bewerten die Post als echt (SPF, DKIM, DMARC),
und du kannst jeden Schritt zurücknehmen.

## Wann brauche ich das

- Du willst Exchange Online bei Post an Externe entlasten oder deren Sendegrenzen umgehen.
- Geräte (Scanner, Drucker, Anwendungen) sollen an Kunden und Lieferanten senden.

Nicht nötig, wenn deine Geräte nur an Postfächer im eigenen Tenant senden. Dann bleibt der
Direktversand aus („Direktversand ist aus“ ist der Normalzustand).

## Voraussetzungen

| Was | Warum | Wo du es prüfst |
|---|---|---|
| Docker-Variante, beide Container laufen | Der Direktversand braucht den Postfix-Container `exo-smtp-relay-mta`. | `docker ps` zeigt `exo-smtp-relay` und `exo-smtp-relay-mta` mit `Up`. |
| **Hostname** des Relays | Er ist der HELO-Name, mit dem sich Postfix bei Empfängern meldet. Ohne ihn ist der Direktversand gesperrt. | Einstellungen → Allgemein → Relay → „Hostname“ |
| **Port 25 ausgehend** offen | Empfänger nehmen Post nur auf Port 25 an. Viele Cloud-Anbieter und manche Internetanschlüsse sperren ihn. | „Port 25 prüfen“ (Schritt 3) |
| **PTR** (Reverse-DNS) der Ausgangsadresse | Er sollte auf den Hostnamen zeigen, und der Hostname auf dieselbe Adresse. Große Anbieter bewerten sonst als Spam. Setzen kann ihn nur der Anbieter des Anschlusses. | „DNS prüfen“ (Schritt 4) |
| **SPF** der Absenderdomäne | Die Ausgangsadresse muss im SPF-Eintrag stehen. | „DNS prüfen“ (Schritt 4) |
| **DKIM** der Absenderdomäne | Das Relay signiert jede Mail; der öffentliche Schlüssel steht im DNS. | Einstellungen → DKIM (Schritt 5) |
| **DMARC** der Absenderdomäne | Sagt Empfängern, was bei fehlendem SPF/DKIM geschehen soll. Für den Anfang genügt `p=none`. | „DNS prüfen“ (Schritt 4) |

Wer die DNS-Einträge der Absenderdomäne nicht selbst ändern kann, braucht dafür jemanden mit Zugriff.

## Schritte

Alle Namen in „Anführungszeichen“ sind Beschriftungen der Oberfläche.

### 1. Hostname setzen

Einstellungen → Allgemein → Relay → „Hostname“, z. B. `relay.example.com`, dann „Speichern“. Der Name muss
im DNS auf die Ausgangsadresse zeigen (A-Eintrag) und zum PTR passen.

### 2. Direktversand öffnen

Einstellungen → Erweitert → Direktversand. Oben in der Karte steht die Statuszeile. Sie ist der Ort, an dem du
immer siehst, ob der Direktversand läuft (siehe den Abschnitt *Was du danach siehst*).

- „Betriebsart“: „Direkt an den Mailserver des Empfängers“ (Regelfall) oder „Über einen Smarthost“, wenn Port 25
  ausgehend gesperrt ist. Für den Smarthost trägst du „Smarthost des Direktversands“, den Port und
  bei Bedarf „Login am Smarthost“ und „Passwort am Smarthost“ ein.
- „Name gegenüber fremden Mailservern (HELO)“ ist nur eine Anzeige: der Hostname aus Schritt 1.
- „Ausgangsadresse“: die öffentliche IPv4-Adresse, mit der der Postfix ins Internet geht. „Erkennen“
  trägt einen Vorschlag ein. Gespeichert wird erst mit „Speichern“.

### 3. Port 25 prüfen

„Port 25 prüfen“. Grün heißt: Port 25 ausgehend ist offen. Rot heißt: Dein Anbieter sperrt ihn.
Dann nur „Über einen Smarthost“.

### 4. DNS prüfen

Trage bei „Absenderdomäne“ die Domäne ein, von der deine Geräte senden, und wähle „DNS prüfen“.
Die Prüfung zeigt SPF, DMARC und PTR. Fehlt die Ausgangsadresse im SPF, steht der benötigte
Eintrag darunter. Er ersetzt den bestehenden SPF-Eintrag, es darf keinen zweiten geben.

### 5. DKIM einrichten

Einstellungen → DKIM.

1. Bei „DKIM-Domäne“ die Absenderdomäne eintragen, „Domäne hinzufügen“. Das Relay erzeugt den Schlüssel.
2. Den angezeigten TXT-Eintrag beim DNS-Anbieter veröffentlichen.
3. Nach einigen Minuten „DNS prüfen“. Der Zustand muss grün „veröffentlicht und passend“ zeigen.

Ohne Schlüssel geht Post dieser Domäne unsigniert hinaus.

### 6. Selbst zustellen einschalten

Einstellungen → Erweitert → Direktversand: „Selbst zustellen“ ankreuzen, dann „Speichern“.

**Was „Selbst zustellen“ bedeutet:** Das Relay übergibt Post an externe Empfänger nicht mehr an
Exchange Online, sondern an den eigenen Postfix, der sie direkt beim Mailserver des Empfängers abliefert.
Der Schalter allein verändert nichts an Post an Empfänger deines Tenants. Welche Empfänger als
„extern“ gelten und welchen Weg sie nehmen, steht in Einstellungen → Mail-Routing:
„Externe Empfänger“ steht standardmäßig auf „Selbst zustellen (Direktversand)“. Mit einer Ausnahme
nach Empfängerdomäne („Ausnahme speichern“) schickst du einzelne Domänen trotzdem „Über Exchange Online“.

### 7. Ein Gerät mit „Darf extern senden“ eintragen

Jedes Gerät darf zunächst nur an Empfänger im eigenen Tenant senden. Für externe Empfänger braucht
es zwei Dinge:

1. Die Adresse des Geräts steht unter Geräte, **mit „Darf extern senden“**.
   Neu: „Gerät von Hand hinzufügen“ → „IP-Adresse des Geräts“, „Name des Geräts“, „Hinzufügen“.
   Dann bei dem Gerät „Darf extern senden“ ankreuzen und „Speichern“.
2. Die Adresse liegt in den **erlaubten Netzen** für Port 25 (Einstellungen → Allgemein → Relay → „Erlaubte Netze“).
   Ein neu hinzugefügtes Gerät trägt seine Adresse dort selbst ein. Kontrolliere es trotzdem, und trage ein
   fehlendes Netz von Hand ein („Speichern“). **Leer heißt: niemand darf einliefern.**

Für einen **Testrechner** (der Rechner, von dem du eine Probe-Mail schickst) gilt dasselbe wie für jedes
andere Gerät: seine IP-Adresse unter Geräte, mit „Darf extern senden“, und sein Netz bei „Erlaubte Netze“.

## Was du danach siehst

Die Statuszeile oben in der Karte Direktversand ist die eine Stelle, an der du siehst, ob der
Direktversand läuft (grün ✓ läuft, rot ✕ gesperrt oder nicht erreichbar, grau ○ aus). Möglich sind:

```oberflaeche
Direktversand läuft · Postfix-Container erreichbar · seit Mitternacht (UTC): 0 zugestellt, 0 zurückgestellt, 0 abgewiesen · Warteschlange 0
Direktversand ist aus
Direktversand eingeschaltet, aber gesperrt:
Postfix-Container nicht erreichbar
```

- „Direktversand ist aus“: Der Schalter „Selbst zustellen“ ist nicht gespeichert.
- „gesperrt“: Der Grund steht dahinter, meist fehlt der Hostname (Schritt 1).
- „Postfix-Container nicht erreichbar“: `docker compose up -d` im Verzeichnis des Relays startet ihn.

Die Karte Mail-Routing verweist darauf und zeigt keinen eigenen Zustand:

```oberflaeche
Die Regeln unten gelten, solange der Direktversand läuft
Die Regeln unten wirken erst, wenn der Direktversand läuft — bis dahin geht alle Post über Exchange Online
```

Rückmeldungen der Knöpfe:

```oberflaeche
gespeichert — Postfix übernimmt es in wenigen Sekunden
Port 25 ausgehend offen —
Port 25 ausgehend gesperrt oder keine Gegenstelle erreichbar:
veröffentlicht und passend
im DNS nicht gefunden
```

## So prüfst du es

### Mit der Testmail der Oberfläche (bequemster Weg)

Einstellungen → Erweitert → Direktversand, unten in der Karte „Testmail“ (dieselbe Testmail gibt es unter
Einstellungen → Zustellung an Exchange):

1. „Absender“: eine Adresse deiner Absenderdomäne.
2. „Empfänger“: ein Postfach bei einem fremden Anbieter, z. B. ein Gmail-Konto von dir.
3. „Senden wie dieses Gerät“: ein Gerät, hinter dem „(darf extern senden)“ steht.
4. „Testmail senden“.

Danach steht unter der Karte:

```oberflaeche
an den Direktversand übergeben
Antwort des eigenen Postfix:
Das ist erst die Übernahme durch den eigenen Postfix, nicht die Zustellung.
```

Das ist bewusst nur die **Übernahme durch den eigenen Postfix**. Darunter erscheint nach wenigen
Sekunden, was der Postfix daraus gemacht hat — mit der Antwort des fremden Mailservers:

```oberflaeche
Der Postfix stellt zu
Zugestellt
Abgewiesen
Zurückgestellt
der Postfix versucht es weiter
Die Mail steht nicht mehr im Ausschnitt des Zustellprotokolls
```

„Zurückgestellt“ ist kein Fehler: Der fremde Server hat vorläufig abgelehnt (etwa wegen Greylisting),
der Postfix versucht es über Tage von selbst erneut. Bei „Abgewiesen“ steht der Grund dabei, bei
häufigen Gründen auch, was zu tun ist. Dieselben Einträge stehen in der Karte Direktversand unter
„Letzte Zustellungen“. Das ist ein Ausschnitt aus dem Protokollende des Postfix, nicht die Liste aller
Versuche; ältere fallen heraus. Das ganze Protokoll liest du auf dem Docker-Host:

```
docker logs exo-smtp-relay-mta
```

Dort steht pro Empfänger eine Zeile mit `status=sent`, `status=deferred` oder `status=bounced`.

Steht stattdessen „an Exchange übergeben“, ist der Empfänger als intern erkannt worden oder der Weg
steht auf „Über Exchange Online“ (Mail-Routing, „Ausnahme speichern“).

### Mailkopf des Empfängers lesen

Öffne die angekommene Mail im Empfängerpostfach und lasse dir den Original-Mailkopf anzeigen
(bei Gmail im Menü der Mail: Original anzeigen). Das Soll:

| Was | Wo im Kopf | Soll |
|---|---|---|
| SPF | `Authentication-Results` | `spf=pass` |
| DKIM | `Authentication-Results` | `dkim=pass header.d=<deine Domäne>` |
| DMARC | `Authentication-Results` | `dmarc=pass` |
| HELO | unterste fremde `Received: from …` | dein Hostname |
| IP und Name | dieselbe `Received`-Zeile | deine Ausgangsadresse, mit passendem Namen |
| Ordner | — | Posteingang, nicht Spam |

### Mit einem Mailprogramm von der Kommandozeile

Statt der Testmail geht auch `swaks` von einem freigegebenen Gerät:

```
swaks --server relay.example.com:25 --from test@example.com --to du@example.net
```

`250` am Ende heißt: vom Relay angenommen. Alles Weitere wie oben.

## Typische Fehlerbilder und Lösung

| Bild | Ursache | Lösung |
|---|---|---|
| „Selbst zustellen“ lässt sich nicht einschalten, Hinweis auf den Hostnamen | Kein Hostname gesetzt | Schritt 1 |
| „Port 25 ausgehend gesperrt oder keine Gegenstelle erreichbar“ | Der Anbieter sperrt Port 25 ausgehend | Anbieter fragen oder Betriebsart „Über einen Smarthost“ |
| Testmail: `550 5.7.1 Relay nur an Empfänger im eigenen Tenant` | Das gewählte Gerät hat kein „Darf extern senden“ | Schritt 7 |
| Einlieferung wird mit 554 abgewiesen, das Gerät steht nicht unter „Abgewiesen“ | Die Adresse liegt nicht in den „Erlaubte Netze“ | Schritt 7, Punkt 2 |
| Mail kommt im Spam an | PTR passt nicht zum Hostnamen, SPF ohne Ausgangsadresse oder DKIM fehlt | „DNS prüfen“ (Schritt 4), DKIM (Schritt 5), PTR beim Anschlussanbieter |
| `451 4.4.1 Übergabe an den Direktversand fehlgeschlagen, bitte erneut versuchen` | Postfix-Container nicht erreichbar | `docker compose up -d`; das Gerät wiederholt von selbst, niemand bekommt doppelt |
| Statuszeile zeigt „Postfix-Container nicht erreichbar“ | Container gestoppt | wie oben |
| `status=deferred` im Postfix-Protokoll | Der fremde Server weist vorläufig ab, häufig wegen PTR oder fehlendem SPF | Grund in der Zeile lesen, DNS prüfen; Postfix versucht es über Tage weiter |

Die genauen Texte, die die Oberfläche und das Relay dazu zeigen:

```oberflaeche
550 5.7.1 Relay nur an Empfänger im eigenen Tenant
451 4.4.1 Übergabe an den Direktversand fehlgeschlagen, bitte erneut versuchen
Der Direktversand braucht den Hostnamen des Relays
```

## Rückbau

1. Einstellungen → Erweitert → Direktversand: „Selbst zustellen“ abwählen, „Speichern“. Die Post geht danach
   wieder vollständig über Exchange Online.
2. Ein Testrechner: unter Geräte entfernen oder „Darf extern senden“ abwählen.
3. Ausnahmen in Mail-Routing mit „Entfernen“ löschen, falls du sie angelegt hast.
4. SPF, DKIM und DMARC dürfen stehen bleiben. Bei SPF kannst du die Ausgangsadresse wieder entfernen.

