#!/bin/sh
# Postfix des Direktversands: Konfiguration vom Gateway übernehmen, Postfix im
# Vordergrund laufen lassen, Zustand für die Oberfläche schreiben.
set -u

GW=/gw                       # = data/mta des Gateways
UID_GW=1000                  # Gateway-Prozess (appuser) muss die Statusdatei lesen

# Zustellprotokoll dauerhaft im eingebundenen Verzeichnis (überlebt ein Update des Containers).
# Aufbewahrung in Tagen: POSTFIX_LOG_TAGE (Vorgabe 30) oder die Datei $GW/log_tage, die das Gateway
# schreibt; 0 = nicht dauerhaft, das Protokoll bleibt wie früher im Container (nur die letzten 7 Tage).
tage_lesen() {
    t=""
    [ -r "$GW/log_tage" ] && t=$(tr -dc '0-9' < "$GW/log_tage" 2>/dev/null)
    [ -n "$t" ] || t=$(printf '%s' "${POSTFIX_LOG_TAGE:-30}" | tr -dc '0-9')
    echo "${t:-30}"
}
# Rotierte Dateien, die älter als ein Tag sind, komprimieren. Je Datei: erst in eine Zwischendatei packen, deren
# Änderungszeit von der Quelle übernehmen (busybox-gzip tut das nicht; ohne sie zählte die Aufbewahrung ab dem
# Packzeitpunkt), dann umbenennen und die Quelle löschen — ein Abbruch hinterlässt keine halbe .gz.
log_packen() {
    find "$LOGDIR" -name 'postfix.log.*' ! -name '*.gz' ! -name '*.tmp' -mtime +0 2>/dev/null | while read -r f; do
        if gzip -c "$f" > "$f.gz.tmp" 2>/dev/null && touch -r "$f" "$f.gz.tmp" && mv "$f.gz.tmp" "$f.gz"; then
            rm -f "$f"
        else
            rm -f "$f.gz.tmp"
        fi
    done
}
# Zeitzone: dieselbe wie die der Anwendung (Datei $GW/zeitzone, vom Relay geschrieben). Ohne Datei oder bei einem Namen,
# den es hier nicht gibt, bleibt es UTC. Nur Zeichen eines Zonennamens zählen, der Name muss unter dem Zonenverzeichnis liegen.
ZONENVERZEICHNIS="${ZONENVERZEICHNIS:-/usr/share/zoneinfo}"
zone_lesen() {
    z=""
    [ -r "$GW/zeitzone" ] && z=$(tr -dc 'A-Za-z0-9_/+-' < "$GW/zeitzone" 2>/dev/null)
    if [ -n "$z" ] && [ -f "$ZONENVERZEICHNIS/$z" ]; then echo "$z"; else echo UTC; fi
}
ZONE=$(zone_lesen)
export TZ="$ZONE"
LOG_TAGE=$(tage_lesen)
if [ "$LOG_TAGE" -gt 0 ]; then LOGDIR="$GW/log"; else LOGDIR=/var/log; fi
LOG="$LOGDIR/postfix.log"

mkdir -p "$GW"
# Legt Docker das Verzeichnis beim ersten Start selbst an, gehört es root — das
# Gateway (appuser) könnte dann seine Konfiguration nicht hineinschreiben.
chown "$UID_GW:$UID_GW" "$GW" && chmod 700 "$GW"
mkdir -p "$LOGDIR"
[ "$LOGDIR" = /var/log ] || { chown "$UID_GW:$UID_GW" "$LOGDIR" && chmod 700 "$LOGDIR"; }

anwenden() {
    # Immer vom Auslieferungsstand aus: Eine Einstellung, die das Gateway nicht
    # mehr schreibt, soll auch nicht aus einem früheren Lauf stehen bleiben.
    cp /etc/postfix/main.cf.orig /etc/postfix/main.cf
    # Das Protokollverzeichnis muss unter den erlaubten Präfixen stehen, sonst bricht Postfix schon beim Start ab
    # („maillog_file value … does not match any prefix“). Deshalb zuerst und für sich.
    postconf -e "maillog_file_prefixes = /var, /dev/stdout, $GW/log"
    # Grundstellung, falls das Gateway (noch) nichts geschrieben hat: nichts
    # hinauslassen. Das Gateway schreibt beim Start und bei jeder Änderung.
    postconf -e "default_transport = error:5.3.0 Direktversand ist ausgeschaltet" \
                "maillog_file_permissions = 0644" "inet_protocols = ipv4" "mydestination =" \
                "smtpd_relay_restrictions = permit_mynetworks, reject" \
                "mynetworks_style = subnet"
    if [ -f "$GW/postconf.cf" ]; then
        while IFS= read -r zeile || [ -n "$zeile" ]; do
            case "$zeile" in ''|'#'*) continue ;; esac
            postconf -e "$zeile"
        done < "$GW/postconf.cf"
    fi
    # Den Pfad des Zustellprotokolls bestimmt dieses Skript, nicht die Datei des Gateways: Eine ältere Datei kann
    # `maillog_file = /var/log/postfix.log` enthalten, dann bliebe das dauerhafte Protokoll leer. Darum NACH der Datei.
    postconf -e "maillog_file = $LOG"
    if [ -f "$GW/sasl_passwd" ]; then
        install -m 600 "$GW/sasl_passwd" /etc/postfix/sasl_passwd
    else
        : > /etc/postfix/sasl_passwd; chmod 600 /etc/postfix/sasl_passwd
    fi
    postfix check 2>&1 | head -5
}

