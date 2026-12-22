#!/usr/bin/env bash
# Richtet das Docker-Update per Knopf ein: den Dienst exo-smtp-relay-docker-update.service.
#
#   cd <Ordner mit docker-compose.yml> && sudo linux/docker-update/install.sh
#
# Voraussetzung: das fertige Abbild von ghcr.io (RELAY_IMAGE und MTA_IMAGE in .env, README →
# Docker). Der Dienst läuft als root, weil Docker-Zugriff ohnehin root-gleich ist; systemd sperrt
# ihn auf diesen Ordner ein (ProtectSystem=strict, ReadWritePaths). Entfernen:
#   sudo systemctl disable --now exo-smtp-relay-docker-update && sudo rm /etc/systemd/system/exo-smtp-relay-docker-update.service
set -euo pipefail

HIER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ORDNER="$(cd "${1:-$HIER/../..}" && pwd)"
SKRIPT="$HIER/exo-smtp-relay-docker-update.sh"
UNIT=/etc/systemd/system/exo-smtp-relay-docker-update.service

if [ "$(id -u)" -ne 0 ]; then echo "Bitte mit sudo ausführen: sudo $0" >&2; exit 1; fi
if [ ! -f "$ORDNER/docker-compose.yml" ]; then
  echo "FEHLER: $ORDNER/docker-compose.yml fehlt — im Ordner des Relays aufrufen." >&2; exit 1
fi
command -v python3 >/dev/null || { echo "FEHLER: python3 fehlt auf dem Host (für das Dateiprotokoll)." >&2; exit 1; }
# Der Dienst prüft die Signatur jedes Updates selbst. Kann der Host das nicht, lehnte er später jeden Auftrag ab.
python3 -I "$HIER/update_pruefen.py" selbsttest || { echo "FEHLER: Der Update-Dienst wird nicht eingerichtet." >&2; exit 1; }
if ! grep -q '^RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay' "$ORDNER/.env" 2>/dev/null; then
  echo "HINWEIS: In $ORDNER/.env steht noch kein fertiges Abbild (RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay:…)."
  echo "         Der Dienst wird eingerichtet, lehnt Aufträge aber ab, bis der Umstieg erledigt ist (README → Docker)."
fi
chmod 755 "$SKRIPT"
sed -e "s|@SKRIPT@|$SKRIPT|g" -e "s|@ORDNER@|$ORDNER|g" "$HIER/exo-smtp-relay-docker-update.service" > "$UNIT"
systemctl daemon-reload
systemctl enable exo-smtp-relay-docker-update.service
# Neu starten: Ein bereits laufender Dienst arbeitet sonst weiter mit der alten Fassung des Skripts.
systemctl restart exo-smtp-relay-docker-update.service
systemctl --no-pager status exo-smtp-relay-docker-update.service | head -n 5 || true
echo "Eingerichtet für $ORDNER. Die Oberfläche (Aktualisierung) zeigt den Knopf, sobald der Dienst sich meldet."
