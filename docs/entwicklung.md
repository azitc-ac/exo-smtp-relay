# Entwicklung und Releases

Diese Seite richtet sich an Entwickler und an den Herausgeber des EXO SMTP Relay.
Für Installation, Einrichtung und Betrieb genügt die [README](../README.md).

## Verhältnis zum EXO Signature Gateway — technisch

Die Regeln (`smtp_relay.py`), die Geräteliste (`relay_hosts.py`) und einige
Bausteine sind **geprüfte Kopien** aus dem Gateway — kein gemeinsames Paket,
damit du jeden Dienst für sich installieren kannst.

## Spiegelung — so kommen Änderungen aus dem Gateway herüber

Nichts kommt von allein. Drei Werkzeuge halten dir die Kopien gleich:

| Werkzeug | Was es tut |
|---|---|
| `tools/driftcheck.py` | **Meldet** dir Abweichungen der gespiegelten Dateien (Liste `MIRRORED`, SHA-256), wenn die Quelle des Schwesterprodukts daneben liegt. Läuft in der Testsuite mit. |
| `tools/spiegel_holen.py` | **Zeigt** dir je abweichender Datei den letzten Gateway-Commit und **übernimmt** sie mit `--uebernehmen`. Kopiert nur Gateway → Relay; ist die Datei im Relay neuer, sagt es dir das und lässt sie stehen. |
| `.github/workflows/spiegel.yml` | **Nächtlich**: checkt das öffentliche Gateway aus, vergleicht, und öffnet dir bei Abweichung einen Pull Request mit den aktualisierten Kopien samt Testergebnis. Kein Secret nötig. |

Damit der Workflow den PR anlegen darf, setz in den Repo-Einstellungen unter
*Settings → Actions → General → Workflow permissions* den Haken „Allow GitHub
Actions to create and approve pull requests". Ohne ihn bleibt der Lauf bei der
Abweichung stehen und zeigt sie dir nur.

Was **nicht** gespiegelt wird und im Relay eigens gebaut werden muss: der
Handler, das Dashboard, die Einrichtung, die Einstellungen. Ein neues Feature,
das im Gateway die Verdrahtung oder die Oberfläche berührt, kommt hier nicht
von selbst an — nur seine Regeln, wenn sie in `smtp_relay.py` oder
`relay_hosts.py` liegen.

Die Gegenrichtung (Änderung im Relay-Kern → Gateway) machst du von Hand im
Gateway-Repo; `spiegel_holen.py` weist dich darauf hin.

## DNS-Provider-Katalog

Den Provider-Katalog (`app/dns_provider/`, Apache 2.0) teilt sich das Relay mit dem Gateway.
`KATALOG_VERSION` trägt Fassung und SHA-256 jeder Datei; ein Test gleicht beides ab.

## Lokal entwickeln und testen

```bash
pip install --require-hashes --only-binary :all: -r app/requirements.lock   # Hash-Modus: eigener Aufruf
pip install -r tests/requirements.txt
pytest tests/ -v
python tools/driftcheck.py          # Spiegelung gegen das Gateway prüfen
python tools/spiegel_holen.py       # Abweichungen zeigen, --uebernehmen kopiert
cd app && DATA_DIR=../data SMTP_PORT=2525 WEBUI_PORT=8080 python main.py
```

Speichere PowerShell-Skripte **mit BOM** und halte sie **PowerShell 5.1**-
tauglich; `tests/test_ps_skripte.py` prüft beides, die Windows-CI parst sie mit
5.1.

## Releases

Ein Release entsteht **nur** durch ein Tag `v*` (`.github/workflows/release.yml`):
`vX.Y.Z` ist Kanal `stable`, `vX.Y.Z-beta[.N]` Kanal `beta` (Vorabfassung).
Das Tag muss zu `VERSION` passen. Verliert GitHub das Tag-Ereignis (Actions-Störung), startet
`gh workflow run release.yml -f tag=vX.Y.Z` den Lauf für diesen vorhandenen Tag von Hand — nur,
solange es zu ihm noch kein Release gibt (sonst setzte ein alter Tag `stable`/`beta` zurück).
Der Lauf baut

