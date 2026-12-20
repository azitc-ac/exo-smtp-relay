"""Echtlauf-Beleg vor einer Stable-Fassung: Jede neue Hauptfunktion braucht vor dem Stable-Tag einen Beleg (Belegordner aus ECHTLAUF_BELEGE).

Diese Tests MÜSSEN fehlschlagen, wenn:
  - ein Stable-Tag ohne Beleg für einen Eintrag „Neu“ durchginge,
  - ein ungültiger Beleg (Ergebnis nicht „bestanden“, ohne Datum, Umgebung oder Fundstelle) zählte,
  - ein Eintrag „Neu“ aus einer Beta vor der Stable übersehen würde,
  - die Neu-Einträge VOR der letzten Stable fälschlich mitgeprüft würden,
  - die volle Sperre ohne die Umgebungsvariable grün würde,
  - ein fehlendes oder nach den Belegen geändertes Siegel durchginge,
  - der Release-Lauf `release.py kanal` (und damit die Prüfung) nicht zuerst aufriefe.
"""
import re
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "tools"))
sys.path.insert(0, str(WURZEL / "app"))

import echtlauf_beleg as eb  # noqa: E402
import release  # noqa: E402

CHANGELOG = """# Changelog

## 0.7.0 — 2027-01-10 — Stable
- **Behoben: Kleinkram.**

## 0.6.1-beta — 2027-01-05 — B
- **Neu (Windows): Der Dienst startet schneller.** Text.
- **Behoben: etwas.**

## 0.6.0-beta — 2027-01-01 — A
- **Neu: Sende-Identitäten für Geräte mit Login.** Text.

## 0.5.0 — 2026-12-01 — Alte Stable
- **Neu: Etwas, das schon belegt veröffentlicht wurde.** Text.
"""

KOPF = "# Kopf\n"
ZEILE_A = "Sende-Identitäten\t2027-01-08\tWindows Server 2025\tbestanden\tMessprotokoll 1\n"
ZEILE_B = "Dienst startet schneller\t2027-01-09\tPi, Docker\tbestanden\tmessung.txt\n"


def test_ohne_belege_fehlen_beide_neuen_funktionen_aber_nicht_die_der_alten_stable():
    fehlt = eb.pruefen(CHANGELOG, KOPF, "0.7.0")
    assert len(fehlt) == 2
    assert any("Sende-Identitäten" in z for z in fehlt) and any("startet schneller" in z for z in fehlt)
    assert not any("schon belegt" in z for z in fehlt)        # vor der letzten Stable


def test_mit_belegen_ist_alles_gut():
    assert eb.pruefen(CHANGELOG, KOPF + ZEILE_A + ZEILE_B, "0.7.0") == []


def test_ein_fehlender_beleg_wird_genannt():
    fehlt = eb.pruefen(CHANGELOG, KOPF + ZEILE_A, "0.7.0")
    assert len(fehlt) == 1 and fehlt[0].startswith("0.6.1-beta:") and "startet schneller" in fehlt[0]


@pytest.mark.parametrize("zeile", [
    "Sende-Identitäten\t2027-01-08\tWindows\tgescheitert\tMessprotokoll 2\n",       # nicht bestanden
    "Sende-Identitäten\t8.1.2027\tWindows\tbestanden\tMessprotokoll 2\n",           # kein ISO-Datum
    "Sende-Identitäten\t2027-01-08\t\tbestanden\tMessprotokoll 2\n",                # ohne Umgebung
    "Sende-Identitäten\t2027-01-08\tWindows\tbestanden\t\n",               # ohne Fundstelle
    "Sende\t2027-01-08\tWindows\tbestanden\tMessprotokoll 2\n",                     # Name zu kurz
])
def test_ein_ungueltiger_beleg_zaehlt_nicht(zeile):
    fehlt = eb.pruefen(CHANGELOG, KOPF + zeile + ZEILE_B, "0.7.0")
    assert len(fehlt) == 1 and "Sende-Identitäten" in fehlt[0]


def test_betas_werden_nicht_geprueft():
    assert eb.pruefen(CHANGELOG, KOPF, "0.6.1-beta") == []


def test_ohne_abschnitt_der_stable_zaehlen_alle_betas_bis_zur_letzten_stable():
    ohne = CHANGELOG.split("## 0.6.1-beta")[1]
    fehlt = eb.pruefen("# Changelog\n\n## 0.6.1-beta" + ohne, KOPF, "0.7.0")
    assert len(fehlt) == 2


