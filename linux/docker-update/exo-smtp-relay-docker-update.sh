#!/usr/bin/env bash
# EXO SMTP Relay — Docker-Update per Knopf, Dienst auf dem Host.
#
# Aufruf (systemd, als root): exo-smtp-relay-docker-update.sh <Ordner mit docker-compose.yml>
# Eingerichtet von install.sh daneben. Ohne diesen Dienst zeigt die Oberfläche den Befehl von Hand.
#
# ABLAUF je Auftrag (data/.update-trigger, geschrieben von der Oberfläche):
#   1. Zielversion und Kanal streng prüfen (Format, Kanal stable|beta).
#   2. Läuft das fertige Abbild (RELAY_IMAGE in .env = ghcr.io/azitc-ac/exo-smtp-relay…)?
#      Sonst Ablehnung: Ein Selbstbau wird nicht still umgestellt (README: Umstieg).
#   3. Digests holen — IM BISHER LAUFENDEN CONTAINER:
#        docker compose exec -T exo-smtp-relay python -m docker_bild <version>
#      Der lädt IMAGE-DIGESTS und IMAGE-DIGESTS.sig des Releases und gibt die Digests NUR aus,
#      wenn die Ed25519-Signatur gegen den eingebauten Schlüssel gilt.
#   4. docker pull <abbild>@<digest> (inhaltsadressiert: geholt wird genau das signierte Abbild),
#      alte Werte von RELAY_IMAGE/MTA_IMAGE nach data/.update-vorher, neue in .env, compose up -d.
#      Davor, im selben Container: docker_bild <version> compose holt die Compose-Datei der Fassung (gleiche
#      Signatur, COMPOSE-DIGEST). Der Dienst prüft ihren sha256 selbst und ersetzt damit docker-compose.yml
#      im Ordner. Ist die vorhandene Datei keine früher ausgelieferte Fassung (Handänderung), wird sie als
#      docker-compose.yml.vor-<Version> gesichert und der Unterschied in Status und Protokoll gemeldet;
#      ersetzt wird trotzdem. Örtliches gehört in docker-compose.override.yml, die der Dienst nie anfasst.
#      Fehlt die Datei im Release oder ist sie nicht prüfbar, bleibt docker-compose.yml unberührt.
#   5. Gesund = Container-Health „healthy“ UND /app/VERSION == Zielversion, binnen HEALTH_FRIST_S.
#      Sonst Rücknahme: alte Werte zurück in .env, alte docker-compose.yml zurück, compose up -d,
#      Status error + rolled_back.
#
# FESTE REGELN
#   * Ein Digest kommt NUR aus einer gültig signierten IMAGE-DIGESTS (Schritt 3) — nie aus dem
#     Auftrag, nie aus einem Tag. Was nicht exakt „sha256:<64 hex>“ ist, wird verworfen.
#   * Kein Downgrade auf diesem Weg: docker_bild lehnt jede Fassung ab, die nicht neuer ist als die
#     laufende. Zurück auf eine ältere Fassung geht nur von Hand (README → Docker).
#   * Nur feste Befehle; Werte aus dem Auftrag gehen nach der Prüfung als einzelne Argumente weiter,
#     nie durch eine Shell-Auswertung.
#   * In .env ändert der Dienst nur die Zeilen RELAY_IMAGE= und MTA_IMAGE=; alles andere bleibt.
#
# Dateiprotokoll mit der Oberfläche (dieselben Namen und Felder wie im EXO Signature Gateway):
#   data/.update-trigger    Auftrag {requested_by, requested_at, current_version, channel, target_version}
#   data/.update-status     {state: running|success|error, log, version_before, version_after,
#                            target_version, started, finished, rolled_back}
#   data/.update-heartbeat  Lebenszeichen alle HERZSCHLAG_S Sekunden (gezählt wird die mtime)
set -u

ORDNER="${1:-${RELAY_ORDNER:-}}"
if [ -z "$ORDNER" ] || [ ! -f "$ORDNER/docker-compose.yml" ]; then
  echo "Aufruf: $0 <Ordner mit docker-compose.yml>" >&2
  exit 2
