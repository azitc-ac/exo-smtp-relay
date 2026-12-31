#!/bin/sh
# Repo-Hooks aktivieren: legt in .git/hooks DIESES Repositorys je Hook einen Aufrufer an, der die versionierte Fassung
# unter tools/hooks/ ausführt. Einmal je Arbeitskopie:
#
#     sh tools/hooks/installieren.sh
#
# pre-push:   vor jedem Fassungs-Tag VERSION und Abnahme der Durchsicht (tools/tag_sperre.py); vor einem Stable-Tag
#             zusätzlich der Echtlauf-Beleg (der Release-Lauf prüft beides ohnehin verbindlich)
# commit-msg: keine geschützten Begriffe in Nachricht und Inhalt
#
# Der Ordner kommt aus --git-common-dir, nicht aus --git-path: Ist für alle Repositorys ein gemeinsamer Hook-Ordner
# eingestellt, nennt --git-path DIESEN, und das Skript überschriebe Hooks, die ihm nicht gehören. In dem Fall muss der
# gemeinsame Hook den des Repositorys aufrufen.
set -e
cd "$(git rev-parse --show-toplevel)"
ziel="$(cd "$(git rev-parse --git-common-dir)" && pwd)/hooks"
mkdir -p "$ziel"
for hook in pre-push commit-msg; do
    datei="$ziel/$hook"
    if [ -e "$datei" ] && ! grep -q "tools/hooks/" "$datei"; then
        echo "nicht überschrieben (fremder Hook): $datei" >&2
        exit 1
    fi
    printf '#!/bin/sh\nexec "$(git rev-parse --show-toplevel)/tools/hooks/%s" "$@"\n' "$hook" > "$datei"
    chmod +x "$datei"
    echo "installiert: $datei"
done
