# EXO SMTP Relay

Ein schlanker SMTP-Relay-Dienst für die Geräte und Anwendungen in deinem Netz —
Drucker, Scanner, Fachanwendungen —, die bisher anonym bei einem lokalen
Exchange-Server abgeliefert haben. Der Dienst nimmt ihre Post auf Port 25
entgegen, prüft Gerät, Absender und Ziel und übergibt sie an Exchange Online.

Er ist die Auskopplung des SMTP-Relays aus dem
[EXO Signature Gateway](https://github.com/azitc-ac/EXO-Signature-Gateway):
dieselben Regeln, dieselbe Geräteliste, derselbe Lernmodus — ohne Signaturen,
S/MIME und Hub-Anbindung. Du betreibst ihn als Docker-Container (amd64/arm64) oder als **Windows-Dienst**.

## Schnellstart: vom Download bis zum ersten Gerät

**Bevor du anfängst:**

| Was | Wozu |
|---|---|
| Ein Server im eigenen Netz: Windows mit PowerShell 5.1 oder Linux mit Docker (Compose ab 2.24) | darauf läuft das Relay |
| Ein Konto, das *Globaler Administrator* ist (bei PIM vorher aktivieren) | einmal für den Entra-Login |
| Ein Name für das Relay in deiner öffentlichen Domäne, im internen DNS auf den Server eingetragen, dazu Zugriff auf die öffentliche DNS-Zone für einen TXT-Eintrag (API von IONOS oder Azure DNS, sonst von Hand alle 60 bis 90 Tage) | TLS-Zertifikat und Connector |
| Ausgehend TCP 25 zu `*.mail.protection.outlook.com` und TCP 443, dazu DNS (Port 53) | Zustellung, Einrichtung, Zertifikat |
| Eingehend TCP 25 von deinen Geräten zum Server, auch über Firewalls zwischen den Netzen | Annahme |

Ob Port 25 nach außen offen ist, zeigt auf dem Server `Test-NetConnection <tenant>.mail.protection.outlook.com -Port 25`
(Linux: `nc -vz <tenant>.mail.protection.outlook.com 25`). Ist er zu, nimm [Port 587 mit OAuth](docs/leitfaeden/rueckweg-587-oauth.md).

**Dann:**

1. Installieren: [Windows-Dienst](#windows-dienst) oder [Docker](#docker-linux-raspberry-pi).
2. Weboberfläche öffnen: `http://<server>:8443`, Anmeldung `admin` / `admin`.
3. Der [Einrichtung](#einrichtung--wenige-klicks) folgen, sechs Schritte.
4. [Das Gerät einstellen](#das-gerät-einstellen) und eine Testmail auslösen.

Alles Weitere in diesem README brauchst du für das erste Gerät nicht.

### Das Gerät einstellen

| Am Gerät | Wert |
|---|---|
| Postausgangsserver (SMTP) | Name des Relays, wie er im Zertifikat steht, z. B. `relay.example.com`; die IP-Adresse nur, wenn das Gerät das Zertifikat nicht prüft |
| Port | 25, oder der Ausweichport, den du bei der Installation gewählt hast |
| Anmeldung | keine; ist am Gerät noch ein Benutzer mit Kennwort eingetragen, schalte die Anmeldung aus |
| Verschlüsselung | STARTTLS, wenn das Gerät es kann |
| Absender | eine Adresse deiner eigenen Domäne, z. B. `scanner@example.com`; das Postfach muss es nicht geben |
| Empfänger | ein Postfach deines Tenants; externe Empfänger erst, wenn du dem Gerät „Darf extern senden“ erlaubst |

Lehnt das Relay ab, steht der Grund unter *Geräte → Abgewiesen*. Die Übersicht zeigt Mails freigegebener Geräte; auf
abgewiesene Geräte weist sie unter „Hinweise“ hin.

### Vom Exchange-Empfangsconnector umsteigen

1. Relay einrichten, wie oben. Der bisherige Exchange läuft weiter, beide stören sich nicht.
2. Sammle die Geräte: Notiere die erlaubten Adressen deines Empfangsconnectors (`Get-ReceiveConnector | fl Name,RemoteIPRanges`)
   und trag sie unter *Geräte* ein, oder starte den Lernmodus und löse an jedem Gerät eine Mail aus.
3. Stell ein einzelnes Gerät auf den Namen des Relays um und prüfe die Übersicht. Danach folgen die anderen, Gerät für Gerät.
   Wer an externe Empfänger schreibt, braucht „Darf extern senden“.
4. Schalte den alten Empfangsconnector erst ab, wenn dort nichts mehr ankommt. Zurück geht es bis dahin jederzeit: am Gerät
   wieder den alten Server eintragen.

### Vom IIS-SMTP-Dienst umsteigen

Läuft der alte Dienst auf demselben Server, belegt er Port 25:

1. Notiere die Adressen, die senden dürfen (IIS 6.0-Manager, Eigenschaften des virtuellen SMTP-Servers, Zugriffsregeln für die Weitergabe).
2. Warte, bis der Ordner `C:\inetpub\mailroot\Queue` leer ist. Halte dann den Dienst an und schalte den Autostart ab:
   `Stop-Service SMTPSVC; Set-Service SMTPSVC -StartupType Disabled`
3. Installiere das Relay und trag die Adressen unter *Geräte* ein. Die Geräte behalten Server und Port.
4. Zurück: das Relay anhalten (`Stop-Service ExoSmtpRelay`) und den alten Dienst wieder starten.

### Täglich ein Blick genügt

Die erste Zeile der *Übersicht* sagt, ob Post angenommen und zugestellt wird. Steht darunter ein Hinweis auf abgewiesene Geräte,
sieh unter *Geräte → Abgewiesen* nach dem Grund. Berichte über unzustellbare Mails gehen an die Absenderadresse des Geräts:
Gibt es dazu kein Postfach, liest sie niemand. Nimm für wichtige Geräte eine Adresse, die jemand liest.

---

**Womit das Relay außerhalb deines Netzes spricht:**

- **Exchange Online per SMTP** — die Zustellung (TCP 25 oder 587).
- **Exchange Online per PowerShell** (Modul ExchangeOnlineManagement, Anmeldung mit dem
  Auth-Zertifikat der App) — im Betrieb stündlich für die Postfachliste und, nach dem
  Herabstufen, für die Messung der Rechte der App, bis das Herabstufen wirkt.
- **Microsoft Entra / Graph** — die Anmeldung als Globaler Administrator gibt es nur im
  Einrichtungsassistenten (Schritt 3) und wenn du die Rechte der App später kurz
  zurückholst. Im Betrieb ruft das Relay Graph nur auf, um den Schlüssel seiner eigenen
  App einmal im Jahr zu erneuern (siehe [Rechte der App](#rechte-der-app--so-wenig-wie-nötig)).
- **Let's Encrypt** (ACME) — für das TLS-Zertifikat, wenn du es so wählst
  ([HTTP-01 oder DNS-01](#lets-encrypt-http-01-und-dns-01)); bei DNS-01 mit Provider
  zusätzlich dessen DNS-API (IONOS, Azure DNS).
- **GitHub** — nur für die Prüfung auf neue Fassungen und deren Download.

Bis auf SMTP läuft das alles über HTTPS (TCP 443). DNS-01 fragt zusätzlich die Nameserver deiner Zone direkt (Port 53),
HTTP-01 braucht während der Ausstellung TCP 80 von außen.

Die Weboberfläche selbst hat ein eigenes Konto mit Passwort; eine Anmeldung mit
Microsoft-Konto gibt es dort nicht.

```
Drucker / Scanner / Anwendung
        │  SMTP :25 (STARTTLS angeboten, für Geräte nicht Pflicht)
        ▼
  EXO SMTP Relay  ──  Gerät in der Liste?  Absenderdomäne eigen?  Ziel zulässig?
        │  SMTP :25 + STARTTLS  (oder :587 mit OAuth)
        ▼
  Exchange Online  ──  Inbound-Connector  ──  Zustellung
```

---

## Die drei Grenzen

Ein Relay, das zu viel durchlässt, fällt nicht auf den Dienst zurück, sondern
auf deinen Ruf. Deshalb gelten drei Grenzen, inhaltsgleich mit dem Gateway:

1. **Gerät** — nur Adressen aus deiner Geräteliste dürfen einliefern. Davor steht ein Filter, die
   **Erlaubten Netze** (*Einstellungen → Allgemein → Relay*): Aus anderen Netzen nimmt das Relay nichts an
   (`554`), leer heißt niemand. Der Bereich des Lernmodus und von Hand eingetragene Geräte kommen von selbst
   dazu. Ein erlaubtes Netz allein gibt noch kein Gerät frei.
2. **Absender** — nur Domänen, die deinem Tenant gehören. Geprüft wird die Absenderadresse der Einlieferung
   (`MAIL FROM`), nicht die Zeile „Von“ in der Mail selbst.
3. **Ziel** — Vorgabe: nur Empfänger in deinem Tenant, je Gerät umstellbar.
   Geprüft wird gegen die *Adressen*, nicht gegen die Domäne: eine unbekannte
   Adresse deiner eigenen Domäne ergäbe einen Unzustellbarkeitsbericht nach
   außen.

**Lernmodus:** Kennst du nicht alle Geräte, gib einen Bereich (`192.0.2.0/24`
oder `198.51.100.10-198.51.100.20`) für höchstens zwei Stunden frei. Jedes Gerät,
das darin eine Mail mit einem Absender deiner Domäne an ein Postfach deines Tenants schickt,
landet in deiner Liste, zunächst nur für interne Empfänger. Außerhalb des Zeitfensters kommt
kein neues Gerät dazu; der Bereich bleibt unter den Erlaubten Netzen stehen.

**Ausfallrichtung:** Kennt der Dienst die Postfachadressen deines Tenants nicht,
weist er jede Einlieferung mit `451` ab — nicht durch. Scheitert die Übergabe an
Exchange, antwortet er ebenfalls mit `451`. Das Relay hat dann nichts angenommen
und nichts gespeichert: Ob die Mail später ankommt, hängt davon ab, ob das Gerät
es erneut versucht. Server und Fachanwendungen tun das, manche Drucker nicht.

**Größe:** Eine Mail darf höchstens 32 MB groß sein, das sind rund 24 MB Anhang.
Größere lehnt das Relay mit `552` ab; sie stehen in der Übersicht.

**Mehrere Empfänger:** Ist ein Empfänger für das Gerät nicht erlaubt, lehnt das
Relay die ganze Mail ab. Soll ein Gerät intern und extern melden, erlaube ihm
unter *Geräte* „Darf extern senden“ oder richte zwei Meldungen ein.

---

## Was du auf Exchange-Seite brauchst

| Was | Wozu | Pflicht |
|---|---|---|
| **Inbound-Connector** (OnPremises) | Exchange nimmt Post vom Relay für beliebige Absender deiner Domänen an | ja |
| **App-Registrierung** mit `Exchange.ManageAsApp` + Zertifikat — *Exchange-Administrator* nur zum Anlegen des Connectors, danach **nur Lesen** | Postfachliste abrufen, Connector anlegen | empfohlen |
| Ausgehend **Port 25** zum Smarthost (oder Port 587). Das ist der MX-Name einer deiner Domänen, z. B. `contoso-com.mail.protection.outlook.com`; der Assistent trägt ihn ein | Zustellung an Exchange | ja |

### Zustellung an Exchange: smarthost oder submit

Der Relay kann die angenommene Post auf zwei Wegen an Exchange Online übergeben:

**smarthost (Vorgabe)** — Port 25 + TLS-Zertifikat
  - Der Inbound-Connector erkennt dein Relay am TLS-Zertifikat
  - Zertifikat: öffentliche CA — kostenlos über **Let's Encrypt** (Einstellungen → Allgemein → TLS-Zertifikat, siehe
    [Let's Encrypt](#lets-encrypt-http-01-und-dns-01): HTTP-01 mit certbot, Linux/Docker; DNS-01
    über die DNS-API von IONOS oder Azure DNS mit automatischer Erneuerung oder von Hand, auch unter Windows)
    bzw. als PFX importiert — **oder** IP-basiert (feste Adresse nötig). Ein neues Zertifikat nutzt
    der Listener ohne Neustart; ohne Zertifikat gibt es kein STARTTLS (selbstsignierte Zertifikate
    gibt es seit 0.2.67 nicht mehr).
  - Braucht ausgehenden **Port 25** (blockiert in vielen Netzen)
  - Den Connector legt der Einrichtungsassistent selbst an (Schritt 4). Er nutzt dafür intern
    PowerShell mit dem Modul ExchangeOnlineManagement; du tippst nichts

**oauth** — Port 587 mit OAuth
  - Für Standorte **ohne ausgehenden Port 25**
  - App-Anmeldung mit Zertifikat oder Secret einer eigenen App, ohne Benutzer
    ([Leitfaden](docs/leitfaeden/rueckweg-587-oauth.md))
  - Achtung: Fehlt der Anmeldung das Recht auf eine Absenderadresse, lehnt Exchange die Mail ab
    (`SendAsDenied`); der Absender wird nicht umgeschrieben. „Absender prüfen“ zeigt fehlende Rechte samt Befehl
  - In der Web-Oberfläche unter *Einstellungen → EXO-Anbindung → Zustellung an Exchange* „Port 587 mit OAuth“ wählen
  - „Port 587 mit Basic Authentication“ (Konto und Passwort) gibt es nicht mehr, weil Microsoft SMTP AUTH mit Basic
    Authentication abschaltet. Stand die Zustellung darauf, sichert das Relay Konto und Passwort verschlüsselt, stellt
    nichts mehr zu (die Geräte wiederholen) und zeigt, dass die Zustellung umzustellen ist
    ([Hintergrund](docs/hintergruende.md#port-587-mit-basic-authentication-entfällt))

Der Inbound-Connector ist **in beiden Modi nötig** — er sagt Exchange, welche Adressen vom Relay kommen dürfen.
Willst du ihn selbst einrichten, nutze `app/scripts/setup_relay_connector.ps1`; das Skript läuft auf jedem
Windows-Rechner mit PowerShell 5.1 und dem Modul ExchangeOnlineManagement.

#### Zertifikatsname: nicht im Namensraum eines anderen Tenants

Passt der Name im Zertifikat deines Relays auf den Zertifikats-Connector (Typ On-Premises, auch über
eine Wildcard wie `*.example.com`) eines **anderen** Tenants, kann Exchange Online die Post diesem
Tenant zuordnen statt deinem.

Liegt der Zertifikatsname deines Relays in einem Namensraum, für den in einem **anderen** Tenant
schon ein Zertifikats-Connector existiert, dann landet die Post dort und nicht in deinem Tenant. Typisch
ist ein Hybrid-Connector mit Wildcard. Der andere Tenant leitet die Post dann mit seinen Regeln,
seinem Journaling und seinem Ruf weiter, und dein Connector greift nicht. Das betrifft vor allem
Umgebungen mit mehreren Tenants, etwa Tochterfirmen, Migrationen oder Test-Tenants.

- Wähle für das Relay einen Namen, der in keinen solchen Namensraum fällt, **oder** sorge dafür,
  dass der Zertifikats-Connector des anderen Tenants keine Wildcard verwendet.
- Prüfen kannst du das im **Message Trace**: Im Empfangsereignis (Receive) zeigt
  `InboundConnectorData`, welcher Connector gegriffen hat.

Ohne App-Registrierung geht es auch: Trag die Postfachadressen von Hand unter
*Einstellungen → EXO-Anbindung → Adressquelle* ein. Ihre Domänen gelten dann als deine eigenen.
Betreibst du das große Gateway, kannst du dessen `auth.pfx` und App-ID
übernehmen.

---

### Rechte der App — so wenig wie nötig

Die App braucht *Exchange-Administrator* nur, um den Inbound-Connector anzulegen.
Gleich danach stuft der Assistent sie herab, wenn deine Anmeldung aus Schritt 3 noch gilt; sonst zeigt Schritt 4
den Knopf „Anmelden und auf Leserechte zurücksetzen“. Sie kommt in eine Exchange-Rollengruppe
*„EXO SMTP Relay - nur lesen“* (*View-Only Recipients* + *View-Only Configuration*; mit eigenem
Anzeigenamen aus *Einstellungen → Allgemein → Relay* steht dieser vorn), und
die Entra-Rolle wird entfernt. Das ist eine zusätzliche Absicherung: Die App meldet
sich mit dem Auth-Zertifikat des Servers an, dessen privater Schlüssel geschützt auf dem
Server liegt (lesbar nur für den Dienst und lokale Administratoren). Nach dem Herabstufen
— Exchange übernimmt es erst nach einiger Zeit — könnte selbst damit niemand mehr
Connectoren, Transportregeln oder Postfächer ändern, nur noch die Postfachliste lesen.
Für eine spätere Änderung am Connector holst du das Admin-Recht unter
*Einrichtung → Schritt 4* kurz zurück; danach wird wieder herabgestuft.

**Mehrere Relays in einem Tenant:** Jedes Relay legt seine eigene App
(„EXO SMTP Relay (Hostname)“) und seinen eigenen Inbound-Connector an (ab 0.2.73) — keines
ersetzt die Schlüssel oder den Connector eines anderen. Gemeinsam ist nur die Login-App
„EXO SMTP Relay Login“ für die Anmeldefenster: Sie hat weder Schlüssel noch eigene Rechte;
jedes Relay trägt dort nur seine Rückadressen ein.

Was die App gerade wirklich darf, zeigt dir *Einrichtung → Rechte der App → Rechte jetzt messen*.

Exchange übernimmt das Herabstufen **nicht sofort**: Die Entra-Rolle ist sofort
weg, Exchange lässt die App aber noch eine Weile schreiben. Gemessen wurden
zwischen drei und viereinhalb Stunden (nach 202 Minuten noch Schreibrechte, nach 263 Minuten nicht
mehr); eine Frist nennt Microsoft nicht. Der Dienst misst deshalb
stündlich nach und zeigt unter *Einrichtung → Rechte der App*, ab wann die
Schreibrechte wirklich weg sind und nach wie vielen Minuten.

Der Schlüssel der App gilt **ein Jahr** und wird 30 Tage vor Ablauf selbst
erneuert (Graph `addKey`/`removeKey` — dafür braucht die App kein zusätzliches
Recht). Der alte Schlüssel wird im nächsten stündlichen Lauf ausgetragen, nicht
sofort: Entra kennt den neuen in den ersten Minuten noch nicht überall, und das
Austragen muss mit ihm belegt werden. Gelingt es einen Tag lang nicht, steht das
unter *Einrichtung → Schritt 4 → Auth-Zertifikat der App*.
Ist er doch einmal abgelaufen, genügt eine neue Anmeldung im Assistenten.

Das gilt nur für eine App, die der Assistent selbst angelegt hat. Nutzt das
Relay über ein importiertes Zertifikat die App des Signatur-Gateways mit, fasst
es deren Rechte und Schlüssel nicht an — das Gateway braucht im Betrieb
Schreibrechte.

### Betrieb ganz ohne App-Registrierung

Wer keinen Schlüssel mit Tenant-Rechten auf dem Server haben will, wählt im Assistenten in Schritt 3 **„Ohne Anmeldung von Hand
einrichten“**. Der Assistent führt dann durch diese Punkte und zeigt den Befehl für den Connector fertig zum Kopieren:

1. **Smarthost eintragen** (Schritt 3, später *Einstellungen → EXO-Anbindung → Smarthost-Adresse*):
   der MX-Name deiner Domäne, etwa `contoso-com.mail.protection.outlook.com`.
   Ohne ihn stellt das Relay nichts zu.
2. **Adressen von Hand** (Schritt 3, später *Einstellungen → EXO-Anbindung → Adressquelle*). Eine Zeile `@example.com` je Domäne genügt: Jede Adresse dieser Domäne
   gilt dann als internes Ziel. Gröber als die abgefragte Liste — auch
   Adressen, die es nicht gibt, gelten als intern; Exchange weist sie selbst ab.
   Willst du es genau, trägst du stattdessen die einzelnen Adressen ein.
3. **Connector selbst anlegen** (Schritt 4), als Administrator in einer eigenen
   PowerShell-Sitzung (Zertifikatsvariante; bei fester IP statt
   `-RequireTls`/`-TlsSenderCertificateName` die Option `-SenderIPAddresses`):

   ```powershell
   Connect-ExchangeOnline
   New-InboundConnector -Name "EXO SMTP Relay - Inbound" -ConnectorType OnPremises `
       -SenderDomains @("*") -RequireTls $true `
       -TlsSenderCertificateName "relay.example.com" -Enabled $true
   ```
4. **TLS-Zertifikat einrichten**, in Schritt 2 des Assistenten oder als PFX unter *Einstellungen*. Ohne lässt sich die Einrichtung nicht
   abschließen.
5. **Bestätigen**, dass der Connector steht (Haken in Schritt 4). Prüfen kann das Relay ihn ohne App nicht, das macht die Testmail in
   Schritt 6.

Auf dem Server liegt dann nur das TLS-Zertifikat des Relays — kein Schlüssel,
mit dem sich jemand bei Microsoft 365 anmelden könnte.

## Installation

### Welche Fassung? Stabil oder Vorabversion

Alle Fassungen findest du auf der Release-Seite
**<https://github.com/azitc-ac/exo-smtp-relay/releases>**.

- **Stabile Fassung** — Tag ohne Zusatz, z. B. `v0.7.0`. GitHub zeigt sie mit dem
  Etikett **Latest**, auch rechts in der Seitenleiste des Repositorys.
- **Vorabversion** — Tag mit `-beta`, z. B. `v0.7.1-beta.1`, auf der Release-Seite als
  **Pre-release** markiert. Das ist der neueste Stand, aber noch nicht als stabil
  freigegeben. GitHub zeigt Vorabversionen **nie** als „Latest“: Steht in der Seitenleiste
  eine ältere Nummer als oben auf der Release-Seite, ist das kein Fehler — die neueren
  Einträge sind Vorabversionen. Du findest sie in der Liste unter *Releases*.

Welchen Kanal das installierte Relay später selbst verfolgt, stellst du unter
*Update & Backup → Aktualisierung* ein (Stabil oder Beta, siehe [Betrieb](#betrieb)).

Jedes Release enthält:

| Datei | Für |
|---|---|
| `exo-smtp-relay-<version>-windows.zip` | Windows-Dienst |
| `exo-smtp-relay-<version>-windows-offline.zip` | Windows-Dienst auf einem Server ohne Internet |
| `SHA256SUMS`, `SHA256SUMS.sig` | Prüfsummen aller Pakete und ihre Signatur |
| `docker-compose.yml`, `COMPOSE-DIGEST`, `COMPOSE-DIGEST.sig` | Compose-Datei dieser Fassung, für das Docker-Update per Knopf |
| `IMAGE-DIGESTS`, `IMAGE-DIGESTS.sig` | Prüfsummen der Docker-Abbilder und ihre Signatur |

Für Docker gibt es das Abbild `ghcr.io/azitc-ac/exo-smtp-relay` (siehe unten); es steht nicht
in `SHA256SUMS`.

### Windows-Dienst

Öffne auf dem Server PowerShell **als Administrator** und leg einen Ordner an. Alle Schritte laufen in diesem Fenster:

```powershell
mkdir C:\Install\relay; cd C:\Install\relay
```

1. **Herunterladen.** Lade von der
   [Release-Seite](https://github.com/azitc-ac/exo-smtp-relay/releases) die Datei
   `exo-smtp-relay-<version>-windows.zip` und `SHA256SUMS` in diesen Ordner — oder ohne Browser
   in PowerShell:

   ```powershell
   $V = '<version>'      # z. B. 0.7.0
   $B = "https://github.com/azitc-ac/exo-smtp-relay/releases/download/v$V"
   $ProgressPreference = 'SilentlyContinue'   # sonst lädt PowerShell 5.1 sehr langsam
   [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 'Tls12'
   Invoke-WebRequest "$B/exo-smtp-relay-$V-windows.zip" -OutFile "exo-smtp-relay-$V-windows.zip" -UseBasicParsing
   Invoke-WebRequest "$B/SHA256SUMS" -OutFile SHA256SUMS -UseBasicParsing
   ```

   In den folgenden Schritten steht `<version>` für dieselbe Fassung (mit `$V` von oben:
   `exo-smtp-relay-$V-windows.zip`).
2. **Prüfsumme prüfen.** In PowerShell in diesem Ordner:

   ```powershell
   (Get-FileHash .\exo-smtp-relay-<version>-windows.zip -Algorithm SHA256).Hash
   Select-String -Path .\SHA256SUMS -Pattern 'windows.zip'
   ```

   Der erste Wert muss mit der Zeichenfolge vor `exo-smtp-relay-<version>-windows.zip` in
   `SHA256SUMS` übereinstimmen (Groß-/Kleinschreibung spielt keine Rolle). Weicht er ab,
   installiere nicht und lade neu.
3. **Internet-Markierung entfernen — vor dem Entpacken:**

   ```powershell
   Unblock-File .\exo-smtp-relay-<version>-windows.zip
   ```

   Windows markiert Dateien aus dem Browser als „aus dem Internet“, und beim Entpacken erben
   alle Skripte diese Markierung. `install.ps1` ist nicht signiert; unter der
   Ausführungsrichtlinie *RemoteSigned* verweigert PowerShell dann den Start.
4. **Entpacken** und in den Unterordner wechseln — das ZIP enthält einen Ordner
   `exo-smtp-relay-<version>`:

   ```powershell
   Expand-Archive .\exo-smtp-relay-<version>-windows.zip -DestinationPath .
   cd .\exo-smtp-relay-<version>
   ```

5. **Installieren.** Im selben Fenster:

   ```powershell
   .\windows\install.ps1
   ```

   Meldet PowerShell trotzdem, dass das Ausführen von Skripten deaktiviert ist (auf Windows
   10/11 ist die Vorgabe *Restricted*), erlaube es nur für dieses Fenster und starte erneut:
   `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`.

Danach öffnest du die Weboberfläche — auf dem Server über den Startmenü-Eintrag **EXO SMTP Relay**,
**von deinem Arbeitsplatz aus unter `http://<Servername>:8443`** (voller DNS-Name, z. B.
`http://relay01.firma.local:8443`; der Installer zeigt die Adresse am Ende an und öffnet den Port in
der Windows-Firewall) — und meldest dich mit `admin` / `admin` an; weiter geht es mit der
[Einrichtung](#einrichtung--wenige-klicks). Fürs Zertifikat empfiehlt der Assistent Let's Encrypt
mit einem Namen in deiner öffentlichen Domain; das Zertifikat einer internen CA ist die 2. Wahl (Begründung in
Schritt 2 der Einrichtung).

**Parameter von `install.ps1`** (alle optional):

| Parameter | Wirkung |
|---|---|
| `-WebPort <Port>` | Port der Weboberfläche, Vorgabe 8443; bei einem Upgrade ohne Angabe bleibt der bisherige |
| `-InstallDir <Pfad>` | Zielverzeichnis, Vorgabe `C:\ProgramData\exo-smtp-relay` |
| `-PythonExe <Pfad>` | ein bestimmtes `python.exe` (3.11 bis 3.13) statt der Suche |
| `-SkipFirewall` | keine Firewall-Regeln anlegen |
| `-SmtpPort`, `-SubmissionPort` | Ports für die Einlieferung (Vorgabe 25 und 587; bei einem Upgrade bleiben die bisherigen). Der Installer prüft vorab alle Ports samt Web-Port und nennt den belegenden Prozess; bei Belegung fragt er nach einem Ausweichport (trag ihn am Gerät ein; Geräte, die nur Port 25 können, brauchen eine vorgeschaltete Weiche). Mit `-Unattended` bricht er stattdessen ab. Der Ausweichport gilt in Dienst-Umgebung und Firewall-Regel |
| `-SkipExoModule` | ExchangeOnlineManagement nicht installieren oder prüfen |
| `-Unattended` | keine Rückfragen (für Skripte und Fernausführung): Fehlt Python 3.11–3.13 oder das Modul ExchangeOnlineManagement, lädt und installiert der Installer beides **ohne Nachfrage** (geprüft wie unten beschrieben). Ohne Modul: zusätzlich `-SkipExoModule` |

Das Skript:
- **Prüft Python 3.11 bis 3.13** (dafür hat `requirements.lock` Wheels; `py -3.13`, `-3.12`, `-3.11` vor `py -3`, das sonst die höchste Fassung nimmt) — falls keine passende vorhanden ist, lädt es Python 3.12.10 von der fest eingetragenen python.org-Adresse und installiert es **nur**, wenn SHA256 und Authenticode-Signatur („Python Software Foundation“) stimmen, sonst Abbruch
- Kopiert die Anwendung nach `C:\ProgramData\exo-smtp-relay`
- Legt eine Python venv an und installiert die Abhängigkeiten **nur mit Prüfsummen** (`pip --require-hashes --only-binary :all:` aus `requirements.lock`; keine pip-Selbstaktualisierung aus dem Netz)
- Registriert den Dienst **ExoSmtpRelay** mit Autostart
- Legt einen Startmenü-Eintrag **EXO SMTP Relay** an, der die Weboberfläche öffnet (`http://localhost:8443`, mit Zertifikat `https://<Hostname>:8443` — der Dienst führt ihn bei jedem Start nach; anderer Port: `.\windows\install.ps1 -WebPort <Port>`, der Installer warnt, wenn er belegt ist). Ein erneuter Aufruf (Upgrade) ohne `-WebPort` behält den bisherigen Port; eigene Einträge in der Dienst-Umgebung (Registry, z. B. `WEBUI_PASSWORD`) bleiben erhalten
- Öffnet die Windows-Firewall eingehend für Port 25 (Geräte), Port 587 (Sende-Identitäten, ab Werk ausgeschaltet) und den Web-Port, in allen Netzwerkprofilen
- Bietet die Installation des PowerShell-Moduls **ExchangeOnlineManagement** an (optional, aber für den Einrichtungsassistenten nötig): Fassung 3.10.1 als nupkg von der fest eingetragenen PowerShell-Gallery-Adresse, geprüft auf SHA256 und die Microsoft-Signatur jeder Skriptdatei — kein `Install-Module`

Der Installer läuft unter **Windows PowerShell 5.1** und PowerShell 7. Für Skripte und Fernausführung gibt es `-Unattended` (keine Rückfragen; fehlendes Python und Modul werden dann installiert, siehe Tabelle).

**Upgrade mit Rücknahme:** Vorab prüft der Installer, ob sich jeder Teil verschieben lässt (ist z. B. `windows\` durch ein offenes Programm gesperrt, bricht er ab, ohne etwas zu verschieben). Dann wandert die installierte Fassung nach `.install-alt\`. Nach dem Start wartet er bis 60 s, bis `/health` die neue Fassung meldet. Scheitert danach ein Schritt (pip, Dienstregistrierung, Start …), holt der Installer sie zurück (nach dem, was tatsächlich in `.install-alt\` liegt), setzt die Abhängigkeiten auf ihre Lock-Datei, den Web-Port in Dienst-Umgebung und Firewall auf den bisherigen zurück und startet den Dienst wieder, wenn er vorher lief; Exit-Code ungleich 0 und „ABBRUCH im Schritt …“. Rechte auf `data\`, die sich nicht setzen lassen, und ein fehlendes ExchangeOnlineManagement sind nur WARNUNGEN.

**Deinstallation:** `.\windows\uninstall.ps1`

#### Offline-Installation (Server ohne Internet)

Jedes Release hat zusätzlich `exo-smtp-relay-<version>-windows-offline.zip` (Windows x64, rund
90 MB, steht in `SHA256SUMS` und ist wie die anderen signiert). Es enthält die Anwendung und unter
`offline\`:

| Teil | Inhalt | Prüfung |
|---|---|---|
| `python\` | Python-Installer 3.12.10 (amd64) der PSF | SHA256 + Authenticode, fest in `install.ps1` |
| `wheels\` | alle Pakete aus `requirements.lock` für win_amd64 und Python 3.11–3.13 | SHA256 aus der Lock-Datei (`pip --require-hashes`) |
| `module\` | ExchangeOnlineManagement 3.10.1 (nupkg, unverändert) | SHA256 + Microsoft-Signatur der Skripte |
| `inhalt.json` | Fassungen, Dateien, Prüfsummen | — |

Installation wie oben in den Schritten 1 bis 5, nur mit `exo-smtp-relay-<version>-windows-offline.zip`
statt des normalen Pakets (Prüfsumme, `Unblock-File`, Entpacken, `.\windows\install.ps1`).
Der Installer erkennt den Inhalt selbst, meldet **„Offline-Installation“**, lädt nichts herunter
(der Download-Weg verweigert dann) und installiert mit `pip --no-index` aus `offline\wheels`.
Gefunden wird ein vorhandenes Python 3.11–3.13; sonst installiert er das mitgelieferte. Python
kommt als **voller Installer, nicht als Embeddable-Distribution**: Die hat kein venv/ensurepip und
eine feste `._pth`-Datei, der Dienst läuft aber in einer venv über `pythonservice.exe`.

Die Installation behält `offline\wheels` und `inhalt.json` (nicht Installer und Modul). Daran
erkennt der Updater sie: Er lädt beim Einspielen das **Offline-Paket** statt des normalen und
installiert dessen Wheels ohne PyPI — Lebenszeichen, Rückfall und `data\` wie gehabt. Die
Oberfläche zeigt unter *Update & Backup → Betriebsart*, welches Paket geladen wird. Wechsel in
die andere Richtung: `install.ps1` aus dem normalen Paket entfernt `offline\` wieder.

**Bleibt online:** Exchange Online selbst (Postfachabfrage, Connector, Anmeldung) — ein Dienst von
Microsoft, ohne den das Relay nicht zustellt. Und der Updater holt das Release von GitHub; ganz
ohne Netz aktualisierst du, indem du `install.ps1` aus dem neuen Offline-Paket ausführst.

**Hinweis:** Ist Port 25 bereits belegt (IIS-SMTP, Virenscanner, anderer Mail-Relay), nennt dir
der Installer den Prozess und fragt nach einem Ausweichport. Ohne Eingabe bricht er ab.

### Umstieg von systemd auf Docker

Die Betriebsart „Linux (systemd)“ gibt es ab Version 0.3.20-beta nicht mehr; die letzte Fassung dafür ist 0.3.18-beta.
Wer sie noch betreibt, steigt auf Docker um.
Beim Umstieg ziehen deine Einstellungen, Zertifikate, Schlüssel und Zustimmungsbelege mit: Alles liegt
in `data/`, und dieser Ordner wird in die Docker-Installation kopiert. Zwischen Schritt 2 und Schritt 4
können Geräte keine Mail einliefern; plane dafür ein kurzes Zeitfenster ein.

1. **Docker-Installation vorbereiten**, ohne sie zu starten: das Abbild von `ghcr.io` verwenden, wie
   unter [Docker](#docker-linux-raspberry-pi) beschrieben (den Ordner mit `git clone --branch v<version> …` holen, dann die beiden
   Zeilen `RELAY_IMAGE=…` und `MTA_IMAGE=…` in die Datei `.env` neben `docker-compose.yml`).
2. **Den alten Dienst anhalten.** Er gibt Port 25 und den Webport frei:

   ```bash
   sudo systemctl disable --now exo-smtp-relay exo-smtp-relay-update.path
   ```

3. **Die Daten kopieren**, mit ihren Rechten (`-a`). `/opt/exo-smtp-relay/data` ist der Datenordner
   der systemd-Installation:

   ```bash
   sudo cp -a /opt/exo-smtp-relay/data/. exo-smtp-relay/data/
   ```

   Das Verzeichnis für die Postfix-Warteschlange (`mta-spool`) legt Docker selbst an; es wird nicht
   kopiert.
4. **Starten:**

   ```bash
   cd exo-smtp-relay
   docker compose pull && docker compose up -d
   ```

5. **Prüfen:** Unter Docker läuft die Weboberfläche auf Port **8443** statt 8080
   (`http://<host>:8443`, mit Zertifikat `https://<Hostname>:8443`); Geräte liefern wie bisher an
   Port 25. Stimmen die Anmeldung und deine Einstellungen, ist der Umstieg gelungen.
6. **Update per Knopf einrichten** (einmal, auf dem Host): `sudo linux/docker-update/install.sh`,
   siehe [Update per Knopf](#update-per-knopf-fertiges-abbild).
7. **Aufräumen**, wenn alles läuft:
   `sudo rm /etc/systemd/system/exo-smtp-relay*.service /etc/systemd/system/exo-smtp-relay-update.path && sudo systemctl daemon-reload`.
   Den Ordner `/opt/exo-smtp-relay` hebst du am besten noch eine Weile als Sicherung auf.

Neu unter Docker: der Direktversand über einen eigenen Postfix.

### Docker (Linux, Raspberry Pi)

Für Docker gibt es keine Datei zum Prüfen: Entweder baust du das Abbild aus dem Quellcode eines
Release-Tags, oder du nimmst das fertige Abbild von `ghcr.io` (amd64 und arm64).

Auf dem Rechner brauchst du Docker mit Compose ab 2.24, `git` und `ss` (Paket iproute2), für das Update per Knopf dazu
`python3` und `openssl` ab 3.

**Selbst bauen** aus einem bestimmten Release (`<version>` wie auf der Release-Seite):

```bash
git clone --branch v<version> https://github.com/azitc-ac/exo-smtp-relay.git && cd exo-smtp-relay
linux/docker-installieren.sh   # prüft Ports, fragt bei Belegung nach Ausweichports, startet
# oder von Hand: docker compose up -d --build
```

**Selbst gebaut aktualisieren:** im vorhandenen Ordner bleiben, nicht neu klonen. Die Daten liegen
in `./data` in diesem Ordner und bleiben erhalten:

```bash
cd exo-smtp-relay
git fetch --tags && git checkout v<version>
docker compose up -d --build
```

**Ports schon belegt** (Port 25, 80, 587 oder 8443 nutzt auf dem Rechner schon ein anderer Dienst): `linux/docker-installieren.sh`
erkennt das und schreibt die Datei selbst. Von Hand: Lege neben `docker-compose.yml` eine `docker-compose.override.yml` an. Sie bleibt beim Aktualisieren
unberührt. `!override` ersetzt die Liste, statt sie zu ergänzen (Docker Compose ab 2.24):

```yaml
services:
  exo-smtp-relay:
    ports: !override
      - "2525:25"     # Geräte liefern dann an Port 2525
      - "8450:8080"   # Weboberfläche unter http://<host>:8450
      - "587:587"     # nur für Sende-Identitäten, sonst weglassen
      - "80:80"       # nur für Let's Encrypt über HTTP-01, sonst weglassen
```

Beim Wechsel auf HTTPS bleibt die Oberfläche auf dem Port, über den du sie aufrufst.

**Eigene Änderungen gehören in die `docker-compose.override.yml`, nie in die `docker-compose.yml`.** Das Docker-Update
per Knopf bringt die `docker-compose.yml` der neuen Fassung mit und ersetzt die Datei im Ordner. Weicht deine Datei
von der ausgelieferten ab, bleibt die alte als `docker-compose.yml.vor-<Version>` liegen, und die Seite „Aktualisierung“
zeigt den Unterschied. Die Override-Datei fasst das Update nie an. Der Update-Dienst muss dafür einmal neu eingerichtet
sein (`sudo linux/docker-update/install.sh` aus dem Ordner der neuen Fassung, siehe unten). Gelingt das Übernehmen nicht,
bleibt die Datei, und die Seite „Aktualisierung“ weist darauf hin.

Die Basisdatei veröffentlicht auch Port 587 (Sende-Identitäten, ab Werk ausgeschaltet). Belegt auf dem Host schon ein anderer
Dienst diesen Port, setze die Ports in der Override-Datei mit `!override` ohne `587:587`, sonst startet das Relay nicht.

**Fertiges Abbild** von `ghcr.io` (amd64 und arm64) statt Selbstbau. Den Ordner mit `docker-compose.yml` und den Skripten
holst du auch hier mit `git clone --branch v<version> https://github.com/azitc-ac/exo-smtp-relay.git`; gebaut wird dann
nichts. Neben `docker-compose.yml` in die Datei `.env` schreiben (Kanal `stable` oder `beta`):

```bash
RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay:stable
MTA_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay-mta:stable
```

dann `linux/docker-installieren.sh`: Es prüft die Ports und fragt bei Belegung nach Ausweichports. Von Hand geht es mit `docker compose pull && docker compose up -d`. Von Hand aktualisieren geht danach genauso
(`docker compose pull && docker compose up -d`); bequemer per Knopf, siehe unten.

#### Umstieg vom Selbstbau auf das fertige Abbild

Einmalig, im vorhandenen Ordner. `data/` und eine `docker-compose.override.yml` bleiben unverändert,
die Einstellungen ebenso:

```bash
cd exo-smtp-relay
git fetch --tags && git checkout v<version>          # Fassung mit Docker-Update, z. B. die neueste
echo "RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay:beta" >> .env      # oder :stable
echo "MTA_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay-mta:beta" >> .env
docker compose pull && docker compose up -d
sudo linux/docker-update/install.sh                   # Update per Knopf einrichten
```

Zurück zum Selbstbau: die beiden Zeilen aus `.env` entfernen, dann `docker compose up -d --build`.

#### Update per Knopf (fertiges Abbild)

Unter Update & Backup → Aktualisierung → „Jetzt aktualisieren“ aktualisiert sich das Relay dann selbst. Den Tausch macht ein
kleiner Dienst auf dem Host, denn ein Container kann sich nicht selbst ersetzen. Einrichten, einmal,
im Ordner mit `docker-compose.yml` (braucht `python3` und `openssl` ab Fassung 3 auf dem Host,
also etwa Debian 12 oder Ubuntu 22.04):

```bash
sudo linux/docker-update/install.sh
```

Was der Dienst (`exo-smtp-relay-docker-update.service`) tut:

- Er wartet auf den Auftrag der Oberfläche in `data/` und gibt dort alle 60 Sekunden ein
  Lebenszeichen. Ohne Lebenszeichen zeigt die Seite statt des Knopfs den Befehl von Hand.
- Er holt die neue Fassung **nur nach dem Digest**, den das Release in `IMAGE-DIGESTS` nennt. Diese
  Datei ist mit demselben Schlüssel signiert wie die Pakete. Der Dienst prüft sie selbst auf dem Host und
  verlässt sich nicht auf den Container. Ohne gültige Signatur holt er nichts.
- Der Dienst kommt nicht mit dem Abbild. Zeigt die Seite „Update-Dienst veraltet“, erneuere ihn einmal:
  im Ordner mit `docker-compose.yml` erst
  `git fetch --tags && git checkout v<version> -- linux app/os_inventar_host.py` (die laufende Fassung), dann
  `sudo linux/docker-update/install.sh`. Die `docker-compose.yml` bleibt dabei unberührt.
- Er schreibt den Digest nach `RELAY_IMAGE` und `MTA_IMAGE` in `.env` (die übrigen Zeilen bleiben),
  startet neu und wartet, bis der Container gesund ist und die neue Fassung meldet. Sonst stellt er
  die vorigen Werte wieder her und startet die vorige Fassung.
- Er spielt nie eine ältere Fassung ein. Zurück geht es nur von Hand: in `.env` die gewünschte
  Fassung eintragen (`…:<version>`), dann `docker compose pull && docker compose up -d`.
- Er läuft als root (Zugriff auf Docker ist ohnehin root-gleich), von systemd auf den Ordner des
  Relays eingesperrt. Entfernen:
  `sudo systemctl disable --now exo-smtp-relay-docker-update && sudo rm /etc/systemd/system/exo-smtp-relay-docker-update.service`.

Die Weboberfläche erreichst du unter `http://<host>:8443` — bis ein Zertifikat da ist über HTTP,
danach unter `https://<Hostname>:8443` (im Container lauscht sie auf 8080, `docker-compose.yml`
bildet sie auf 8443 ab),
Anmeldung `admin` / `admin`. Mit diesem Auslieferungs-Passwort ist nur Schritt 1
der Einrichtung erreichbar, bis du ein eigenes gesetzt hast. Port 25 ist im
Container freigegeben; das Abbild enthält PowerShell 7 und das
ExchangeOnlineManagement-Modul.

**Daten und Rechte:** Alles Veränderliche liegt in `./data` neben der
`docker-compose.yml` (Bind-Mount nach `/app/data`). Du musst das Verzeichnis
nicht anlegen: Fehlt es, legt Docker es als root an, und der Container setzt
beim Start den Besitz auf `appuser` (uid 1000), bevor er den Dienst als
`appuser` startet (`docker-entrypoint.sh`). Der Dienst läuft nie als root.
Liegt `./data` auf einem Speicher, auf dem root nicht umschreiben darf (z. B.
NFS mit `root_squash`), setze den Besitz selbst: `sudo chown -R 1000:1000 data`.

**Schlüssel der Anmeldung (Port 587 mit OAuth):** Die gespeicherte Anmeldung liegt verschlüsselt in
`./data/geheim`, ihr Schlüssel getrennt davon in `./schluessel` (Bind-Mount nach `/app/schluessel`). Beides ist
nicht im Backup. Hat deine `docker-compose.yml` die Zeile `- ./schluessel:/app/schluessel` unter `volumes:` des
Dienstes `exo-smtp-relay` noch nicht, trage sie ein und starte neu; bis dahin liegt der Schlüssel notgedrungen neben
dem Bestand, und die Oberfläche weist darauf hin.

**Direktversand, Mail-Routing und DKIM (nur Docker, Vorschau):** Diese Funktionen sind neu und können sich in kommenden
Fassungen noch ändern; die Oberfläche kennzeichnet sie mit *Vorschau*. Prüfe sie vor dem Einsatz mit
eigenen Testmails. Ab Werk ist der
Direktversand aus, und alle Post geht wie bisher über Exchange Online.
Post an Empfänger außerhalb deines Tenants kann das
Relay über den mitgelieferten Postfix-Container selbst zustellen (Einstellungen → Erweitert → Direktversand).
Schritt für Schritt: [Leitfaden Direktversand einrichten und prüfen](docs/leitfaeden/direktversand.md).

Zustellung an Exchange über Port 587 mit OAuth: [Leitfaden Zustellung an Exchange über Port 587 mit OAuth einrichten und prüfen](docs/leitfaeden/rueckweg-587-oauth.md).

Geräte mit eigenem Login am Port 587: [Leitfaden Sende-Identitäten einrichten und prüfen](docs/leitfaeden/sende-identitaeten.md).
Port 587 gibt es nur mit TLS-Zertifikat (jede Instanz hat eines; die Einrichtung ist erst damit fertig). Je Identität lässt sich „TLS erforderlich“ abwählen, damit sich ein altes Gerät ohne TLS anmelden kann. Das Passwort geht dann unverschlüsselt über das Netz.

Exchange Online sendet über das Relay (eingefroren, Einrichtung nur von Hand): [Leitfaden Exchange Online als Absender einrichten und prüfen](docs/leitfaeden/exo-als-absender.md).
Die öffentliche Ausgangsadresse dort ermittelt „Erkennen“: Das Relay meldet sich per EHLO bei
großen Mailanbietern (ohne Mail zu senden) und liest aus deren Antwort die Adresse, die Empfänger
sehen. Ist Port 25 ausgehend gesperrt, fragt es ersatzweise einen Webdienst und sagt das dazu. Der
Wert landet nur als Vorschlag im Feld, übernommen wird er erst mit „Speichern“, denn hinter NAT
entscheidest du, welche Adresse gilt. Täglich und bei „Port 25 prüfen“ misst das Relay nach;
weicht die gespeicherte Adresse ab, warnen Direktversand und Mail-Routing, weil SPF und PTR dann
nicht passen.
Welche Post diesen Weg nimmt, legst du unter Einstellungen → Erweitert → Mail-Routing fest: externe Empfänger
selbst zustellen (Vorgabe) oder über Exchange Online, dazu Ausnahmen je Empfängerdomäne. Post an
die eigenen Domänen des Tenants geht immer über Exchange Online.
Damit Empfänger sie annehmen, signiert es jede Mail per DKIM mit dem Schlüssel der Domäne im
`From:`-Kopf. Unter Einstellungen → Erweitert → DKIM fügst du die Domäne hinzu; das Relay erzeugt
den Schlüssel (abgelegt in `data/dkim/`, nur für den Dienst lesbar) und zeigt den TXT-Eintrag
`<selektor>._domainkey.<domäne>`. Den veröffentlichst du beim DNS-Anbieter und prüfst ihn dann mit
„DNS prüfen“. Ohne Schlüssel geht Post dieser Domäne unsigniert hinaus. Unter Windows
gibt es weder Direktversand noch DKIM.
Geht eine Mail an interne und externe Empfänger, übergibt das Relay zuerst den externen Teil an
Postfix, dann den internen an Exchange Online. Ist Exchange Online in dem Moment nicht erreichbar,
antwortet es dem Gerät `451` (bitte wiederholen); die Wiederholung geht nur noch an die internen
Empfänger, die externen bekommen die Mail nicht doppelt, auch wenn der Relay-Dienst zwischendurch
neu startet (das Relay merkt sich solche Teilzustellungen 24 Stunden in `data/`).

---

## Einrichtung — wenige Klicks

Nach der Anmeldung führt dich die Startseite zum **Einrichtungsassistenten**
(`/einrichtung`), bis du ihn abgeschlossen hast. Sechs Schritte, jeder mit
sichtbarem Zustand:

1. **Adminzugang sichern** — dein eigenes Passwort (zweimal eingeben). Vergessen? Auf dem Server
   in `data/settings.json` die Zeile `ADMIN_PASSWORD_HASH` löschen und den Dienst neu starten —
   dann gilt wieder `admin` / `admin`, und die Oberfläche verlangt ein neues Passwort.
2. **Hostname** — der Name des Relays; vorher im **internen DNS** auf die Adresse des Servers
   eintragen, der Assistent prüft das. Danach das TLS-Zertifikat:
   - **Empfohlen: Let's Encrypt.** Der Name muss in deiner öffentlichen Domäne liegen (z. B. `relay.example.com`).
     Über DNS-01 genügt die öffentliche DNS-Zone für den TXT-Record, ein öffentlicher A-Record ist nicht
     nötig; nur HTTP-01 braucht einen öffentlichen A-Record und Port 80 von außen.
     Exchange Online erkennt das Relay dann am Zertifikat — ohne feste öffentliche IP — und Browser
     zeigen keine Warnung.
   - **2. Wahl: Zertifikat der internen CA (PFX hochladen).** Nur wenn kein öffentlicher DNS-Name
     möglich ist (interne Namen wie `relay.firma.local`): Exchange Online erkennt das Relay dann nicht
     am Zertifikat, sondern an einer **festen öffentlichen IP** (Schritt 4). Welche öffentliche IP der
     Server hat, zeigt z. B. `https://ifconfig.me`, auf dem Server geöffnet; sie muss fest sein.
     Browser und prüfende Geräte müssen die CA kennen (z. B. per Gruppenrichtlinie verteilen). Bis
     dahin warnt der Browser; der Assistent zeigt den SHA-256-Fingerabdruck — stimmt er mit dem im
     Browser angezeigten überein, kannst du für die Einrichtung fortfahren. Ein gekauftes Zertifikat
     einer öffentlichen CA lädst du ebenso hoch; es wirkt wie Let's Encrypt.

   Mit dem ersten Zertifikat startet das Relay von selbst neu (etwa eine Minute; die Seite zeigt
   solange einen Hinweis), und der Browser wechselt auf `https://<Hostname>:<Port>`. Dort meldest du dich
   einmal neu an — die Anmeldung gilt nur für die bisherige Adresse. Die alte `http://`-Adresse am selben
   Port leitet danach dorthin weiter.
3. **Entra-Login** — melde dich einmal mit einem Konto an, das Globaler Administrator ist. Microsoft fragt beim ersten
   Mal für dich nach `Application.ReadWrite.All`, `AppRoleAssignment.ReadWrite.All`,
   `Directory.Read.All` und `RoleManagement.ReadWrite.Directory`; der Assistent zeigt vor dem
   Klick, wozu jedes dient. Das Token bleibt befristet im Arbeitsspeicher. Im
   Hintergrund legt der Dienst die App-Registrierung an (nur
   `Exchange.ManageAsApp`, kein Geheimnis), erteilt die Zustimmung, weist die
   Rolle Exchange-Administrator zu (nur bis der Connector steht, siehe
   *Rechte der App*), erzeugt das Auth-Zertifikat und lädt es
   hoch, erkennt Tenant und Smarthost und holt die Postfachliste. Der Login läuft
   über Microsofts Graph-CLI-App (Copy-Paste der Adresse); dabei erkennt der
   Dienst seine kleine Login-App (Public Client) oder legt sie an.
4. **Inbound-Connector** — Zertifikat- oder IP-Variante. Den Connector legt der Assistent selbst an,
   per Klick (intern über PowerShell); du tippst nichts.
5. **Geräte** — [stell das Gerät ein](#das-gerät-einstellen), starte den Lernmodus und löse an jedem Gerät eine
   Testmail aus, oder trag die Geräte von Hand ein.
6. **Abschluss** — eine **Testmail** prüft den ganzen Weg bis Exchange Online. Sie wird mit den Regeln
   eines freigegebenen Geräts geprüft. Ein frisch angelegter Connector greift in Exchange oft erst nach einigen
   Minuten: Scheitert die erste Testmail, warte kurz und sende noch einmal. Noch kein echtes Gerät? Dann trag in Schritt 5 von Hand die
   Adresse `192.0.2.10` ein (für Beispiele reserviert, kein Gerät sendet von dort) und lösch den
   Eintrag nach dem Test wieder. Danach führt dich die Startseite zur Übersicht.

Alles, was der Assistent setzt, änderst du später unter *Einstellungen*. Ohne
Entra-Login geht es auch: App-ID, Tenant und Zertifikat von Hand, oder ganz ohne
App-Registrierung mit Adressen von Hand.

---

## Let's Encrypt (HTTP-01 und DNS-01)

*Einstellungen → Allgemein → TLS-Zertifikat → Let's Encrypt.* Die **Methode** (`LE_METHODE`) gilt für
Ausstellen UND automatische Erneuerung (`LE_AUTO_RENEW`, `LE_RENEW_DAYS` Tage vor Ablauf):

- **HTTP-01** (`http01`): certbot, Port 80 nur während des Laufs offen.
  Nur ein Name, keine Wildcards. Unter Windows gibt es certbot nicht.
- **DNS-01** (`dns01`, Vorgabe bei neuen Installationen; ältere unter Linux behalten HTTP-01): Let's Encrypt prüft einen TXT-Record
  `_acme-challenge.<name>`. Kein offener Port nötig.
  - **Mit DNS-Provider** (`DNS01_PROVIDER`): Das Relay legt den TXT-Record über die API an,
    wartet, bis er auf **jedem autoritativen Nameserver** steht (höchstens `DNS01_WARTEN_S`
    Sekunden, Vorgabe 300), löst die Prüfung aus und entfernt **nur seinen eigenen Wert**
    wieder, auch wenn etwas scheitert. Andere TXT-Records unter demselben Namen (SPF,
    Domänen-Nachweise) bleiben. Erneuert wird genauso, ohne dein Zutun. Mehrere Namen
    (Komma) und Wildcards (`*.example.com`) gehen nur hier.
  - **Ohne Provider** (von Hand): Das Relay zeigt den TXT-Record, du setzt ihn, dann
    „Record ist gesetzt“. Die Erneuerung musst du wiederholen; ein Band erinnert.

**IONOS** (`ionos`, erprobt):

1. Im IONOS Developer Portal (`developer.hosting.ionos.de`) anmelden, *API Keys* →
   *Create New Key*, eine Bezeichnung vergeben.
2. **Öffentliches Präfix** und **Geheimnis** kopieren. IONOS zeigt das Geheimnis nur einmal.
3. Im Relay: Methode *DNS-01*, Provider *IONOS*, Präfix in `DNS01_IONOS_PREFIX`, Geheimnis in
   `DNS01_IONOS_SECRET`. *DNS-Provider testen* (liest nur die Zonen) → *Zertifikat über DNS-01
   ausstellen*; gespeichert wird beim Ausstellen von selbst. Mit *Testumgebung* zuerst gegen Let's Encrypt
   Staging üben (zählt nicht für den Connector).

Der Schlüssel gilt für alle Zonen des IONOS-Kontos. IONOS erlaubt 1200 API-Anfragen je
Stunde und Schlüssel.

**Azure DNS** (`azure`, erprobt am 03.12.2026; die Anmeldung `managed` ist noch ungeprüft):
`DNS01_AZURE_SUBSCRIPTION`, optional `DNS01_AZURE_RESOURCE_GROUP` und `DNS01_AZURE_ZONE`,
Anmeldung `DNS01_AZURE_AUTH` = `app` (`DNS01_AZURE_TENANT`, `DNS01_AZURE_CLIENT_ID`,
`DNS01_AZURE_CLIENT_SECRET`), `zertifikat` (App mit Zertifikat statt Geheimnis) oder `managed`
(verwaltete Identität einer Azure-VM). Die Identität braucht die Rolle *DNS-Zonenmitwirkender*
(*DNS Zone Contributor*), nur auf der Zone.
**Empfohlen: „Azure DNS einrichten“.** Ein Knopf unter Let's Encrypt: einmal bei Microsoft anmelden,
Zone wählen. Das Relay legt eine eigene App mit Zertifikat an (kein Geheimnis), gibt ihr die Rolle nur
auf dieser Zone, trägt die Felder ein (Anmeldung `zertifikat`) und testet. Das Zertifikat der App
erneuert es 30 Tage vor Ablauf selbst; die Oberfläche zeigt, bis wann es gilt. Nötig sind in Entra
„Anwendungsentwickler“ und auf der Zone „Besitzer“ oder „Administrator für Benutzerzugriff“. Der Ablauf
über den Knopf ist noch nicht gegen einen echten Tenant erprobt (die Einzelschritte schon).
**Alternative von Hand** (App-Registrierung, Geheimnis, Rolle; Portal oder Azure CLI, etwa
10 Minuten): [Azure DNS vorbereiten](docs/azure-dns.md).

**Geheimnisse** (`DNS01_IONOS_SECRET`, `DNS01_AZURE_CLIENT_SECRET`, der Schlüssel der Azure-DNS-App
in `DNS01_AZURE_ZERTIFIKAT`) liegen wie alle
Zugangsdaten in `data/settings.json` (600, unter Windows nur SYSTEM und Administratoren).
Die Oberfläche zeigt sie nur maskiert. In Protokoll, Status und Antworten erscheinen sie nie.

**Grenzen:** Die Sichtbarkeitsprüfung fragt die Nameserver direkt (UDP/TCP 53 nach außen).
Ist das gesperrt, wartet das Relay das Zeitlimit ab und versucht es trotzdem. Ein CNAME auf
`_acme-challenge` (Delegation an einen anderen DNS-Dienst) wird nicht verfolgt.

---

## Betrieb

Seiten: **Übersicht**, **Geräte**, **Einrichtung**, **Einstellungen**, **Update & Backup**, **Protokolle**.

- **Übersicht**: oben in einer Zeile, ob Post angenommen und zugestellt wird, mit dem Zeitpunkt der letzten
  Zustellung; darunter Hinweise, Zähler für den gewählten Zeitraum (letzte 24 Stunden, 7, 30 oder 90 Tage) und die letzten
  Einlieferungen.
- **Geräte**: je Gerät die Mails mit **TLS** bzw. im **Klartext**, an **interne** bzw. **externe** Empfänger und
  Abgelehntes im gewählten Zeitraum, dazu ein Vermerk, wenn es seit 90 Tagen nicht genutzt wurde. Hier sperrst, benennst
  und gibst du Geräte frei; abgewiesene Adressen siehst du mit Absender, Ziel und Grund — *Übernehmen* genügt für
  ein neues Gerät; Lernmodus; Sende-Identitäten.
- **Einstellungen**: Zustellung an Exchange, Tenant und App, Adressquelle, Connector,
  Zertifikate, Anmeldung, Betrieb.
- **Protokolle**: Live-Protokoll und Suche; jede Nachricht trägt eine
  `[mail:…]`-Trace-ID.
- **Daten**: alles liegt unter `data/` (Einstellungen, Geräteliste,
  Mail-Protokoll, Zertifikate) — Rechte 600/700; unter Windows nur SYSTEM und
  Administratoren.
- **Update & Backup → Backup**: das ganze `data/` (ohne Logs) als ZIP, optional mit Passwort
  verschlüsselt (`.relaybak`, AES-256). Ohne Passwort liegen Schlüssel und
  Zugangsdaten im Klartext im Archiv. Wiederherstellen mit Auswahl; für einen
  Umzug zuerst Schritt 1 der Einrichtung, dann das Backup wiederherstellen und
  „Jetzt neu starten“ klicken. Betriebszustände (Relay aus, keine Adressen, Zustellfehler) stehen
  als Band oben auf jeder Seite.

- **Update & Backup → Aktualisierung**: prüft über die GitHub-Releases-API, ob im gewählten
  Kanal (`stable` oder `beta`, Einstellung `UPDATE_KANAL`) eine neuere Fassung
  erschienen ist — von Hand oder planmäßig (`UPDATE_PRUEF_STUNDEN`, Vorgabe
  24; 0 = nie). Eine neue Fassung steht als Band auf jeder Seite. Eingespielt
  wird nur auf Knopfdruck und nur mit gültiger Signatur:
  - **Windows-Dienst**: Der Dienst-Wrapper lädt nichts selbst, sondern nimmt
    den Auftrag der Oberfläche an, prüft Prüfsumme und Ed25519-Signatur ein
    zweites Mal, hält den Prozess an, tauscht `app\`, `windows\` und die
    Begleitdateien, startet neu und rollt zurück, wenn die neue Fassung nicht
    stabil hochkommt. `data\` und `venv\` bleiben; die venv wird nur
    angepasst, wenn sich `requirements.lock` ändert. Installationen vor 0.2.40
    brauchen dafür einmal `windows\install.ps1` aus dem neuen Paket.
  - **Docker, fertiges Abbild**: per Knopf über den Update-Dienst auf dem Host (Docker →
    „Update per Knopf“), oder von Hand `docker compose pull && docker compose up -d`.
  - **Docker, Betriebssystem des Hosts**: Der Update-Dienst liest alle sechs Stunden Pakete, Kernel und
    Docker-Version, nur lesend. Die Seite „Aktualisierung“ vergleicht sie mit dem Vergleichsstand der Fassung
    (Debian 12 und 13, ARM und x86) und warnt bei ausstehendem Neustart, fehlenden automatischen
    Sicherheitsupdates, endender Unterstützung und voller Platte. Fehlen die Angaben, im Ordner mit der
    Compose-Datei den Update-Dienst einmal erneuern (Docker → „Update per Knopf“).
  - **Docker, selbst gebaut**: `git fetch --tags && git checkout v<version> && docker compose up -d --build`
    — `docker compose pull` holt hier nichts Neues. Für den Knopf einmal umsteigen (Docker →
    „Umstieg vom Selbstbau auf das fertige Abbild“).

Über die Umgebung setzt du nur Startwerte, danach gilt `settings.json`:
`DATA_DIR`, `SMTP_PORT`, `WEBUI_PORT`, `PWSH` (Pfad zur PowerShell),
`TENANT_DOMAIN`, `CLIENT_ID`, `EXO_SMARTHOST`, `WEBUI_USERNAME`, `WEBUI_PASSWORD`.

---

## Verhältnis zum EXO Signature Gateway

Die Regeln und die Geräteliste stammen aus dem Gateway und verhalten sich dort genauso; du
installierst das Relay aber für sich, ohne das Gateway. Was das Relay **nicht** hat:
Signaturen, S/MIME und die Hub-Anbindung. Brauchst du das, betreib das Gateway — dessen
Relay ist dasselbe.

---

## Für Entwickler und Herausgeber

Wie die Kopien aus dem Gateway aktuell bleiben, wie du lokal entwickelst und testest und wie ein
Release gebaut und signiert wird, steht in [docs/entwicklung.md](docs/entwicklung.md).

## Lizenz

Open Source unter der **Apache License 2.0** (`LICENSE.md`, Hinweise in `NOTICE`):
kostenlos, ohne Postfachgrenze, Ändern und Weitergeben erlaubt. Die Lizenz
umfasst keine Rechte am Produktnamen (Apache-2.0, Abschnitt 6).