fi
ORDNER="$(cd "$ORDNER" && pwd)"
DATA="$ORDNER/data"
ENVDATEI="$ORDNER/.env"
TRIGGER="$DATA/.update-trigger"
STATUS="$DATA/.update-status"
HEARTBEAT="$DATA/.update-heartbeat"
HELFER_MARKE="$DATA/.update-helfer"          # Stufe dieses Helfers; die Seite „Aktualisierung“ erkennt daran einen veralteten Dienst
HELFER_STUFE=4                               # 4 = folgt in data/ keinem Verweis (3 = Betriebssystem-Inventar)
INVENTAR_TAKT_S="${INVENTAR_TAKT_S:-21600}"  # 6 Stunden
SKRIPT_ORDNER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VORHER="$ORDNER/.update-vorher"
COMPOSE_DATEI="$ORDNER/docker-compose.yml"
COMPOSE_ABLAGE="$DATA/.update-compose"            # vom Container geholt und geprüft
# Was der Dienst später als root verwendet, liegt außerhalb von data/: Dort könnte der Container es austauschen.
COMPOSE_GEPRUEFT="$ORDNER/.update-compose-geprueft"      # eigene Kopie der geholten Datei; geprüft wird diese Kopie
COMPOSE_VORHER="$ORDNER/.update-vorher-compose"          # die ersetzte Datei, für die Rücknahme
DIENST=exo-smtp-relay
ABBILD_RELAY=ghcr.io/azitc-ac/exo-smtp-relay
ABBILD_MTA=ghcr.io/azitc-ac/exo-smtp-relay-mta
TAKT_S="${TAKT_S:-5}"
HERZSCHLAG_S="${HERZSCHLAG_S:-60}"
HEALTH_FRIST_S="${HEALTH_FRIST_S:-180}"
HEALTH_TAKT_S="${HEALTH_TAKT_S:-5}"
EINMAL="${EINMAL:-}"          # Tests: einen Auftrag bearbeiten, dann enden

VERSION_RE='^[0-9]+\.[0-9]+\.[0-9]+(-beta(\.[0-9]+)?)?$'
DIGEST_RE='^sha256:[0-9a-f]{64}$'

if docker compose version >/dev/null 2>&1; then
  DC=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  DC=(docker-compose)
else
  DC=(docker compose)
fi
dc() { (cd "$ORDNER" && "${DC[@]}" "$@"); }

LOG=""
COMPOSE_SICHERUNG=""; COMPOSE_DIFF=""; COMPOSE_ERSETZT=""; COMPOSE_HINWEIS=""
protokoll() { LOG="${LOG}$(date -u +%H:%M:%S) $*"$'\n'; echo "$*"; }

# data/ gehört dem Container, dieser Dienst läuft als root. Er folgt dort keinem Verweis: neue Datei anlegen (O_EXCL),
# Rechte und Besitzer am geöffneten Deskriptor setzen, an den Zielnamen umbenennen. Ein Verweis am Ziel wird ersetzt.
ablegen() {   # $1 = Zieldatei in data/, Inhalt über stdin
  python3 -I -c '
import os, secrets, sys
ordner = os.open(os.path.dirname(sys.argv[1]), os.O_RDONLY | os.O_DIRECTORY)
name, tmp = os.path.basename(sys.argv[1]), ".ablage-" + secrets.token_hex(8)
f = os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=ordner), "wb")
try:
    with f:
        f.write(sys.stdin.buffer.read())
        f.flush()
        os.fchmod(f.fileno(), 0o644)
        try:
            os.fchown(f.fileno(), 1000, 1000)
        except OSError:
            pass
    os.replace(tmp, name, src_dir_fd=ordner, dst_dir_fd=ordner)
except BaseException:
    os.unlink(tmp, dir_fd=ordner)
    raise
' "$1" 2>/dev/null || echo "WARNUNG: $1 nicht geschrieben" >&2
}

# Status als JSON — die Werte gehen als Argumente an Python, nie in den Programmtext.
status_schreiben() {   # state [schlüssel wert]...
  python3 -I - "$@" "compose_sicherung" "$COMPOSE_SICHERUNG" "compose_diff" "$COMPOSE_DIFF" "compose_hinweis" "$COMPOSE_HINWEIS" "log" "$LOG" <<'PY' | ablegen "$STATUS"
import json, sys
state, rest = sys.argv[1], sys.argv[2:]
d = {"state": state}
for k, v in zip(rest[0::2], rest[1::2]):
    d[k] = (v == "true") if k == "rolled_back" else v
print(json.dumps(d))
PY
}

