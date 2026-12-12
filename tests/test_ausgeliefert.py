"""Jeder Pfad ist als ausgeliefert oder nicht ausgeliefert eingeordnet (tools/ausgeliefert.py), und
Pakete, Abbild und compose greifen nur auf Ausgeliefertes zu. Grundlage der Regel: neue Fassung
und CHANGELOG-Eintrag nur für Änderungen, die Betreiber erreichen."""
from __future__ import annotations

import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "tools"))
sys.path.insert(0, str(WURZEL / "app"))

import ausgeliefert as ag  # noqa: E402
import update_paket as up  # noqa: E402


def _git_pfade() -> list[str]:
    try:
        aus = subprocess.run(["git", "-C", str(WURZEL), "ls-files"], capture_output=True, text=True,
                             check=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        pytest.skip("kein Git-Arbeitsbaum")
    return [p for p in aus.splitlines() if p]


def test_jeder_pfad_ist_eingeordnet():
    assert not ag.nicht_eingeordnet(_git_pfade()), \
        "neuer Pfad: in tools/ausgeliefert.py als ausgeliefert oder nicht ausgeliefert eintragen"
    assert not ag.AUSGELIEFERT & ag.NICHT_AUSGELIEFERT


def test_pakete_enthalten_nur_ausgeliefertes(tmp_path):
    assert set(up.PAKET_INHALT) - {up.OFFLINE} <= ag.AUSGELIEFERT
    version = (WURZEL / "VERSION").read_text(encoding="utf-8").strip()
    pakete = up.bauen(WURZEL, tmp_path, version, zeit=up.ZEIT_MIN)
    for p in pakete:
        if p.name.endswith(".zip"):
            namen = zipfile.ZipFile(p).namelist()
        else:
            with tarfile.open(p) as t:
                namen = t.getnames()
        oben = {n.split("/", 2)[1] for n in namen if n.count("/") >= 1 and n.split("/", 2)[1]}
        assert oben and oben <= ag.AUSGELIEFERT, (p.name, oben - ag.AUSGELIEFERT)


def test_abbild_und_compose_greifen_nur_auf_ausgeliefertes_zu():
    df = (WURZEL / "Dockerfile").read_text(encoding="utf-8")
    quellen = set()
    for zeile in re.findall(r"^(?:COPY|ADD)\s+(?!--from)(.+)$", df, flags=re.M):
        teile = [t for t in zeile.split() if not t.startswith("--")]
        quellen |= {ag.oberster(t) for t in teile[:-1]}
    assert quellen and quellen <= ag.AUSGELIEFERT, quellen - ag.AUSGELIEFERT
    compose = (WURZEL / "docker-compose.yml").read_text(encoding="utf-8")
    kontexte = {ag.oberster(k.removeprefix("./")) or "." for k in re.findall(r"^\s+build:\s*(\S+)", compose, flags=re.M)}
    assert kontexte and kontexte - {"."} <= ag.AUSGELIEFERT, kontexte


@pytest.mark.parametrize("geaendert, ok", [
    (["tests/test_x.py", "VERSION", "CHANGELOG.md"], False),          # nur Tests: keine Fassung
    ([".github/workflows/ci.yml", "docs/a.md", "VERSION"], False),
    (["app/main.py", "tests/test_x.py", "VERSION", "CHANGELOG.md"], True),
    (["mta/Dockerfile", "VERSION"], True),
    (["neuer_ordner/x", "app/main.py"], False),                       # nicht eingeordnet
])
def test_release_braucht_ausgeliefertes(geaendert, ok):
    assert (ag.release_pruefen(geaendert) is None) is ok


def test_release_lauf_prueft_vor_dem_bauen():
    wf = (WURZEL / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    pakete = wf.split("\n  pakete:", 1)[1].split("\n  offline:", 1)[0]
    assert "python tools/ausgeliefert.py release" in pakete
    assert "fetch-depth: 0" in pakete, "ohne Geschichte kein voriger Tag zum Vergleich"
    assert pakete.index("tools/ausgeliefert.py release") < pakete.index("release.py bauen")


# ── Beförderung einer Beta zur Stable: Vergleich im echten Git-Verlauf ───────

def _repo(tmp_path, monkeypatch):
    """Kleines Git-Verzeichnis; Zeitstempel je Commit verschieden, damit die Reihenfolge der Tags eindeutig ist."""
    import os
    umgebung = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    zaehler = [0]

    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, env=umgebung, timeout=60)

    def aendern(dateien: dict[str, str], tag: str):
        zaehler[0] += 1
        for name, inhalt in dateien.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(inhalt, encoding="utf-8")
        git("add", "-A")
        umgebung["GIT_COMMITTER_DATE"] = umgebung["GIT_AUTHOR_DATE"] = f"2026-12-12T10:00:0{zaehler[0]}"
        git("commit", "-q", "-m", f"c{zaehler[0]}")
        git("tag", tag)

    git("init", "-q")
    monkeypatch.setattr(ag, "WURZEL", tmp_path)
    return aendern


def test_stable_vergleicht_mit_der_vorigen_stable_nicht_mit_der_beta_derselben_nummer(tmp_path, monkeypatch):
    aendern = _repo(tmp_path, monkeypatch)
    aendern({"VERSION": "0.1.0", "app/main.py": "a"}, "v0.1.0")
    aendern({"VERSION": "0.1.1-beta", "app/main.py": "b"}, "v0.1.1-beta")
    aendern({"VERSION": "0.1.1", "CHANGELOG.md": "x"}, "v0.1.1")           # Beförderung: nur VERSION und CHANGELOG
    assert ag.voriger_tag("v0.1.1") == "v0.1.0"
    assert ag.main(["release", "v0.1.1"]) == 0


def test_beta_ohne_ausgeliefertes_wird_weiter_abgewiesen(tmp_path, monkeypatch):
    aendern = _repo(tmp_path, monkeypatch)
    aendern({"VERSION": "0.1.0", "app/main.py": "a"}, "v0.1.0")
    aendern({"VERSION": "0.1.1-beta", "app/main.py": "b"}, "v0.1.1-beta")
    aendern({"VERSION": "0.1.2-beta", "tools/x.py": "c"}, "v0.1.2-beta")
    assert ag.voriger_tag("v0.1.2-beta") == "v0.1.1-beta"
    assert ag.main(["release", "v0.1.2-beta"]) == 1


def test_stable_ohne_ausgeliefertes_seit_der_vorigen_stable_wird_abgewiesen(tmp_path, monkeypatch):
    aendern = _repo(tmp_path, monkeypatch)
    aendern({"VERSION": "0.1.0", "app/main.py": "a"}, "v0.1.0")
    aendern({"VERSION": "0.1.1-beta", "tools/x.py": "b"}, "v0.1.1-beta")
    aendern({"VERSION": "0.1.1", "CHANGELOG.md": "x"}, "v0.1.1")
    assert ag.main(["release", "v0.1.1"]) == 1