@pytest.fixture
def ablage(monkeypatch, tmp_path):
    """Ein Arbeitsbaum mit Changelog, Siegelordner und (noch leerem) Belegordner."""
    (tmp_path / "VERSION").write_text("0.7.0\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    ordner = tmp_path / "belege"
    ordner.mkdir()
    monkeypatch.setattr(release, "WURZEL", tmp_path)
    monkeypatch.setattr(eb, "CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(eb, "BELEGE", tmp_path / "nicht-da.tsv")
    monkeypatch.setattr(eb, "SIEGEL", tmp_path / "siegel")
    monkeypatch.setenv(eb.ORDNER_VARIABLE, str(ordner))
    return ordner


def test_ohne_die_variable_ist_die_sperre_rot_nicht_still_gruen(ablage, monkeypatch, capsys):
    monkeypatch.delenv(eb.ORDNER_VARIABLE)
    assert eb.main(["x", "0.7.0"]) == 1
    assert eb.ORDNER_VARIABLE in capsys.readouterr().err
    monkeypatch.setenv(eb.ORDNER_VARIABLE, str(ablage / "gibt-es-nicht"))
    assert eb.main(["x", "0.7.0"]) == 1


def test_fehlt_ein_beleg_ist_die_sperre_rot(ablage, capsys):
    (ablage / "a.tsv").write_text(KOPF + ZEILE_A, encoding="utf-8")
    assert eb.main(["x", "0.7.0"]) == 1
    assert "startet schneller" in capsys.readouterr().err
    assert eb.main(["x", "siegel", "0.7.0"]) == 1, "ohne vollständige Belege kein Siegel"


def test_belege_aus_mehreren_dateien_zaehlen_und_das_siegel_schliesst_die_sperre(ablage):
    (ablage / "a.tsv").write_text(KOPF + ZEILE_A, encoding="utf-8")
    (ablage / "b.tsv").write_text(KOPF + ZEILE_B, encoding="utf-8")
    assert eb.main(["x", "0.7.0"]) == 1, "Belege vollständig, aber das Siegel fehlt"
    assert eb.main(["x", "siegel", "0.7.0"]) == 0
    assert eb.main(["x", "0.7.0"]) == 0
    text = (eb.SIEGEL / "0.7.0.txt").read_text(encoding="utf-8")
    assert re.fullmatch(r"0\.7\.0 [0-9a-f]{64}\n", text)
    assert "Messprotokoll" not in text and "Windows" not in text, "das Siegel enthält keine Belegdaten"


def test_ein_nach_dem_siegel_geaenderter_beleg_macht_es_ungueltig(ablage):
    (ablage / "a.tsv").write_text(KOPF + ZEILE_A + ZEILE_B, encoding="utf-8")
    assert eb.main(["x", "siegel", "0.7.0"]) == 0
    (ablage / "a.tsv").write_text(KOPF + ZEILE_A.replace("Messprotokoll 1", "Messprotokoll 2") + ZEILE_B, encoding="utf-8")
    assert eb.main(["x", "0.7.0"]) == 1


def test_die_oeffentliche_pruefung_braucht_nur_das_siegel(ablage, monkeypatch, capsys):
    monkeypatch.delenv(eb.ORDNER_VARIABLE)
    assert eb.main(["x", "oeffentlich", "0.7.0"]) == 1
    assert "docs/echtlauf/0.7.0.txt" in capsys.readouterr().err
    eb.SIEGEL.mkdir()
    (eb.SIEGEL / "0.7.0.txt").write_text("0.7.0 " + "ab" * 32 + "\n", encoding="utf-8")
    assert eb.main(["x", "oeffentlich", "0.7.0"]) == 0
    (eb.SIEGEL / "0.7.0.txt").write_text("0.7.0 zu-kurz\n", encoding="utf-8")
    assert eb.main(["x", "oeffentlich", "0.7.0"]) == 1, "nur eine echte Prüfsumme zählt"


def test_fassung_ohne_neue_hauptfunktion_braucht_weder_belege_noch_siegel(ablage, monkeypatch):
    (ablage.parent / "CHANGELOG.md").write_text("# Changelog\n\n## 0.7.0 — 2027-01-10 — Stable\n- **Behoben: x.**\n", encoding="utf-8")
    monkeypatch.delenv(eb.ORDNER_VARIABLE)
    assert eb.main(["x", "0.7.0"]) == 0 and eb.main(["x", "oeffentlich", "0.7.0"]) == 0


def test_tag_ohne_beleg_wird_vom_release_werkzeug_abgewiesen(ablage, monkeypatch, capsys):
    # Release-Lauf ohne Belegordner: nur die öffentliche Prüfung des Siegels — ohne Siegel kein Stable.
    monkeypatch.delenv(eb.ORDNER_VARIABLE)
    assert release.kanal("v0.7.0") == 1
    assert "Siegel" in capsys.readouterr().err
    # Mit dem Belegordner die volle Sperre.
    monkeypatch.setenv(eb.ORDNER_VARIABLE, str(ablage))
    assert release.kanal("v0.7.0") == 1
    assert "Kein Echtlauf-Beleg" in capsys.readouterr().err
    (ablage / "a.tsv").write_text(KOPF + ZEILE_A + ZEILE_B, encoding="utf-8")
    assert eb.main(["x", "siegel", "0.7.0"]) == 0
    assert release.kanal("v0.7.0") == 0
    assert "kanal=stable" in capsys.readouterr().out
    monkeypatch.delenv(eb.ORDNER_VARIABLE)
    assert release.kanal("v0.7.0") == 0, "der Release-Lauf sieht das Siegel"


def test_der_release_lauf_ruft_kanal_vor_dem_bauen_auf():
    wf = (WURZEL / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    pakete = wf.split("  offline:")[0]
    assert "python tools/release.py kanal" in pakete
    assert pakete.index("release.py kanal") < pakete.index("release.py bauen")


def test_die_belegdatei_und_der_hook_sind_da():
    assert (WURZEL / "tools" / "echtlaeufe.tsv").exists()
    hook = (WURZEL / "tools" / "hooks" / "pre-push").read_text(encoding="utf-8")
    assert "echtlauf_beleg.py" in hook and "refs/tags/v" in hook