herzschlag() {
  ablegen "$HEARTBEAT" </dev/null
  printf '%s\n' "$HELFER_STUFE" | ablegen "$HELFER_MARKE"
}
jetzt() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# Inventar des Hosts (Pakete, Kernel, Docker) für die Anzeige „Betriebssystem“. Nur lesende, feste Befehle;
# ein Fehler hier darf den Update-Dienst nie stören.
os_inventar_schreiben() {
  local py="$SKRIPT_ORDNER/../../app/os_inventar_host.py"
  [ -f "$py" ] || return 0
  python3 -I "$py" "$DATA" >/dev/null 2>&1 || true
}

auftrag_feld() {   # feld → Wert aus dem Auftrag (leer, wenn unlesbar)
  python3 -I - "$TRIGGER" "$1" <<'PY' 2>/dev/null || true
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
v = d.get(sys.argv[2], "") if isinstance(d, dict) else ""
print(v if isinstance(v, str) else "")
PY
}

env_lesen() {   # SCHLÜSSEL → Wert aus .env (letzte Zeile gewinnt, wie bei compose)
  [ -f "$ENVDATEI" ] || return 0
  sed -n "s/^$1=//p" "$ENVDATEI" | tail -n 1 | tr -d '\r' | sed 's/^"\(.*\)"$/\1/'
}

env_setzen() {   # SCHLÜSSEL WERT — nur diese Zeile, Rest und Rechte bleiben
  local tmp="$ENVDATEI.tmp.$$"
  { [ -f "$ENVDATEI" ] && grep -v "^$1=" "$ENVDATEI"; printf '%s=%s\n' "$1" "$2"; } > "$tmp"
  [ -f "$ENVDATEI" ] && chmod --reference="$ENVDATEI" "$tmp" 2>/dev/null
  [ -f "$ENVDATEI" ] && chown --reference="$ENVDATEI" "$tmp" 2>/dev/null
  mv -f "$tmp" "$ENVDATEI"
}

# Der Digest des Abbilds, das gerade läuft („abbild@sha256:…“), oder nichts. Ein Tag wie :beta zeigt nach
# einem Update auf eine andere Fassung; die Rücknahme muss aber genau das Abbild wiederherstellen, das lief.
laufender_digest() {   # dienst abbild
  local cid img
  cid=$(dc ps -q "$1" 2>/dev/null | head -n 1)
  [ -n "$cid" ] || return 0
  img=$(docker inspect -f '{{.Image}}' "$cid" 2>/dev/null)
  [ -n "$img" ] || return 0
  docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$img" 2>/dev/null \
    | grep -E "^$2@sha256:[0-9a-f]{64}$" | head -n 1
}

laufende_version() { dc exec -T "$DIENST" cat /app/VERSION 2>/dev/null | tr -d '[:space:]'; }

gesund_und_version() {   # zielversion → 0, wenn binnen HEALTH_FRIST_S gesund und richtige Fassung
  local ende=$(( $(date +%s) + HEALTH_FRIST_S )) cid health ver
  while [ "$(date +%s)" -le "$ende" ]; do
    herzschlag
    cid=$(dc ps -q "$DIENST" 2>/dev/null | head -n 1)
    health=""; [ -n "$cid" ] && health=$(docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null)
    ver=$(laufende_version)
    if [ "$health" = healthy ] && [ "$ver" = "$1" ]; then
      return 0
    fi
    sleep "$HEALTH_TAKT_S"
  done
  protokoll "Nicht gesund binnen ${HEALTH_FRIST_S}s (Health: ${health:-?}, Fassung: ${ver:-?}, erwartet $1)"
  return 1
}

# ── docker-compose.yml der Fassung ───────────────────────────────────────────
hash_datei() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

