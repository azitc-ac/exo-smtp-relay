#!/bin/sh
# Führt die Schritte der CI (Job „Tests und Prüfskripte“) vor dem Push lokal aus und wertet JEDEN Exit-Code aus.
# Ergebnis am Ende: eine Zeile je Schritt; Exit 0 nur, wenn alle bestanden sind.
#   tools/vorab_pruefen.sh            alles, einschließlich der ganzen Testsuite
#   tools/vorab_pruefen.sh --schnell  ohne Testsuite (nur die Prüfskripte)
# Einmalig: .venv/bin/python -m pip install bandit==1.9.4 ruff==0.17.4 pip-audit==2.10.1 (Fassungen wie in ci.yml)
cd "$(dirname "$0")/.." || exit 2
PY="${PY:-.venv/bin/python}"
LOG="${TMPDIR:-/tmp}/vorab_pruefen.$$"
mkdir -p "$LOG"
ergebnis=""
rot=0

schritt() {   # schritt <name> <befehl …>
    name="$1"; shift
    "$@" > "$LOG/$$.txt" 2>&1
    code=$?
    if [ "$code" -eq 0 ]; then
        ergebnis="$ergebnis\nOK     $name"
    else
        rot=1
        ergebnis="$ergebnis\nROT    $name (Exit $code)"
        tail -15 "$LOG/$$.txt"
    fi
}

schritt "bandit (hohe Schwere, hohe Sicherheit)" "$PY" -m bandit -q -r app -lll -iii
schritt "ruff (F, ohne F401/F811)" "$PY" -m ruff check app --select F --ignore F401,F811
schritt "pip-audit (Lock-Datei)" "$PY" -m pip_audit -r app/requirements.lock --require-hashes --no-deps --disable-pip --progress-spinner off
schritt "Lock: Prüfsummen" "$PY" tools/lock_hashes.py pruefen
schritt "Lock: Wheel-Abdeckung" "$PY" tools/lock_hashes.py abdeckung
schritt "Lock: Docker" "$PY" tools/lock_hashes.py pruefen-docker
schritt "Knöpfe über knopfAktion (spinnercheck)" node tools/spinnercheck.js app/webui/templates app/webui/static/common.js
schritt "Keine doppelten Skriptnamen" node tools/doppelte_skriptnamen.js app/webui
schritt "Spiegelprüfung (driftcheck)" "$PY" tools/driftcheck.py
schritt "Keine Reste von Mutationsläufen" "$PY" tools/gegenprobe.py --reste
[ -n "$VORAB_ZUSATZ" ] && schritt "Zusatzprüfung (VORAB_ZUSATZ)" sh -c "$VORAB_ZUSATZ"
# Windows: mitgeprüft, damit Lücken unter Windows vor der Windows-CI auffallen.
if command -v pwsh >/dev/null 2>&1; then
    schritt "Windows: PowerShell-Skripte parsen (pwsh)" pwsh -NoProfile -File tools/ps_parse.ps1
else
    ergebnis="$ergebnis\nHINWEIS PowerShell (pwsh) fehlt: Parse-Test der Windows-Skripte und Nachbau-Tests laufen erst in der Windows-CI"
fi
schritt "Windows: Docker gegen Windows (Abgleich, Firewall 587, Rechte)" "$PY" -m pytest -q -p no:cacheprovider tests/test_windows_abgleich.py tests/test_windows_587.py tests/test_windows_data_acl.py tests/test_windows_upgrade_meldungen.py
schritt "Release-Pakete bauen (Probe)" sh -c "$PY tools/release.py bauen '$LOG/dist-probe' && cd '$LOG/dist-probe' && shasum -a 256 -c SHA256SUMS"

if [ "$1" != "--schnell" ]; then
    # Wie in ci.yml: der Exit-Code von pytest zählt (nicht der von tee), dazu dürfen die Browser-, Knopf- und
    # DKIM-Tests nicht übersprungen sein.
    "$PY" -m pytest tests -q -p no:cacheprovider -n 4 -rs > "$LOG/pytest.log" 2>&1
    code=$?
    tail -5 "$LOG/pytest.log"
    grep -E "^(FAILED|ERROR|E  )" "$LOG/pytest.log" | cut -c1-300 | head -40      # das Protokoll ist danach weg
    if [ "$code" -eq 0 ]; then ergebnis="$ergebnis\nOK     Tests"; else rot=1; ergebnis="$ergebnis\nROT    Tests (Exit $code)"; fi
    if grep -E "SKIPPED.*(test_aktualisierung_seite|test_layout_breite|test_mobil_alle_seiten|test_kaestchen_zeile|test_spinnercheck|test_doppelte_skriptnamen|test_integritaet|test_dkim_oberflaeche)" "$LOG/pytest.log"; then
        rot=1; ergebnis="$ergebnis\nROT    Tests übersprungen, die laufen müssen (Browser/node/DKIM)"
    else
        ergebnis="$ergebnis\nOK     Browser-/Knopf-/DKIM-Tests nicht übersprungen"
    fi
fi

printf "\n== Ergebnis ==%b\n" "$ergebnis"
rm -rf "$LOG"
[ "$rot" -eq 0 ] && echo "ALLES GRÜN" || echo "ES GIBT ROTE SCHRITTE"
exit "$rot"
