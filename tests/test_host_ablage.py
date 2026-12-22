"""Der Host-Dienst schreibt in data/ nur über ablegen()."""
import subprocess
import sys
from pathlib import Path

import pytest
from test_compose_update import ALT_COMPOSE, NEU_COMPOSE, _compose, _einrichten
from test_docker_update import AUFTRAG, SKRIPT, host  # noqa: F401

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Der Update-Dienst läuft nur auf Linux-Hosts")
SKRIPT_PFAD = Path(SKRIPT)
ERLAUBT: set[str] = set()


def test_folgt_in_data_keinem_verweis(tmp_path):
    """data/ gehört dem Container, der Dienst läuft als root: Ein Verweis dort darf keine fremde Datei treffen."""
    daten = tmp_path / "data"
    daten.mkdir()
    fremd = tmp_path / "fremd"
    fremd.write_text("wichtig")
    fremd.chmod(0o600)
    ziel = daten / ".update-heartbeat"
    ziel.symlink_to(fremd)
    text = SKRIPT_PFAD.read_text(encoding="utf-8")
    funktion = text[text.index("ablegen() {"):text.index("\n}\n", text.index("ablegen() {")) + 3]
    r = subprocess.run(["bash", "-c", funktion + '\nprintf neu | ablegen "$1"', "x", str(ziel)], capture_output=True, text=True,
                       timeout=30)
    assert r.returncode == 0 and not r.stderr, r.stderr
    assert fremd.read_text() == "wichtig" and fremd.stat().st_mode & 0o777 == 0o600
    assert not ziel.is_symlink() and ziel.read_text() == "neu" and ziel.stat().st_mode & 0o777 == 0o644
    assert [p.name for p in daten.iterdir()] == [".update-heartbeat"], "keine Reste"


def test_kein_schreiben_nach_data_an_ablegen_vorbei():
    """Umleitung, chown, touch, cp oder mv auf eine Datei in data/ folgt Verweisen."""
    import re
    text = SKRIPT_PFAD.read_text(encoding="utf-8")
    namen = set(re.findall(r'^([A-Z_]+)="?\$(?:\{?REPO\}?/data|DATA)/', text, re.M))
    assert namen
    muster = re.compile(r'(?:>\s*|\b(?:chown|chmod|touch|cp|mv|tee)\b[^|;&\n]*)"?\$\{?(?:' + "|".join(namen) + r')\b')
    treffer = [z for z in text.splitlines() if muster.search(z) and not z.lstrip().startswith("#")
               and z.strip() not in ERLAUBT]
    assert not treffer, treffer


def test_inventar_folgt_keinem_verweis(tmp_path, monkeypatch):
    import os_inventar_host as h
    monkeypatch.setattr(h, "inventar", lambda d: {"pakete": {"a": "1"}, "kernel": "6"})
    monkeypatch.setattr(h.secrets, "token_hex", lambda n: "fest")
    fremd = tmp_path / "fremd"
    fremd.write_text("wichtig")
    daten = tmp_path / "data"
    daten.mkdir()
    (daten / ".os-inventar.json").symlink_to(fremd)
    assert h.main(["x", str(daten)]) == 0
    assert fremd.read_text() == "wichtig" and not (daten / ".os-inventar.json").is_symlink()
    (daten / ".os-inventar.json.fest").symlink_to(fremd)              # selbst ein erratener Zwischenname hilft nicht
    try:
        h.main(["x", str(daten)])
    except FileExistsError:
        pass
    assert fremd.read_text() == "wichtig"


@pytest.mark.parametrize("ruecknahme", [False, True])
def test_nach_der_pruefung_zaehlt_data_nicht_mehr(host, monkeypatch, ruecknahme):  # noqa: F811
    """Tauscht der Container die geholte Datei oder die Sicherung aus, wirkt das nicht: Beides liegt außerhalb von data/."""
    _einrichten(host)
    text = SKRIPT_PFAD.read_text(encoding="utf-8")
    boese = "services: {boese: {privileged: true}}"
    gestoert = text.replace("compose_ersetzen() {", f"compose_ersetzen() {{ printf '%s' '{boese}' > \"$DATA/.update-compose\"; "
                            f"printf '%s' '{boese}' > \"$DATA/.update-vorher-compose\";", 1)
    assert gestoert != text
    monkeypatch.setenv("PRUEFER", str(Path(SKRIPT).with_name("update_pruefen.py")))
    lauf = host["ordner"] / "gestoert.sh"
    lauf.write_text(gestoert, encoding="utf-8")
    import test_docker_update
    monkeypatch.setattr(test_docker_update, "SKRIPT", lauf)
    if ruecknahme:
        (host["fake"] / "start_fehler").touch()
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == ("error" if ruecknahme else "success"), st
    assert _compose(host) == (ALT_COMPOSE if ruecknahme else NEU_COMPOSE)
