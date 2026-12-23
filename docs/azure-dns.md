# Azure DNS vorbereiten (Let's Encrypt über DNS-01)

Gilt für **EXO SMTP Relay** und **EXO Signature Gateway**. Beide richten Azure DNS per Knopf ein;
der Weg von Hand (Anmeldung `app` bzw. `managed`) bleibt möglich.

Bei IONOS genügt der API-Schlüssel. Bei Azure DNS braucht die Anwendung eine **eigene
App-Registrierung mit Schreibrecht nur auf die DNS-Zone**. Die Anwendung legt sie selbst an
(empfohlen), oder du legst sie im Portal von Hand an (etwa 10 Minuten).

## Empfohlen: selbst einrichten lassen

Auf **Azure DNS einrichten** klicken. Im EXO SMTP Relay steht der Knopf unter Let's Encrypt →
DNS-Provider „Azure DNS“, im EXO Signature Gateway unter Einrichtung → TLS-Zertifikat → DNS-01 →
Azure DNS.

1. Im Anmeldefenster anmelden und der Zustimmung zustimmen (Azure Service Management und Microsoft Graph, „Read and write applications“).
   Danach zeigt das Fenster eine Fehlerseite von `localhost`. Deren Adresse kopieren und in das Feld
   darunter einfügen. Es geht dann von selbst weiter.
2. **Zone wählen.** Vorgewählt ist die Zone, in der der Name im Zertifikat liegt.
3. Die Anwendung legt an:
   - eine eigene App-Registrierung `<Name der Anwendung> - AzureDNS`, im EXO SMTP Relay nach dessen
     Haupt-App benannt, z. B. `EXO SMTP Relay (relay.example.com) - AzureDNS`,
     mit einem **Zertifikat** als Anmeldedaten, kein Geheimnis. Den privaten Schlüssel erzeugt die
     Anwendung selbst; er verlässt sie nicht;
   - den Dienstprinzipal der App;
   - die Rolle „DNS-Zonenmitwirkender“ (*DNS Zone Contributor*) **nur auf der gewählten Zone**.
4. Sie trägt die Felder unten ein (Anmeldung `zertifikat`) und testet die Verbindung. Das dauert
   bis zu drei Minuten und läuft im Hintergrund weiter, auch wenn die Seite kurz die Verbindung
   verliert. Danach „Zertifikat über DNS-01 ausstellen“.

Das Zertifikat der App gilt ein Jahr. Die Anwendung erneuert es **30 Tage vor Ablauf selbst**
(Microsoft Graph `addKey`, mit dem bisherigen Schlüssel als Nachweis) und entfernt das alte am
Folgetag. Dafür braucht die App kein weiteres Recht, und du musst nichts im Kalender notieren. Ist das
Zertifikat einmal abgelaufen, geht es nur noch über eine neue Einrichtung.

**Die Zone liegt in einem anderen Tenant als dein Konto?** Im EXO SMTP Relay meldest du dich mit einem Konto des
Tenants an, in dem die Zone liegt. Im EXO Signature Gateway kannst du den Tenant angeben: Klappe vor dem Klick
„Die Zone liegt in einem anderen Tenant als dein Konto“ auf und trage dessen Tenant-ID oder Domäne ein. Ohne die
Angabe meldet Microsoft dich immer in deinem eigenen Tenant an, und die Zone ist dort nicht zu sehen. Findet das
Gateway keine passende Zone, klappt es das Feld selbst auf und schlägt die Tenants vor, die Azure zu deinem Konto
nennt. Für diesen Weg gilt:

- Dein Konto muss in dem Tenant Mitglied oder Gast sein und dort die Rechte unten haben.
- Bei der ersten Anmeldung fragt Microsoft nach der Zustimmung für „Microsoft Graph Command Line Tools“. Darf
  in dem Tenant nur ein Administrator zustimmen, meldet sich einmal ein Administrator dieses Tenants über
  denselben Knopf an.
- Die DNS-App entsteht im Tenant der Zone. Am Microsoft-365-Tenant, an den die Post geht, ändert sich nichts.

**Rechte, die du dafür brauchst:**

- in Microsoft Entra: App-Registrierungen anlegen („Anwendungsentwickler“ oder
  „Cloudanwendungsadministrator“);
- auf der Zone (oder ihrer Ressourcengruppe bzw. dem Abonnement): Rollen zuweisen („Besitzer“ oder
  „Administrator für Benutzerzugriff“).

Fehlt eines, nennt die Anwendung die fehlende Rolle. Richtest du erneut ein, verwendet die
Anwendung ihre bisherige App wieder (erkannt an der gespeicherten App-ID, nicht am Namen), gibt ihr
den aktuellen Namen und ein neues Zertifikat. Eine fremde App mit demselben Namen übernimmt sie
nicht, sondern bricht mit einem Hinweis ab.

