"""Sperre vor dem Push eines Fassungs-Tags: ohne Abnahme der Durchsicht oder mit falscher VERSION kein Tag.

Der Release-Lauf bricht ohne docs/durchsicht/<Fassung>.txt ab, aber erst nach dem Push; das Tag ist dann vergeben.
Geprüft wird der versionierte Hook selbst, in einem eigenen kleinen Repository mit Kopien der Werkzeuge.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parents[1]
NULL = "0" * 40


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "tools" / "hooks").mkdir(parents=True)
    for f in ("tools/tag_sperre.py", "tools/durchsicht_gate.py", "tools/echtlauf_beleg.py", "tools/hooks/pre-push"):
        shutil.copy(WURZEL / f, r / f)
    (r / "docs" / "durchsicht").mkdir(parents=True)
    _git(r, "init", "-q")
    _git(r, "-c", "user.name=t", "-c", "user.email=t@firma.at", "commit", "-q", "--allow-empty", "-m", "leer")
    return r


def _commit(repo: Path, version: str, abnahme: bool) -> str:
    (repo / "VERSION").write_text(version + "\n")
    datei = repo / "docs" / "durchsicht" / f"{version}.txt"
    if abnahme:
        datei.write_text("")
    elif datei.exists():
        datei.unlink()
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@firma.at", "commit", "-q", "-m", version)
    return _git(repo, "rev-parse", "HEAD")


def _push(repo: Path, tag: str, sha: str, vermerke: Path | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "DURCHSICHT_VERMERKE"}
    if vermerke is not None:
        env["DURCHSICHT_VERMERKE"] = str(vermerke)
    return subprocess.run(["sh", str(repo / "tools" / "hooks" / "pre-push"), "origin", "x"], cwd=repo, env=env,
                          input=f"refs/tags/{tag} {sha} refs/tags/{tag} {NULL}\n", capture_output=True, text=True)


def test_ohne_abnahme_kein_tag(repo, tmp_path):
    sha = _commit(repo, "0.9.1-beta.2", abnahme=False)
    r = _push(repo, "v0.9.1-beta.2", sha, tmp_path)
    assert r.returncode == 1 and "docs/durchsicht/0.9.1-beta.2.txt fehlt" in r.stderr


def test_version_muss_zum_tag_passen(repo, tmp_path):
    sha = _commit(repo, "0.9.1-beta.2", abnahme=True)
    r = _push(repo, "v0.9.1-beta.3", sha, tmp_path)
    assert r.returncode == 1 and "VERSION am Commit" in r.stderr


def test_ohne_ordner_der_vermerke_kein_tag(repo):
    sha = _commit(repo, "0.9.1-beta.2", abnahme=True)
    r = _push(repo, "v0.9.1-beta.2", sha, None)
    assert r.returncode == 1 and "Vermerke" in r.stderr


def test_mit_abnahme_und_vermerken_geht_das_tag(repo, tmp_path):
    sha = _commit(repo, "0.9.1-beta.2", abnahme=True)
    r = _push(repo, "v0.9.1-beta.2", sha, tmp_path)
    assert r.returncode == 0, r.stderr


def test_geprueft_wird_der_getaggte_commit_nicht_der_arbeitsbaum(repo, tmp_path):
    alt = _commit(repo, "0.9.1-beta.2", abnahme=False)
    _commit(repo, "0.9.1-beta.2", abnahme=True)
    r = _push(repo, "v0.9.1-beta.2", alt, tmp_path)
    assert r.returncode == 1 and "fehlt am Commit" in r.stderr


def test_branch_push_und_tag_loeschen_bleiben_frei(repo, tmp_path):
    sha = _commit(repo, "0.9.1-beta.2", abnahme=False)
    for zeile in (f"refs/heads/main {sha} refs/heads/main {NULL}\n",
                  f"(delete) {NULL} refs/tags/v0.9.1-beta.2 {sha}\n"):
        r = subprocess.run(["sh", str(repo / "tools" / "hooks" / "pre-push"), "origin", "x"], cwd=repo,
                           input=zeile, capture_output=True, text=True)
        assert r.returncode == 0, (zeile, r.stderr)