compose_nicht_uebernommen() {   # Grund: Datei bleibt, Protokoll und Seite „Aktualisierung“ sagen es
  protokoll "docker-compose.yml: nicht aus dem Release übernommen, die Datei bleibt ($1)"
  COMPOSE_HINWEIS="Die docker-compose.yml der neuen Fassung konnte nicht übernommen werden, die Datei im Ordner blieb unverändert. Neue Fassungen können Einträge darin voraussetzen (README → Docker): Vergleiche sie mit der Datei des Releases oder richte den Update-Dienst neu ein (sudo linux/docker-update/install.sh im Ordner mit der aktuellen Compose-Datei)."
  rm -f "$COMPOSE_ABLAGE" "$COMPOSE_GEPRUEFT"
}

compose_holen() {   # $1 = geladenes Abbild der Zielfassung (Ausweichweg); setzt COMPOSE_NEU und COMPOSE_BEKANNT
  COMPOSE_NEU=""; COMPOSE_BEKANNT=""; COMPOSE_HINWEIS=""
  rm -f "$COMPOSE_ABLAGE"
  local aus err zeile neu="" bekannt="" ist
  err="$(mktemp)"
  # Erst im laufenden Container. Eine ältere Fassung kennt die Prüfung nicht (sie lehnt den Aufruf ab);
  # dann läuft sie im frisch geladenen Abbild der Zielfassung, das die Datei über data/ ablegt.
  if ! aus="$(dc exec -T "$DIENST" python -m docker_bild "$ZIEL" compose 2>"$err")"; then
    protokoll "docker-compose.yml: Prüfung im laufenden Container nicht möglich, sie läuft im neuen Abbild"
    rm -f "$COMPOSE_ABLAGE"
    if ! aus="$(docker run --rm -v "$DATA:/app/data" -e DATA_DIR=/app/data --entrypoint python "$1" \
                  -m docker_bild "$ZIEL" compose --von "${VOR:-0.0.0}" 2>"$err")"; then
      compose_nicht_uebernommen "$(tail -n 1 "$err")"; rm -f "$err"; return 0
    fi
  fi
  rm -f "$err"
  while IFS= read -r zeile; do
    case "$zeile" in
      "compose "*) neu="${zeile#compose }" ;;
      "bekannt "*) bekannt="$bekannt ${zeile#bekannt }" ;;
      *) compose_nicht_uebernommen "unerwartete Ausgabe der Prüfung"; return 0 ;;
    esac
  done <<< "$aus"
  # Erst kopieren, dann die Kopie prüfen; einem Verweis in data/ nicht folgen.
  rm -f "$COMPOSE_GEPRUEFT"
  [ -L "$COMPOSE_ABLAGE" ] || cp "$COMPOSE_ABLAGE" "$COMPOSE_GEPRUEFT" 2>/dev/null || true
  rm -f "$COMPOSE_ABLAGE"
  ist="$(hash_datei "$COMPOSE_GEPRUEFT")"
  if ! [[ "$neu" =~ $DIGEST_RE ]] || [ -z "$ist" ] || [ "sha256:$ist" != "$neu" ]; then
    compose_nicht_uebernommen "Prüfsumme der geholten Datei stimmt nicht"; return 0
  fi
  COMPOSE_NEU="$neu"; COMPOSE_BEKANNT="$bekannt"
}

compose_ersetzen() {   # vor dem Neustart: docker-compose.yml durch die geprüfte Datei ersetzen
  [ -n "$COMPOSE_NEU" ] || return 0
  local jetzt_hash sicherung tmp bekannt=0 h
  jetzt_hash="sha256:$(hash_datei "$COMPOSE_DATEI")"
  if [ "$jetzt_hash" = "$COMPOSE_NEU" ]; then
    protokoll "docker-compose.yml entspricht schon dieser Fassung"; rm -f "$COMPOSE_GEPRUEFT"; return 0
  fi
  cp -p "$COMPOSE_DATEI" "$COMPOSE_VORHER"
  for h in $COMPOSE_BEKANNT; do [ "$h" = "$jetzt_hash" ] && bekannt=1; done
  if [ "$bekannt" = 0 ]; then
    sicherung="docker-compose.yml.vor-${VOR:-unbekannt}"
    [ -e "$ORDNER/$sicherung" ] && sicherung="$sicherung.$(date -u +%Y%m%d%H%M%S)"
    cp -p "$COMPOSE_DATEI" "$ORDNER/$sicherung"
    COMPOSE_SICHERUNG="$sicherung"
    COMPOSE_DIFF="$(diff -u "$COMPOSE_DATEI" "$COMPOSE_GEPRUEFT" | head -n 60 | cut -c1-200 | head -c 4000)"
    protokoll "ACHTUNG: docker-compose.yml wich von der ausgelieferten Fassung ab und wurde ersetzt. Die alte Datei liegt als $sicherung. Örtliches gehört in docker-compose.override.yml."
  fi
  tmp="$COMPOSE_DATEI.tmp.$$"
  cp "$COMPOSE_GEPRUEFT" "$tmp"
  chmod --reference="$COMPOSE_DATEI" "$tmp" 2>/dev/null
  chown --reference="$COMPOSE_DATEI" "$tmp" 2>/dev/null
  mv -f "$tmp" "$COMPOSE_DATEI"
  COMPOSE_ERSETZT=1
  rm -f "$COMPOSE_GEPRUEFT"
  protokoll "docker-compose.yml durch die Datei dieser Fassung ersetzt"
}