fingerabdruck() {
    cat "$GW/postconf.cf" "$GW/sasl_passwd" 2>/dev/null | md5sum | cut -d' ' -f1
}

status_schreiben() {
    tmp="$GW/.status.json.tmp"
    if [ -s "$LOG" ]; then
        gesendet=$(grep -c ' status=sent' "$LOG")
        zurueck=$(grep -c ' status=deferred' "$LOG")
        abgewiesen=$(grep -c ' status=bounced' "$LOG")
        fehler=$(grep -E ' status=(bounced|deferred)' "$LOG" | tail -n 10 | jq -R . | jq -s .)
    else
        gesendet=0; zurueck=0; abgewiesen=0; fehler='[]'
    fi
    warteschlange=$(postqueue -j 2>/dev/null | wc -l)
    aufgeschoben=$(postqueue -j 2>/dev/null | grep -c '"queue_name": *"deferred"')
    jq -n --arg stand "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
          --argjson gesendet "$gesendet" --argjson zurueckgestellt "$zurueck" \
          --argjson abgewiesen "$abgewiesen" --argjson warteschlange "$warteschlange" \
          --argjson aufgeschoben "$aufgeschoben" --argjson letzte_fehler "$fehler" \
          --arg version "$(postconf -h mail_version)" \
          --arg alpine "$(cat /etc/alpine-release 2>/dev/null)" \
          --arg postfix_paket "$(apk info -v 2>/dev/null | sed -n 's/^postfix-\([0-9].*\)$/\1/p' | head -n 1)" \
          '{stand:$stand, postfix:$version, alpine:$alpine, postfix_paket:$postfix_paket,
            heute:{gesendet:$gesendet,
            zurueckgestellt:$zurueckgestellt, abgewiesen:$abgewiesen},
            warteschlange:$warteschlange, aufgeschoben:$aufgeschoben,
            letzte_fehler:$letzte_fehler}' > "$tmp" \
      && chown "$UID_GW:$UID_GW" "$tmp" && chmod 600 "$tmp" && mv "$tmp" "$GW/status.json"
    # Ende des Zustellprotokolls für die Direktversand-Probe: Darin steht je
    # Message-ID, was die fremden Server zu den Probe-Mails sagten. Mit dem
    # jüngsten rotierten Protokoll,
    # damit eine Probe kurz vor Mitternacht nicht verloren geht.
    ttmp="$GW/.postfix.tail.tmp"
    { ls -1t "$LOGDIR"/postfix.log.* 2>/dev/null | head -n 1 | xargs -r tail -n 1000
      tail -n 3000 "$LOG" 2>/dev/null; } > "$ttmp" \
      && chown "$UID_GW:$UID_GW" "$ttmp" && chmod 600 "$ttmp" && mv "$ttmp" "$GW/postfix.tail"
}

anwenden
stand=$(fingerabdruck)
tag=$(date +%Y%m%d)
touch "$LOG"
tail -n 0 -F "$LOG" &          # Zustellprotokoll auch in `docker logs`
postfix start-fg &
PF=$!

zaehler=0
while kill -0 "$PF" 2>/dev/null; do
    sleep 5
    neu=$(fingerabdruck)
    if [ "$neu" != "$stand" ]; then
        echo "Konfiguration vom Gateway geändert — übernehme"
        anwenden && postfix reload
        stand=$neu
    fi
    # Postfix liest die Zeitzone nur beim Start: Ändert sie sich, beendet sich der Container und Docker startet ihn neu
    # (restart: unless-stopped; die Warteschlange liegt im Volume).
    if [ "$(zone_lesen)" != "$ZONE" ]; then
        echo "Zeitzone geändert ($ZONE → $(zone_lesen)) — starte neu" >&2
        postfix stop >/dev/null 2>&1
        break
    fi
    # Protokoll je Tag: Die Zähler der Statusdatei gelten damit für „heute“.
    if [ "$(date +%Y%m%d)" != "$tag" ]; then
        postfix logrotate >/dev/null 2>&1
        log_packen
        LOG_TAGE=$(tage_lesen)
        if [ "$LOGDIR" = /var/log ] || [ "$LOG_TAGE" -le 0 ]; then
            ls -1t "$LOGDIR"/postfix.log.* 2>/dev/null | tail -n +8 | xargs -r rm -f
        else
            find "$LOGDIR" -name 'postfix.log.*' -mtime +"$LOG_TAGE" -exec rm -f {} + 2>/dev/null
        fi
        tag=$(date +%Y%m%d)
    fi
    zaehler=$((zaehler + 1))
    if [ $((zaehler % 6)) -eq 1 ]; then status_schreiben; fi
done
echo "Postfix beendet" >&2
exit 1
