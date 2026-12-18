#!/usr/bin/env bash
# Erstinstallation unter Docker: prüft vor dem Start, ob die Ports des Relays auf dem Host frei sind.
#
#   cd <Ordner mit docker-compose.yml> && linux/docker-installieren.sh [--unattended] [--ohne-start]
#
# Alles frei: Standardports, ohne Nachfrage. Belegt: zeigt, WER den Port belegt, und fragt nach einem Ausweichport.
# Geräte erreichen das Relay dann nur über eine vorgeschaltete Weiche oder einen Proxy (Standardport → Ausweichport).
# Die Wahl steht danach in docker-compose.override.yml (ports: !override, vollständige Liste). Eine vorhandene Override-
# Datei wird NIE überschrieben. Mit --unattended (oder ohne Antwort auf eine Frage) bricht das Skript ab; es vergibt
# nie still einen Ausweichport. Vor dem Start prüft `docker compose config` die zusammengeführte Datei.
set -euo pipefail

HIER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ORDNER="$(cd "$HIER/.." && pwd)"
UNATTENDED=0; START=1
for a in "$@"; do
  case "$a" in
    --unattended) UNATTENDED=1 ;;
    --ohne-start) START=0 ;;
    *) echo "Unbekannter Schalter: $a" >&2; exit 2 ;;
  esac
done
cd "$ORDNER"
[ -f docker-compose.yml ] || { echo "FEHLER: $ORDNER/docker-compose.yml fehlt." >&2; exit 1; }
command -v docker >/dev/null || { echo "FEHLER: docker fehlt auf dem Host." >&2; exit 1; }
command -v ss >/dev/null || { echo "FEHLER: ss (iproute2) fehlt auf dem Host." >&2; exit 1; }

belegt_von() {   # $1 = Port; gibt den Prozess aus, der ihn belegt, sonst nichts
  local zeile
  zeile="$(ss -H -ltnp "sport = :$1" 2>/dev/null | head -n 1)"
  [ -n "$zeile" ] || return 0
  local name
  name="$(printf '%s' "$zeile" | sed -n 's/.*users:(("\([^"]*\)".*/\1/p')"
  printf '%s' "${name:-unbekannter Prozess (mit sudo sichtbar)}"
}

# Zweck des Ports im Relay; Container-Port; Standard-Hostport
ZWECKE=("SMTP-Einlieferung" "Einlieferung mit Login" "Weboberfläche" "Let's Encrypt (HTTP-01)")
CONTAINER=(25 587 8080 80)
STANDARD=(25 587 8443 80)
GEWAEHLT=("${STANDARD[@]}")

if [ -f docker-compose.override.yml ]; then
  echo "Es gibt schon eine docker-compose.override.yml. Sie bleibt unverändert; die Ports werden nicht neu abgefragt."
else
  geaendert=0
  for i in 0 1 2 3; do
    port="${GEWAEHLT[$i]}"
    wer="$(belegt_von "$port")"
    [ -z "$wer" ] && continue
    echo "Port $port (${ZWECKE[$i]}) ist belegt von: $wer"
    if [ "$UNATTENDED" -eq 1 ]; then
      echo "FEHLER: Unbeaufsichtigt vergibt das Skript keinen Ausweichport. Port freigeben oder ohne --unattended ausführen." >&2; exit 1
    fi
    echo "Hinweis: Mit einem Ausweichport erreichen Geräte das Relay nur über eine vorgeschaltete Weiche oder einen Proxy (Standardport ${STANDARD[$i]} → Ausweichport)."
    while true; do
      antwort=""
      printf 'Ausweichport für %s (leer = abbrechen): ' "${ZWECKE[$i]}"
      read -r antwort || true
      if [ -z "$antwort" ]; then echo; echo "Abgebrochen: Port $port ist belegt von $wer." >&2; exit 1; fi
      case "$antwort" in *[!0-9]*) echo "Bitte eine Zahl von 1 bis 65535."; continue ;; esac
      if [ "$antwort" -lt 1 ] || [ "$antwort" -gt 65535 ]; then echo "Bitte eine Zahl von 1 bis 65535."; continue; fi
      doppelt=0; for j in 0 1 2 3; do [ "$j" -ne "$i" ] && [ "${GEWAEHLT[$j]}" = "$antwort" ] && doppelt=1; done
      if [ "$doppelt" -eq 1 ]; then echo "Port $antwort ist schon für einen anderen Zweck dieses Relays vorgesehen."; continue; fi
      wer2="$(belegt_von "$antwort")"
      if [ -n "$wer2" ]; then echo "Port $antwort ist ebenfalls belegt von: $wer2"; continue; fi
      GEWAEHLT[$i]="$antwort"; geaendert=1; break
    done
  done
  if [ "$geaendert" -eq 1 ]; then
    ver="$(docker compose version --short 2>/dev/null | sed 's/^v//')"
    if [ -n "$ver" ] && [ "$(printf '%s\n2.24.0\n' "$ver" | sort -V | head -n 1)" != "2.24.0" ]; then
      echo "FEHLER: Docker Compose $ver kennt !override nicht (ab 2.24 nötig). Compose aktualisieren." >&2; exit 1
    fi
    {
      echo "# Von linux/docker-installieren.sh geschrieben: Ausweichports (Host:Container). Vollständige Liste, ersetzt die der Basisdatei."
      echo "services:"
      echo "  exo-smtp-relay:"
      echo "    ports: !override"
      for i in 0 1 2 3; do echo "      - \"${GEWAEHLT[$i]}:${CONTAINER[$i]}\""; done
    } > docker-compose.override.yml
    echo "docker-compose.override.yml geschrieben."
  fi
fi

echo "Prüfe die zusammengeführte Compose-Datei (docker compose config) …"
docker compose config -q
if [ "$START" -eq 1 ]; then
  if [ -s .env ] && grep -q '^RELAY_IMAGE=.' .env; then   # fertiges Abbild von ghcr.io
    docker compose pull
    docker compose up -d
  else                                                   # selbst gebaut
    docker compose up -d --build
  fi
else
  echo "Ohne Start (--ohne-start): fertig."
fi