Der Weg im Portal unten bleibt als **Alternative**, z. B. wenn du die App selbst anlegen willst oder
dein Konto die Rechte oben nicht hat.

## Was du am Ende einträgst

Beim Weg im Portal unter Let's Encrypt → DNS-Provider „Azure DNS“, in dieser Reihenfolge. Beim
Einrichten setzt die Anwendung diese Felder selbst.

| Feld | Woher |
|---|---|
| **Subscription-ID** | Portal → Abonnements (*Subscriptions*) → Abonnement-ID der DNS-Zone |
| **Ressourcengruppe** | Ressourcengruppe der DNS-Zone. Leer = die Anwendung sucht die Zone in allen Zonen der Subscription; das geht auch, wenn die App nur auf die Zone berechtigt ist. |
| **Zone** | z. B. `example.com`. Leer = aus dem Namen des Zertifikats ermittelt. |
| **Anmeldung** | `app` (beim Einrichten setzt die Anwendung `zertifikat`) |
| **Tenant-ID** | Der Tenant, in dem die **Azure-Subscription mit der DNS-Zone** und die App aus Schritt 2 liegen: Microsoft Entra ID → Übersicht (*Overview*) → Mandanten-ID (*Tenant ID*). Das kann ein anderer sein als der Microsoft-365-Tenant, an den die Post geht. |
| **Client-ID der App** | App-Registrierung → Übersicht → Anwendungs-ID (Client-ID) (*Application (client) ID*) |
| **Client-Geheimnis** | App-Registrierung → Zertifikate & Geheimnisse (*Certificates & secrets*). Wird **nur einmal** angezeigt. Nur bei Anmeldung `app`. |
| **Schlüssel und Zertifikat (PEM)** | Kein Eingabefeld. Nur bei Anmeldung `zertifikat`; setzt und erneuert die Einrichtung selbst. Angezeigt wird nur, bis wann es gilt. |

Darunter steht noch **Warten auf DNS (s)**. So lange wartet die Anwendung, bis der TXT-Record auf allen
autoritativen Nameservern steht. Die Vorgabe passt für Azure DNS, du musst nichts ändern.

## Schritte im Portal

1. **Zone prüfen.** Der Name im Zertifikat (z. B. `relay.example.com`) muss in einer **öffentlich
   aufgelösten** Azure-DNS-Zone liegen. Dafür trägt der Registrar die Namensserver der Zone ein, oder
   die Elternzone delegiert sie. Einen öffentlichen A-Record braucht DNS-01 nicht, nur die Zone für den
   TXT-Record.
2. **App registrieren.** Microsoft Entra ID → App-Registrierungen (*App registrations*) → Neue
   Registrierung (*New registration*):
   - Name z. B. `relay-dns`;
   - unterstützte Kontotypen: „Nur einzelner Mandant“ (*Accounts in this organizational directory only*);
   - keine Umleitungs-URI (*Redirect URI*), keine API-Berechtigungen.
3. **Geheimnis anlegen.** Zertifikate & Geheimnisse (*Certificates & secrets*) → Neuer geheimer
   Clientschlüssel (*New client secret*). Den **Wert** kopieren, nicht die ID.
   ⚠️ **Ablaufdatum notieren.** Läuft das Geheimnis ab, scheitert die nächste automatische Erneuerung
   des Zertifikats. Rechtzeitig vorher ein neues Geheimnis anlegen und eintragen.
4. **Recht nur auf die Zone.** DNS-Zone öffnen → Zugriffssteuerung (IAM) (*Access control (IAM)*) →
   Hinzufügen (*Add*) → Rollenzuweisung hinzufügen (*Add role assignment*):
   - Rolle „DNS-Zonenmitwirkender“ (*DNS Zone Contributor*); im Suchfeld findet man sie auch mit „DNS Zone“;
   - Registerkarte Mitglieder (*Members*) → Mitglieder auswählen (*Select members*) → die App aus Schritt 2.

   Die Rolle **nicht** auf dem Abonnement oder der Ressourcengruppe vergeben, nur auf der Zone.
5. **Eintragen.** Die Werte aus der Tabelle oben unter DNS-Provider
   „Azure DNS“ eintragen, dann „DNS-Provider testen“, dann „Zertifikat über DNS-01 ausstellen“.
   Gespeichert wird beim Ausstellen von selbst.

## Empfehlung: eigene Unterzone

Wer kein Schreibrecht auf die Hauptzone vergeben will, legt eine Unterzone an (z. B.
`mail.example.com`):
- aus der Hauptzone delegieren: NS-Eintrag `mail` mit den vier Namensservern der Unterzone;
- die Rolle aus Schritt 4 nur auf die Unterzone vergeben, also erst die Unterzone anlegen, dann die
  Rolle;
