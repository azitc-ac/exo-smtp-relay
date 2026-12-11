"""Doku folgt dem Stand (tools/doku_folgt_stand.py): Jeder Eintrag Neu/Geändert/Entfernt der letzten Fassungen steht in
README oder docs. Der Test läuft gegen das echte Repo und mit Gegenproben gegen erfundene Texte."""
import importlib.util
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("doku_folgt_stand", WURZEL / "tools" / "doku_folgt_stand.py")
dfs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dfs)

LOG = """# Changelog

## 9.9.9-beta — 2026-01-01 — Test

- **Neu: Zwiebelschalenprüfung.** Der Wert `ZWIEBEL_SCHALE` steuert sie.
- **Behoben: Etwas anderes, das nicht zählt.**
- **Geändert: Kurz.** Nichts Langes, kein Begriff.

**Zu tun:** nichts.

## 9.9.8-beta — 2025-12-01 — Alt

- **Entfernt: Uraltfunktion mit Backtick `ALT_SCHALTER`.**
"""


def test_das_echte_repo_ist_dokumentiert():
    aus = WURZEL / "docs" / "doku_ausnahmen.txt"
    fehler = dfs.pruefen((WURZEL / "CHANGELOG.md").read_text(encoding="utf-8"), dfs.doku_text(),
                         aus.read_text(encoding="utf-8") if aus.is_file() else "")
    assert fehler == [], fehler


def test_eintraege_nur_neu_geaendert_entfernt_und_nur_die_letzten_fassungen():
    e = dfs.eintraege(LOG, 1)
    assert [x["art"] for x in e] == ["Neu", "Geändert"] and all(x["fassung"] == "9.9.9-beta" for x in e)
    assert len(dfs.eintraege(LOG, 2)) == 3


def test_fehlendes_schlagwort_in_der_doku_wird_rot():
    f = dfs.pruefen(LOG, "nichts passendes hier", fassungen=1)
    assert any("Zwiebelschalenprüfung" in x and "nichts davon steht" in x for x in f), f
    assert any("kein Schlagwort" in x for x in f), f


def test_vorkommen_in_der_doku_macht_gruen_gegenprobe():
    doku = "Die Einstellung zwiebel_schale steuert die zwiebelschalenprüfung. Ein ALT_SCHALTER."
    f = dfs.pruefen(LOG, doku, fassungen=2)
    assert f == [x for x in f if "kein Schlagwort" in x], f        # nur der Eintrag ohne jedes Schlagwort bleibt


def test_ausnahme_mit_begruendung_gilt_ohne_begruendung_ist_sie_ein_fehler():
    mit = "9.9.9-beta | Geändert: Kurz | rein redaktionell, kein Betreiberthema"
    f = dfs.pruefen(LOG, "zwiebel_schale", mit, fassungen=1)
    assert f == [], f
    ohne = "9.9.9-beta | Geändert: Kurz | ok"
    f = dfs.pruefen(LOG, "zwiebel_schale", ohne, fassungen=1)
    assert any("Begründung" in x for x in f) and any("kein Schlagwort" in x for x in f), f


ZAHL_LOG = """# Changelog

## 9.9.9-beta — 2026-01-01 — Test

- **Geändert: Packen.** Die Dateien sind etwa ein Zehntel so groß.
- **Behoben: Tempo.** Der Lauf ist ca. 5 Sekunden schneller (gemessen).
- **Neu: Maß.** Faktor 3 weniger, gerechnet. Siehe `PACKEN`.
"""


def test_ungefaehre_zahl_ohne_beleg_wird_rot_mit_beleg_gruen_gegenprobe():
    f = dfs.pruefen(ZAHL_LOG, "packen tempo", fassungen=1)
    zahl = [x for x in f if "ohne „gemessen“" in x]
    assert len(zahl) == 1 and "etwa ein Zehntel" in zahl[0], f      # nur der Eintrag ohne Beleg


def test_zahl_ohne_beleg_darf_mit_begruendeter_ausnahme_stehen():
    aus = "9.9.9-beta | Geändert: Packen | alter ausgelieferter Text, wird berichtigt"
    f = dfs.pruefen(ZAHL_LOG, "packen tempo", aus, fassungen=1)
    assert not any("ohne „gemessen“" in x for x in f), f
