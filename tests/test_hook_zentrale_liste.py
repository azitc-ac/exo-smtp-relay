"""commit-msg-Hook: Geschützte Begriffe der zentralen Liste halten schon den Commit auf, nicht erst den Push.

Die Ausgabe nennt nie den Begriff.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Entwickler-Hook, braucht bash")
HOOKS = Path(__file__).resolve().parent.parent / "tools" / "hooks"
WORT = "Zorkmuehle"


def _lauf(tmp_path, inhalt="harmlos\n", nachricht="Ordentliche Nachricht", zentral="zorkm(ue|ü)hle\n", lokal="anderes\n",
          datei="datei.txt", hooks=HOOKS, ablage=None):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / datei).write_text(inhalt, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    (repo / "tools").mkdir()
    shutil.copytree(hooks, repo / "tools" / "hooks")
    ordner = tmp_path / (ablage or "zentral")
    if zentral is not None:
        ordner.mkdir(parents=True)
        (ordner / "begriffe.txt").write_text(zentral, encoding="utf-8")
    env = {**os.environ, "HOME": str(tmp_path), "GESCHUETZT_DIR": "" if ablage else str(ordner), "EXO_VERTRAULICH": str(tmp_path / "lokal.txt")}
    if lokal is not None:
        (tmp_path / "lokal.txt").write_text(lokal, encoding="utf-8")
    msg = tmp_path / "msg"
    msg.write_text(nachricht + "\n", encoding="utf-8")
    r = subprocess.run(["bash", str(hooks / "commit-msg"), str(msg)], cwd=repo, env=env, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def test_begriff_der_zentralen_liste_wird_abgelehnt(tmp_path, lokal=None):
    code, aus = _lauf(tmp_path, nachricht=f"Anpassung für {WORT.upper()}", lokal=lokal)
    assert code == 1 and "Commit-Nachricht" in aus and WORT.lower() not in aus.lower()


def test_stelle_im_inhalt_ohne_den_begriff(tmp_path):
    code, aus = _lauf(tmp_path, inhalt=f"eins\nzwei\nbei {WORT}\n")
    assert code == 1 and "datei.txt, Zeile(n): 3" in aus and WORT.lower() not in aus.lower()


def test_begriff_im_dateinamen(tmp_path):
    code, aus = _lauf(tmp_path, datei=f"{WORT}.txt", inhalt=f"{WORT}\n")
    assert code == 1 and "Dateinamen" in aus and "Zeile(n): 1" in aus and WORT.lower() not in aus.lower()


def test_sauberer_commit_geht_durch(tmp_path):
    assert _lauf(tmp_path)[0] == 0


def test_kommentare_der_liste_und_der_nachricht_zaehlen_nicht(tmp_path):
    assert _lauf(tmp_path, zentral=f"# {WORT}\nxyzzy\n", nachricht=f"Sauber\n# {WORT}", inhalt=f"{WORT}\n")[0] == 0


@pytest.mark.parametrize("zentral, hinweis", [(None, "FEHLT"), ("", "FEHLT"), ("# nur Kommentar\n", "FEHLT"), ("a(\n", "NICHT LESBAR")])
def test_fehlende_oder_kaputte_liste_warnt_laut(tmp_path, zentral, hinweis):
    code, aus = _lauf(tmp_path, zentral=zentral, nachricht=WORT)
    assert code == 0 and hinweis in aus


def test_gegenprobe_ohne_die_zentrale_liste_ginge_der_commit_durch(tmp_path):
    hooks = tmp_path / "hooks"
    shutil.copytree(HOOKS, hooks)
    quelle = (hooks / "commit-msg").read_text(encoding="utf-8")
    zeile = 'exec "$(git rev-parse --show-toplevel)/tools/hooks/begriffe_zentral" "$1"\n'
    assert quelle.count(zeile) == 1
    (hooks / "commit-msg").write_text(quelle.replace(zeile, ""), encoding="utf-8")
    (tmp_path / "a").mkdir()
    assert _lauf(tmp_path / "a", nachricht=WORT, hooks=hooks)[0] == 0


@pytest.mark.parametrize("ablage", ["kopie/_geschuetzt", ".werkzeug/repos/kopie/_geschuetzt"])
def test_liste_wird_im_heimatverzeichnis_gefunden(tmp_path, ablage):
    assert _lauf(tmp_path, nachricht=WORT, ablage=ablage)[0] == 1
