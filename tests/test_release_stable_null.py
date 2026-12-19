"""Stable-Fassungen heißen X.Y.0: `release.py kanal` weist einen Stable-Tag vX.Y.Z mit Z ungleich 0 ab, bevor irgendetwas
gebaut oder veröffentlicht wird. Beta-Tags behalten jede Nummer."""
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "tools"))
sys.path.insert(0, str(WURZEL / "app"))

import release  # noqa: E402


def _kanal(monkeypatch, tmp_path, tag, version):
    import echtlauf_beleg
    (tmp_path / "VERSION").write_text(version + "\n", encoding="utf-8")
    monkeypatch.setattr(release, "WURZEL", tmp_path)
    (tmp_path / "CHANGELOG.md").write_text(f"# Changelog\n\n## {version} — 2026-01-01 — Test\n\n- **Behoben: x.**\n", encoding="utf-8")
    monkeypatch.setattr(echtlauf_beleg, "CHANGELOG", tmp_path / "CHANGELOG.md")      # kein „Neu“: ohne Belege erfüllt
    monkeypatch.setattr(echtlauf_beleg, "BELEGE", tmp_path / "echtlaeufe.tsv")
    return release.kanal(tag)


@pytest.mark.parametrize("version", ["0.4.0", "1.0.0", "0.5.0", "12.30.0"])
def test_stable_mit_null_hinten_wird_angenommen(monkeypatch, tmp_path, capsys, version):
    assert _kanal(monkeypatch, tmp_path, "v" + version, version) == 0
    assert "kanal=stable" in capsys.readouterr().out


@pytest.mark.parametrize("version", ["0.4.1", "0.3.27", "1.0.3", "0.4.10"])
def test_stable_mit_anderer_endnummer_wird_abgewiesen_auch_wenn_version_passt(monkeypatch, tmp_path, capsys, version):
    assert _kanal(monkeypatch, tmp_path, "v" + version, version) == 1
    assert "X.Y.0" in capsys.readouterr().err


@pytest.mark.parametrize("version", ["0.4.1-beta", "0.4.0-beta", "0.3.27-beta.2", "0.5.7-beta"])
def test_beta_behaelt_jede_nummer(monkeypatch, tmp_path, capsys, version):
    assert _kanal(monkeypatch, tmp_path, "v" + version, version) == 0
    assert "kanal=beta" in capsys.readouterr().out


def test_der_release_lauf_ruft_die_pruefung_vor_dem_bauen(tmp_path):
    """Die Sperre wirkt nur, wenn der Workflow `release.py kanal` wirklich zuerst aufruft."""
    wf = (WURZEL / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "release.py kanal" in wf