- als „Zone“ die Unterzone eintragen.

Der Name im Zertifikat lautet dann z. B. `relay.mail.example.com`.

**Namen mit Blick auf Exchange Online wählen.** Passt der Name im Zertifikat auf den
Zertifikats-Connector (Typ On-Premises, auch über eine Wildcard wie `*.example.com`) eines **anderen**
Tenants, kann Exchange Online die Post diesem Tenant zuordnen statt deinem. Gibt es in einem **anderen** Tenant (Tochterfirma, Migration,
Test-Tenant) schon einen Zertifikats-Connector für den Namensraum, in dem dein Name liegt, kann die
Post dort landen statt in deinem Tenant. Wähle in dem Fall einen Namen außerhalb dieses
Namensraums, oder sorge dafür, dass der dortige Connector keine Wildcard verwendet. Welcher
Connector gegriffen hat, zeigt im Message Trace das Empfangsereignis unter `InboundConnectorData`.

## Dasselbe per Azure CLI

Die Befehle sind für **Bash**: Azure Cloud Shell (Bash) im Portal, Linux oder macOS. In Windows
PowerShell laufen sie so nicht (Variablen, `$( … )`, Zeilenfortsetzung mit `\`). Unter Windows
deshalb die Cloud Shell im Portal nehmen (Symbol `>_` oben rechts, dort „Bash“ wählen).

Die Blöcke der Reihe nach ausführen:

```sh
SUB=<subscription-id>; RG=<ressourcengruppe>; ZONE=<zone>
```

Nur mit eigener Unterzone (Empfehlung oben), **vor** der Rolle: Unterzone anlegen, aus der Hauptzone
delegieren und danach `ZONE` auf die Unterzone setzen. Dann gilt die Rolle nur für die Unterzone, und
sie ist auch die „Zone“, die du einträgst.

```sh
az network dns zone create -g $RG -n mail.$ZONE
for ns in $(az network dns zone show -g $RG -n mail.$ZONE --query "nameServers[]" -o tsv); do
  az network dns record-set ns add-record -g $RG -z $ZONE -n mail -d $ns
done
ZONE=mail.$ZONE
```

App, Rolle auf `$ZONE` und Geheimnis:

```sh
APP=$(az ad app create --display-name relay-dns --sign-in-audience AzureADMyOrg --query appId -o tsv)
az ad sp create --id $APP
az role assignment create --assignee $APP --role "DNS Zone Contributor" \
  --scope /subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Network/dnszones/$ZONE
az ad app credential reset --id $APP --display-name relay --years 2 --query password -o tsv   # Client-Geheimnis
az account show --query tenantId -o tsv                                                       # Tenant-ID
echo $APP $ZONE                                                                                # Client-ID, Zone
```

## Auf einer Azure-VM ohne Geheimnis (ungeprüft)

⚠️ Dieser Weg ist **noch nicht erprobt**. Bei Anmeldung `managed` meldet sich die Anwendung mit der
verwalteten Identität (*Managed Identity*) der VM an. Die Rolle aus Schritt 4 bekommt dann diese
Identität statt einer App. Tenant-ID und Client-Geheimnis bleiben leer. Bei einer
benutzerzugewiesenen Identität gehört deren Client-ID in „Client-ID der App“.

## Geprüft

- 03.12.2026, gegen einen Azure-DNS-Tenant: Zone, Delegierung, App und Rolle nur auf die Zone.
  Ergebnisse: TXT schreiben/löschen 201/200, Elternzone 403 (kein Recht dort, wie gewollt),
  Zonenliste über die Subscription 200.
- 03.12.2026, gegen einen Azure-DNS-Tenant mit Anmeldung `app`: Zertifikat beim ersten Versuch
  ausgestellt, automatische Erneuerung an.
- 05.12.2026, die Einzelschritte von „selbst einrichten“ von Hand gegen einen Azure-DNS-Tenant: eine
  Anmeldung für Azure Resource Manager und Microsoft Graph, App mit Zertifikat und Dienstprinzipal
  angelegt, Rolle nur auf die Zone (Elternzone 403), Anmeldung der App mit Zertifikat, TXT
  schreiben/löschen, Zertifikat per `addKey` angehängt und per `removeKey` entfernt. Ungeprüft sind
  der Ablauf über den Knopf als Ganzes und eine DNS-Zone in einem anderen Tenant als Exchange Online.
- Deutsche Beschriftungen nach Microsoft Learn (de-de, 03.12.2026). „DNS-Zonenmitwirkender“ steht dort
  in maschineller Übersetzung; weicht das Portal ab, gilt der englische Name.
