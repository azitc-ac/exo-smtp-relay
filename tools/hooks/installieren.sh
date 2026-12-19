#!/bin/sh
# Kopiert den pre-push-Hook (Echtlauf-Beleg) nach .git/hooks. Liest dieses Repo seine Hooks aus einem anderen Ordner, den Hook dort
# aufrufen lassen; der Release-Lauf prüft Echtlauf-Beleg ohnehin verbindlich.
set -e
wurzel="$(git rev-parse --show-toplevel)"
cp "$wurzel/tools/hooks/pre-push" "$(git rev-parse --git-path hooks)/pre-push"
chmod +x "$(git rev-parse --git-path hooks)/pre-push"
echo "pre-push-Hook installiert."
