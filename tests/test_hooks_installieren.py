"""tools/hooks/installieren.sh schreibt nur in das eigene Repository.

Nutzt ein Rechner einen gemeinsamen Hook-Ordner für alle Repositorys, dürfen die Hooks darin nicht überschrieben werden:
Sie gelten für alle Projekte, und ihr Ausfall fällt niemandem auf.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Entwickler-Hook, braucht sh")
HOOKS = Path(__file__).resolve().parent.parent / "tools" / "hooks"
FREMD = "#!/bin/sh\necho gemeinsamer Hook\n"


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "tools").mkdir(parents=True)
    shutil.copytree(HOOKS, r / "tools" / "hooks")
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    gemeinsam = tmp_path / "gemeinsam"
    gemeinsam.mkdir()
    for h in ("pre-push", "commit-msg"):
        (gemeinsam / h).write_text(FREMD)
    return r, gemeinsam


def _installieren(r, gemeinsam=None, ordner="."):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    if gemeinsam:
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0=str(gemeinsam))
    return subprocess.run(["sh", str(r / "tools" / "hooks" / "installieren.sh")], cwd=r / ordner, env=env,
                          capture_output=True, text=True)


@pytest.mark.parametrize("ordner", [".", "tools"])
def test_gemeinsamer_hook_ordner_bleibt_unberuehrt(repo, ordner):
    r, gemeinsam = repo
    e = _installieren(r, gemeinsam, ordner)
    assert e.returncode == 0, e.stderr
    assert {p.read_text() for p in gemeinsam.iterdir()} == {FREMD}
    for h in ("pre-push", "commit-msg"):
        eigener = r / ".git" / "hooks" / h
        assert f"tools/hooks/{h}" in eigener.read_text() and os.access(eigener, os.X_OK)


def test_fremder_hook_im_repository_wird_nicht_ersetzt(repo):
    r, _ = repo
    (r / ".git" / "hooks").mkdir(exist_ok=True)
    (r / ".git" / "hooks" / "commit-msg").write_text(FREMD)
    e = _installieren(r)
    assert e.returncode == 1 and "fremder Hook" in e.stderr
    assert (r / ".git" / "hooks" / "commit-msg").read_text() == FREMD


def test_zweimal_installieren_ist_erlaubt(repo):
    r, _ = repo
    assert _installieren(r).returncode == 0 and _installieren(r).returncode == 0