- das Windows-Paket `exo-smtp-relay-<version>-windows.zip` (entpacken,
  `windows\install.ps1` als Administrator), das Windows-Offline-Paket
  `exo-smtp-relay-<version>-windows-offline.zip` (dasselbe plus `offline\`, siehe
  [Offline-Installation](../README.md#offline-installation-server-ohne-internet); vor der Veröffentlichung auf Windows ohne Netz installiert und
  geprüft, Job „Offline-Paket“) und das Linux-Archiv
  `exo-smtp-relay-<version>-linux.tar.gz` — gleicher Inhalt, jeweils mit
  `LICENSE.md` und `NOTICE`,
- `SHA256SUMS` und dessen Ed25519-Signatur `SHA256SUMS.sig`,
- das Abbild `ghcr.io/azitc-ac/exo-smtp-relay` für amd64 und arm64 mit den
  Tags `<version>` und `stable` bzw. `beta`.

Signiert wird VOR jeder Veröffentlichung. Fehlt das Secret oder passt es nicht
zum im Relay eingebauten Schlüssel, bricht der Lauf ab, bevor ein Abbild oder
Release entsteht.

### Signaturschlüssel anlegen (einmalig, durch den Herausgeber)

1. Lokal, **ausserhalb** des Repositorys:
   ```bash
   python tools/release.py schluessel-erzeugen ~/sicher/exo-smtp-relay-release.pem
   ```
   Das legt den privaten Schlüssel an (Rechte 600) und gibt den öffentlichen
   aus. Den privaten Schlüssel sicher aufbewahren (Passwortsafe, Offline-Kopie);
   wer ihn hat, kann Fassungen signieren, die jedes Relay einspielt.
   Alternativ mit OpenSSL: `openssl genpkey -algorithm ed25519 -out <datei.pem>`,
   den öffentlichen Teil dann mit `python tools/release.py oeffentlich <datei.pem>`.
2. Als Secret hinterlegen:
   ```bash
   gh secret set RELEASE_SIGNING_KEY -R azitc-ac/exo-smtp-relay < ~/sicher/exo-smtp-relay-release.pem
   ```
3. Den öffentlichen Schlüssel in `app/update_paket.py` bei `RELEASE_SCHLUESSEL`
   eintragen, `VERSION` und `CHANGELOG.md` anheben, committen. Erst Fassungen
   mit eingebautem Schlüssel können Aktualisierungen einspielen.
4. Release auslösen: `git tag v<version> && git push origin v<version>`.

Schlüsselwechsel: neuen Schlüssel zusätzlich eintragen, ein Release mit dem
ALTEN signieren und ausliefern, danach das Secret tauschen und den alten
Eintrag streichen.

Prüfen von Hand: `sha256sum -c SHA256SUMS`.

### Ablauf eines Releases (Checkliste)

1. **Vorher:** `VERSION` und `CHANGELOG.md` angehoben, auf `main` gepusht, CI grün
   (Linux, Windows, Container).
   Eine neue Fassung gibt es nur, wenn sich seit dem vorigen Release-Tag etwas
   Ausgeliefertes ändert (`tools/ausgeliefert.py`; Tests, Werkzeuge, CI und `docs/`
   allein reichen nicht). Der Release-Lauf bricht sonst vor dem Bauen ab.
2. **Tag setzen:** `git tag -a v<version> -m "…" && git push origin v<version>`.
   Für eine Vorabfassung `v<version>-beta` nehmen. Das erreicht nur Relays mit
   `UPDATE_KANAL=beta`.
3. **Lauf beobachten:** `gh run watch <id> --exit-status`.
   Bekannter Stolperstein beim allerersten Release: Ein Image-Job kann mit
   `failed to push ghcr.io/…: denied` scheitern, weil GitHub das Paket gerade
   anlegt. Dann `gh run rerun <id> --failed` ausführen. Beim zweiten Versuch
   ist das Paket da.
4. **Nachprüfen, wie ein Relay es sieht:**
   ```bash
   gh release download v<version> -R azitc-ac/exo-smtp-relay -D /tmp/rel
   cd /tmp/rel && sha256sum -c SHA256SUMS
   python tools/release.py pruefen /tmp/rel      # Signatur gegen eingebaute Schlüssel
   tar tzf exo-smtp-relay-<version>-linux.tar.gz | grep -E 'LICENSE|NOTICE'
   ```
   Für das Abbild: Tags `<version>` und `stable` bzw. `beta` vorhanden,
   Plattformen amd64 und arm64, ohne Anmeldung abrufbar (öffentlich).
5. **Test auf echten Installationen:** siehe [release-test.md](release-test.md).
6. **Freigabe:** Stable-Releases (Tag ohne `-beta`) halten nach dem Bauen und
   Signieren im Job „Freigabe“ an. Veröffentlicht wird erst, wenn der Herausgeber
   im GitHub-Environment `release` zustimmt („Review deployments“ → Approve).
   Betas laufen über das Environment `beta` ohne Prüfer.

Es sind zwei Prüfschlüssel eingebaut, ein Haupt- und ein Reserveschlüssel. Der
Hauptschlüssel signiert über das Secret. Der Reserveschlüssel liegt offline,
damit Aktualisierungen auch nach Verlust des Hauptschlüssels möglich bleiben.

### Optional: Authenticode für die Windows-Skripte

Die PowerShell-Skripte unter `windows\` lassen sich mit einem
Code-Signing-Zertifikat (z. B. Certum Open Source über SimplySign) signieren.
Das ist **nicht** Teil der CI — SimplySign verlangt die Bestätigung am Handy —
und für den Betrieb nicht nötig. Ablauf, falls gewünscht: vor dem Tag auf einem
Windows-Rechner mit verbundenem SimplySign
```powershell
$z = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert | Where-Object Subject -like "*<Name>*"
Get-ChildItem windows\*.ps1 | Set-AuthenticodeSignature -Certificate $z -TimestampServer http://time.certum.pl -HashAlgorithm SHA256
```
und die signierten Skripte committen (die Signatur steht im Skript selbst;
jede spätere Änderung macht sie ungültig).

## Leitfäden für Anwender

Leitfäden liegen unter `docs/leitfaeden/`, einer je Karte mit Schalter. Aufbau, in dieser Reihenfolge:
**Ziel · Wann brauche ich das · Voraussetzungen · Schritte · Was du danach siehst · So prüfst du es ·
Typische Fehlerbilder und Lösung · Rückbau.**

- Beschriftungen der Oberfläche stehen in „Anführungszeichen“ und exakt so, wie sie dort stehen;
  Pfade als „Einstellungen → Karte“.
- Wörtliche Statuszeilen und Meldungen stehen in Blöcken mit der Sprachangabe `oberflaeche`.
- `tests/test_leitfaeden.py` prüft das gegen Vorlagen und Code und führt für jede Art Abweichung eine
  Gegenprobe vor. Ändert sich eine Beschriftung, meldet er die Leitfäden, die sie noch zitieren.
- Die README verlinkt jeden Leitfaden.
