"""Docker: Die Seite „Aktualisierung“ erkennt einen Update-Dienst auf dem Host, der älter ist, als die Fassung ihn braucht.

Das Merkmal ist eine Markerdatei data/.update-helfer, die der Dienst mit jedem Lebenszeichen schreibt (seine Stufe).
Ein Dienst, der lebt, aber keinen Marker oder eine kleinere Stufe hat, ist veraltet (jeder Dienst vor dieser Fassung).
Diese Tests MÜSSEN fehlschlagen, wenn:
  - ein lebender Dienst ohne Marker (der Fall nach einem Update durch den alten Dienst) nicht gemeldet würde,
  - ein Dienst mit ausreichender Stufe oder eine Neuinstallation ohne Dienst fälschlich gemeldet würde,
  - der Helfer den Marker nicht schreibt oder eine andere Stufe als die geforderte,
  - die Seite den Hinweis nicht zeigt (mit der Handlungsanweisung) oder ihn ohne Anlass zeigt.
"""
import os
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_docker_update import AUFTRAG, docker_anlage, host, schluessel, _herzschlag, SKRIPT  # noqa: F401,E402
from test_oberflaeche import client  # noqa: F401,E402
import config
import update_auftrag  # noqa: E402


def _marker(daten: Path, inhalt: str) -> None:
    (daten / update_auftrag.HELFER_MARKE).write_text(inhalt, encoding="utf-8")


def _herzschlag_alt(daten: Path, sekunden: int) -> None:
    p = daten / update_auftrag.HEARTBEAT
    p.write_text("")
    t = time.time() - sekunden
    os.utime(p, (t, t))


def test_alter_dienst_ohne_marker_ist_veraltet(tmp_path):
    _herzschlag_alt(tmp_path, 10)
    assert update_auftrag.helfer_stufe(tmp_path) is None
    assert update_auftrag.helfer_veraltet(tmp_path) is True


def test_dienst_mit_ausreichender_stufe_ist_nicht_veraltet(tmp_path):
    _herzschlag_alt(tmp_path, 10)
    _marker(tmp_path, f"{update_auftrag.HELFER_STUFE_MIN}\n")
    assert update_auftrag.helfer_veraltet(tmp_path) is False
    _marker(tmp_path, f"{update_auftrag.HELFER_STUFE_MIN + 1}\n")
    assert update_auftrag.helfer_veraltet(tmp_path) is False, "eine höhere Stufe genügt"


@pytest.mark.parametrize("inhalt", ["1\n", "0\n", "", "kaputt\n"])
def test_zu_kleine_oder_unlesbare_stufe_ist_veraltet(tmp_path, inhalt):
    _herzschlag_alt(tmp_path, 10)
    _marker(tmp_path, inhalt)
    assert update_auftrag.helfer_veraltet(tmp_path) is True


def test_ohne_lebenden_dienst_wird_nichts_bewertet(tmp_path):
    """Neuinstallation (kein Dienst eingerichtet) und ein verstummter Dienst: kein Hinweis „veraltet“."""
    assert update_auftrag.helfer_veraltet(tmp_path) is False
    _marker(tmp_path, "1\n")
    assert update_auftrag.helfer_veraltet(tmp_path) is False, "ohne Lebenszeichen"
    _herzschlag_alt(tmp_path, update_auftrag.HEARTBEAT_MAX_AGE_S + 60)
    assert update_auftrag.helfer_veraltet(tmp_path) is False, "Lebenszeichen zu alt"


def test_seite_zeigt_den_hinweis_nur_beim_veralteten_dienst(client, docker_anlage):  # noqa: F811
    from test_oberflaeche import _anmelden
    _anmelden(client)
    html = client.get("/aktualisierung").text
    assert 'id="helfer-veraltet"' not in html, "Neuinstallation ohne Dienst: nur der Hinweis „läuft nicht“"
    assert "Update-Dienst auf dem Host läuft nicht" in html
    _herzschlag(docker_anlage)                                  # alter Dienst: lebt, schreibt keinen Marker
    html = client.get("/aktualisierung").text
    assert 'id="helfer-veraltet"' in html and "Update-Dienst veraltet" in html
    assert "git pull" not in html, "scheitert auf einem Release-Tag (kein Zweig)"
    assert f"git checkout v{config.VERSION} -- linux app/os_inventar_host.py" in html and "sudo linux/docker-update/install.sh" in html and "docker-compose.yml" in html
    assert 'id="einspielen-btn"' in html, "der Knopf bleibt, der Hinweis ersetzt ihn nicht"
    _marker(docker_anlage, f"{update_auftrag.HELFER_STUFE_MIN}\n")      # neuer Dienst
    assert 'id="helfer-veraltet"' not in client.get("/aktualisierung").text


def test_der_helfer_schreibt_den_marker_in_der_geforderten_stufe(host):
    skript = SKRIPT.read_text(encoding="utf-8")
    stufe = int(re.search(r"^HELFER_STUFE=(\d+)", skript, re.M).group(1))
    assert stufe >= update_auftrag.HELFER_STUFE_MIN, "der Helfer darf nicht unter der geforderten Stufe liegen"
    host["lauf"](AUFTRAG)
    marker = host["ordner"] / "data" / update_auftrag.HELFER_MARKE
    assert marker.read_text(encoding="utf-8").strip() == str(stufe)
    assert update_auftrag.helfer_veraltet(host["ordner"] / "data") is False


def test_befehl_holt_alles_was_der_dienst_braucht():
    """Der Hinweis holt nur diese Pfade aus dem Release: Alles, was der Host-Dienst im Repository aufruft, muss darin liegen."""
    import re
    from pathlib import Path
    ordner = Path(__file__).resolve().parent.parent
    text = (ordner / "linux/docker-update/exo-smtp-relay-docker-update.sh").read_text(encoding="utf-8") \
        + (ordner / "linux/docker-update/install.sh").read_text(encoding="utf-8")
    basis = ordner / "linux/docker-update"
    pfade = {(basis / p).resolve().relative_to(ordner).as_posix()
             for p in re.findall(r"\$\{?(?:SKRIPT_ORDNER|HIER)\}?/([\w./-]+\.\w+)", text)}
    assert "app/os_inventar_host.py" in pfade and "linux/docker-update/update_pruefen.py" in pfade
    assert all((ordner / p).is_file() and (p.startswith("linux/") or p == "app/os_inventar_host.py") for p in pfade), pfade
    assert "git pull" not in (ordner / "README.md").read_text(encoding="utf-8")