compose_zuruecknehmen() {   # Rücknahme: die vorige docker-compose.yml zurück
  [ -n "$COMPOSE_ERSETZT" ] || return 0
  if [ -f "$COMPOSE_VORHER" ]; then
    cp -p "$COMPOSE_VORHER" "$COMPOSE_DATEI.tmp.$$" && mv -f "$COMPOSE_DATEI.tmp.$$" "$COMPOSE_DATEI"
    protokoll "docker-compose.yml der vorigen Fassung zurückgelegt"
  fi
  COMPOSE_ERSETZT=""; COMPOSE_SICHERUNG=""; COMPOSE_DIFF=""
}

fehler() {   # text → Status error, ohne Rücknahme (es wurde noch nichts umgestellt)
  protokoll "$1"
  status_schreiben error finished "$(jetzt)" version_before "${VOR:-}" target_version "${ZIEL:-}" rolled_back false
}

bearbeiten() {
  LOG=""; VOR=""
  ZIEL="$(auftrag_feld target_version)"
  KANAL="$(auftrag_feld channel)"
  rm -f "$TRIGGER"
  status_schreiben running started "$(jetzt)" target_version "$ZIEL"
  if ! [[ "$ZIEL" =~ $VERSION_RE ]]; then fehler "Abgelehnt: Zielversion fehlt oder hat kein Release-Format"; return; fi
  if [ "$KANAL" != stable ] && [ "$KANAL" != beta ]; then fehler "Abgelehnt: unbekannter Kanal"; return; fi

  local relay_alt mta_alt
  relay_alt="$(env_lesen RELAY_IMAGE)"; mta_alt="$(env_lesen MTA_IMAGE)"
  case "$relay_alt" in
    "$ABBILD_RELAY:"*|"$ABBILD_RELAY@"*) ;;
    *) fehler "Abgelehnt: In .env steht kein fertiges Abbild (RELAY_IMAGE=$ABBILD_RELAY…). Selbstbau? Einmal umsteigen, README → Docker."; return ;;
  esac
  VOR="$(laufende_version)"
  protokoll "Kanal $KANAL: v${VOR:-?} → v$ZIEL"

  # Digests NUR aus der signierten Datei, geprüft im laufenden Container.
  # Nur stdout wird gelesen; Warnungen von Docker auf stderr gehören nicht zur Antwort.
  local aus relay mta zeile err
  err="$(mktemp)"
  if ! aus="$(dc exec -T "$DIENST" python -m docker_bild "$ZIEL" 2>"$err")"; then
    fehler "Abgelehnt: $(tail -n 3 "$err")"; rm -f "$err"; return
  fi
  rm -f "$err"
  relay=""; mta=""
  while IFS= read -r zeile; do
    case "$zeile" in
      "relay "*) relay="${zeile#relay }" ;;
      "mta "*) mta="${zeile#mta }" ;;
      *) fehler "Abgelehnt: unerwartete Ausgabe der Prüfung"; return ;;
    esac
  done <<< "$aus"
  if ! [[ "$relay" =~ $DIGEST_RE ]] || ! [[ "$mta" =~ $DIGEST_RE ]]; then
    fehler "Abgelehnt: Prüfung lieferte keine zwei gültigen Digests"; return
  fi
  protokoll "Signatur gültig: relay $relay, mta $mta"
  COMPOSE_SICHERUNG=""; COMPOSE_DIFF=""; COMPOSE_ERSETZT=""; COMPOSE_HINWEIS=""

  herzschlag
  if ! docker pull "$ABBILD_RELAY@$relay" >/dev/null 2>&1 || ! docker pull "$ABBILD_MTA@$mta" >/dev/null 2>&1; then
    fehler "Herunterladen von ghcr.io fehlgeschlagen — nichts umgestellt"; return
  fi
  protokoll "Abbilder geladen"
  compose_holen "$ABBILD_RELAY@$relay"

  # Läuft das Abbild noch über einen Tag (erstes Update), die Rücknahme auf dessen Digest festlegen.
  local fest
  case "$relay_alt" in "$ABBILD_RELAY:"*)
    fest="$(laufender_digest "$DIENST" "$ABBILD_RELAY")"
    if [ -n "$fest" ]; then protokoll "Rücknahme-Ziel festgelegt: $fest"; relay_alt="$fest"; fi ;;
  esac
  case "$mta_alt" in "$ABBILD_MTA:"*)
    fest="$(laufender_digest mta "$ABBILD_MTA")"
    if [ -n "$fest" ]; then mta_alt="$fest"; fi ;;
  esac
  printf 'RELAY_IMAGE=%s\nMTA_IMAGE=%s\n' "$relay_alt" "$mta_alt" > "$VORHER"
  env_setzen RELAY_IMAGE "$ABBILD_RELAY@$relay"
  env_setzen MTA_IMAGE "$ABBILD_MTA@$mta"
  compose_ersetzen
  protokoll "Neustart mit der neuen Fassung"
  dc up -d >/dev/null 2>&1 || protokoll "docker compose up -d meldete einen Fehler"
  if gesund_und_version "$ZIEL"; then
    protokoll "v$ZIEL läuft und ist gesund"
    status_schreiben success finished "$(jetzt)" version_before "$VOR" version_after "$ZIEL" target_version "$ZIEL" rolled_back false
    return
  fi

  protokoll "Rücknahme auf die vorige Fassung"
  compose_zuruecknehmen
  env_setzen RELAY_IMAGE "$relay_alt"
  if [ -n "$mta_alt" ]; then env_setzen MTA_IMAGE "$mta_alt"; else
    { grep -v '^MTA_IMAGE=' "$ENVDATEI" > "$ENVDATEI.tmp.$$" && mv -f "$ENVDATEI.tmp.$$" "$ENVDATEI"; } || true
  fi
  dc up -d >/dev/null 2>&1 || true
  if [ -n "$VOR" ] && gesund_und_version "$VOR"; then
    protokoll "Vorige Fassung v$VOR läuft wieder"
  else
    protokoll "WARNUNG: Auch die vorige Fassung meldet sich nicht gesund — bitte auf dem Host prüfen: docker compose ps"
  fi
  status_schreiben error finished "$(jetzt)" version_before "$VOR" version_after "$(laufende_version)" target_version "$ZIEL" rolled_back true
}

mkdir -p "$DATA"
# Ein „running“ vom letzten Absturz ist kein laufender Vorgang mehr.
if python3 -I -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("state") == "running" else 1)' "$STATUS" 2>/dev/null; then
  LOG=""; protokoll "Der Update-Dienst wurde während eines Laufs beendet — Stand bitte prüfen (docker compose ps)"
  status_schreiben error finished "$(jetzt)" rolled_back false
fi

herzschlag
os_inventar_schreiben
letzter_schlag=$(date +%s)
letztes_inventar=$letzter_schlag
while true; do
  if [ $(( $(date +%s) - letztes_inventar )) -ge "$INVENTAR_TAKT_S" ]; then os_inventar_schreiben; letztes_inventar=$(date +%s); fi
  if [ $(( $(date +%s) - letzter_schlag )) -ge "$HERZSCHLAG_S" ]; then herzschlag; letzter_schlag=$(date +%s); fi
  if [ -f "$TRIGGER" ]; then
    bearbeiten
    herzschlag; letzter_schlag=$(date +%s)
    [ -n "$EINMAL" ] && exit 0
  fi
  [ -n "$EINMAL" ] && [ "$EINMAL" = leer ] && exit 0
  sleep "$TAKT_S"
done
