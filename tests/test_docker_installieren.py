"""linux/docker-installieren.sh: Ports prüfen, Ausweichport erfragen, Override schreiben (ss und docker nachgebaut).

Diese Tests MÜSSEN fehlschlagen, wenn:
  - ein belegter Port nicht mit dem Prozess gemeldet wird,
  - unbeaufsichtigt oder ohne Antwort weitergemacht statt abgebrochen wird,
  - ein vorhandenes Override überschrieben wird,
  - das Override keine vollständige Liste mit !override enthält,
  - docker compose config vor dem Start fehlt.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import WURZEL

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Skript für Linux-Hosts (bash, ss, docker)")

SKRIPT = WURZEL / "linux" / "docker-installieren.sh"

SS = r'''#!/usr/bin/env bash
p="${@: -1}"; p="${p##*:}"
[ -f "$FAKE/ss_$p" ] && cat "$FAKE/ss_$p"
exit 0
'''
DOCKER = r'''#!/usr/bin/env bash
echo "docker $*" >> "$FAKE/aufrufe"
case "$*" in
  "compose version --short") echo "${COMPOSE_VERSION:-2.29.1}" ;;
  "compose config -q") [ -f "$FAKE/config_kaputt" ] && { echo "invalid compose" >&2; exit 1; }; exit 0 ;;
esac
exit 0
'''


@pytest.fixture
def host(tmp_path):
    ordner = tmp_path / "relay"
    (ordner / "linux").mkdir(parents=True)
    shutil.copy(SKRIPT, ordner / "linux" / "docker-installieren.sh")
    (ordner / "docker-compose.yml").write_text("services: {}\n")
    fake = tmp_path / "fake"; fake.mkdir()
    bin_ = tmp_path / "bin"; bin_.mkdir()
    for n, t in (("ss", SS), ("docker", DOCKER)):
        (bin_ / n).write_text(t); (bin_ / n).chmod(0o755)

    def lauf(antwort="", *args, env_extra=None):
        env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "FAKE": str(fake), **(env_extra or {})}
        r = subprocess.run(["bash", str(ordner / "linux" / "docker-installieren.sh"), *args], input=antwort,
                           capture_output=True, text=True, env=env, timeout=60)
        auf = (fake / "aufrufe").read_text() if (fake / "aufrufe").exists() else ""
        return r, auf

    def belegen(port, prozess):
        (fake / f"ss_{port}").write_text(f'LISTEN 0 100 0.0.0.0:{port} 0.0.0.0:* users:(("{prozess}",pid=4321,fd=7))\n')

    return {"ordner": ordner, "fake": fake, "lauf": lauf, "belegen": belegen,
            "override": ordner / "docker-compose.override.yml"}


def test_alles_frei_standardports_ohne_nachfrage(host):
    r, auf = host["lauf"]("")
    assert r.returncode == 0, r.stderr
    assert not host["override"].exists()
    assert "docker compose config -q" in auf and "docker compose up -d" in auf
    assert auf.index("config -q") < auf.index("up -d")


def test_belegter_port_nennt_prozess_fragt_und_schreibt_vollstaendige_liste(host):
    host["belegen"](587, "exim4")
    r, auf = host["lauf"]("1587\n")
    assert r.returncode == 0, r.stderr
    assert "Port 587 (Einlieferung mit Login) ist belegt von: exim4" in r.stdout
    assert "Weiche oder einen Proxy" in r.stdout and "Standardport 587 → Ausweichport" in r.stdout
    text = host["override"].read_text()
    assert "ports: !override" in text
    for zeile in ('"25:25"', '"1587:587"', '"8443:8080"', '"80:80"'):
        assert zeile in text
    assert auf.index("config -q") < auf.index("up -d")


def test_unbeaufsichtigt_bricht_ab_ohne_override_und_ohne_start(host):
    host["belegen"](25, "postfix")
    r, auf = host["lauf"]("2525\n", "--unattended")
    assert r.returncode == 1 and "belegt von: postfix" in r.stdout
    assert "keinen Ausweichport" in r.stderr
    assert not host["override"].exists() and "up -d" not in auf


def test_ohne_antwort_bricht_ab(host):
    host["belegen"](25, "postfix")
    r, auf = host["lauf"]("")
    assert r.returncode == 1 and "Abgebrochen" in r.stderr
    assert not host["override"].exists() and "up -d" not in auf


def test_ausweichport_selbst_belegt_oder_doppelt_wird_abgelehnt(host):
    host["belegen"](25, "a"); host["belegen"](2525, "b")
    r, _ = host["lauf"]("2525\n587\n2526\n")
    assert r.returncode == 0, r.stderr
    assert "Port 2525 ist ebenfalls belegt von: b" in r.stdout
    assert "schon für einen anderen Zweck" in r.stdout
    assert '"2526:25"' in host["override"].read_text()


def test_vorhandenes_override_wird_nie_ueberschrieben(host):
    host["override"].write_text("# meins\n")
    host["belegen"](25, "postfix")
    r, auf = host["lauf"]("2525\n")
    assert r.returncode == 0 and host["override"].read_text() == "# meins\n"
    assert "bleibt unverändert" in r.stdout and "docker compose config -q" in auf


def test_fehler_in_der_zusammengefuehrten_datei_verhindert_den_start(host):
    (host["fake"] / "config_kaputt").touch()
    r, auf = host["lauf"]("")
    assert r.returncode != 0 and "up -d" not in auf


def test_alte_compose_version_ohne_override_syntax_bricht_ab(host):
    host["belegen"](25, "a")
    r, auf = host["lauf"]("2525\n", env_extra={"COMPOSE_VERSION": "2.20.0"})
    assert r.returncode == 1 and "kennt !override nicht" in r.stderr and not host["override"].exists()


def test_readme_verweist_auf_das_skript():
    assert "linux/docker-installieren.sh" in (WURZEL / "README.md").read_text(encoding="utf-8")
