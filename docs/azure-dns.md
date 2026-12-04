# Azure DNS vorbereiten (Let's Encrypt über DNS-01)

Gilt für **EXO SMTP Relay** und **EXO Signature Gateway** gleich.

Bei IONOS genügt der API-Schlüssel. Bei Azure DNS braucht das Relay bzw. das Gateway eine **eigene
App-Registrierung mit Schreibrecht nur auf die DNS-Zone**. Das ist einmalig und dauert etwa 10 Minuten.

Das Azure-Portal zeigt die Sprache deines Kontos. Deshalb steht jede Beschriftung hier deutsch und
englisch.

## Was du am Ende einträgst

Unter Let's Encrypt → DNS-Provider „Azure DNS“, in dieser Reihenfolge:

| Feld | Woher |
|---|---|
| **Subscription-ID** | Portal → Abonnements (*Subscriptions*) → Abonnement-ID der DNS-Zone |
| **Ressourcengruppe** | Ressourcengruppe der DNS-Zone. Leer = das Relay sucht die Zone in allen Zonen der Subscription; das geht auch, wenn die App nur auf die Zone berechtigt ist. |
| **Zone** | z. B. `example.com`. Leer = aus dem Namen des Zertifikats ermittelt. |
| **Anmeldung** | `app` |
| **Tenant-ID** | Der Tenant, in dem die **Azure-Subscription mit der DNS-Zone** und die App aus Schritt 2 liegen: Microsoft Entra ID → Übersicht (*Overview*) → Mandanten-ID (*Tenant ID*). Das kann ein anderer sein als der Microsoft-365-Tenant, an den die Post geht. |
| **Client-ID der App** | App-Registrierung → Übersicht → Anwendungs-ID (Client-ID) (*Application (client) ID*) |
| **Client-Geheimnis** | App-Registrierung → Zertifikate & Geheimnisse (*Certificates & secrets*). Wird **nur einmal** angezeigt. |

Darunter steht noch **Warten auf DNS (s)**. So lange wartet das Relay, bis der TXT-Record auf allen
autoritativen Nameservern steht. Die Vorgabe passt für Azure DNS, du musst nichts ändern.

## Schritte im Portal

1. **Zone prüfen.** Der Name des Relays (z. B. `relay.example.com`) muss in einer **öffentlich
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
   des Zertifikats. Rechtzeitig vorher ein neues Geheimnis anlegen und im Relay eintragen.
4. **Recht nur auf die Zone.** DNS-Zone öffnen → Zugriffssteuerung (IAM) (*Access control (IAM)*) →
   Hinzufügen (*Add*) → Rollenzuweisung hinzufügen (*Add role assignment*):
   - Rolle „DNS-Zonenmitwirkender“ (*DNS Zone Contributor*); im Suchfeld findet man sie auch mit „DNS Zone“;
   - Registerkarte Mitglieder (*Members*) → Mitglieder auswählen (*Select members*) → die App aus Schritt 2.

   Die Rolle **nicht** auf dem Abonnement oder der Ressourcengruppe vergeben, nur auf der Zone.
5. **Eintragen.** Die Werte aus der Tabelle oben im Relay bzw. Gateway unter DNS-Provider
   „Azure DNS“ eintragen, dann „DNS-Provider testen“, dann „Zertifikat über DNS-01 ausstellen“.
   Gespeichert wird beim Ausstellen von selbst.

## Empfehlung: eigene Unterzone

Wer kein Schreibrecht auf die Hauptzone vergeben will, legt eine Unterzone an (z. B.
`mail.example.com`):
- aus der Hauptzone delegieren: NS-Eintrag `mail` mit den vier Namensservern der Unterzone;
- die Rolle aus Schritt 4 nur auf die Unterzone vergeben, also erst die Unterzone anlegen, dann die
  Rolle;
- im Relay als „Zone“ die Unterzone eintragen.

Der Name des Relays lautet dann z. B. `relay.mail.example.com`.

**Namen mit Blick auf Exchange Online wählen.** Passt der Name im Zertifikat deines Relays auf den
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
sie ist auch die „Zone“, die du im Relay einträgst.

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

⚠️ Dieser Weg ist **noch nicht erprobt**. Bei Anmeldung `managed` meldet sich das Relay mit der
verwalteten Identität (*Managed Identity*) der VM an. Die Rolle aus Schritt 4 bekommt dann diese
Identität statt einer App. Tenant-ID und Client-Geheimnis bleiben leer. Bei einer
benutzerzugewiesenen Identität gehört deren Client-ID in „Client-ID der App“.

## Geprüft

- 03.12.2026, echter Azure-Tenant: Zone, Delegierung, App und Rolle nur auf die Zone.
  Ergebnisse: TXT schreiben/löschen 201/200, Elternzone 403 (kein Recht dort, wie gewollt),
  Zonenliste über die Subscription 200.
- 03.12.2026, Relay 0.2.79-beta mit Anmeldung `app`: Zertifikat beim ersten
  Versuch ausgestellt, automatische Erneuerung an.
- Deutsche Beschriftungen nach Microsoft Learn (de-de, 03.12.2026). „DNS-Zonenmitwirkender“ steht dort
  in maschineller Übersetzung; weicht das Portal ab, gilt der englische Name.
