"""tools/gegenprobe.py: Speichergrenze erkennen, Datei immer zurück, Absturzrest erkennen.

Gesichert wird: Ein Mutationslauf, der in eine endlose Schleife gerät, endet an der Speichergrenze
statt am OOM-Killer, und die mutierte Datei bleibt nie im Arbeitsbaum zurück.
"""
import importlib.util
import pathlib

import pytest

_PFAD = pathlib.Path(__file__).resolve().parents[1] / "tools" / "gegenprobe.py"
_spec = importlib.util.spec_from_file_location("gegenprobe", _PFAD)
gp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gp)


def _cgroup(tmp_path, pfad, werte):
    (tmp_path / "cg").write_text(f"0::{pfad}\n")
    for teil, wert in werte.items():
        d = tmp_path / "fs" / teil
        d.mkdir(parents=True, exist_ok=True)
        (d / "memory.max").write_text(wert + "\n")
    return str(tmp_path / "cg"), str(tmp_path / "fs")


def test_grenze_erkannt_auch_in_uebergeordneter_gruppe(tmp_path):
    cg, fs = _cgroup(tmp_path, "/user.slice/run.scope/inner",
                     {"user.slice/run.scope": "1073741824", "user.slice/run.scope/inner": "max"})
    assert gp.speicher_grenze(cg, fs) == "1073741824"


def test_ohne_grenze_none(tmp_path):
    cg, fs = _cgroup(tmp_path, "/user.slice/tmux.scope", {"user.slice/tmux.scope": "max"})
    assert gp.speicher_grenze(cg, fs) is None


def _datei(tmp_path):
    d = tmp_path / "modul.py"
    d.write_text("x = pruefen()\n", encoding="utf-8")
    return d


def test_mutation_erkannt_und_datei_zurueck(tmp_path):
    d = _datei(tmp_path)
    gesehen = []

    def lauf(args, timeout):
        gesehen.append(d.read_text())
        return 0 if "pruefen()" in gesehen[-1] else 1
    assert gp.gegenprobe(d, "pruefen()", "None", [], lauf=lauf) == 0
    assert gesehen == ["x = pruefen()\n", "x = None\n"]
    assert d.read_text() == "x = pruefen()\n"
    assert not (tmp_path / "modul.py.gegenprobe").exists()


def test_ueberlebende_mutation_ist_fehler(tmp_path):
    d = _datei(tmp_path)
    assert gp.gegenprobe(d, "pruefen()", "None", [], lauf=lambda a, t: 0) == 1
    assert d.read_text() == "x = pruefen()\n"


def test_datei_zurueck_auch_bei_abbruch(tmp_path):
    d = _datei(tmp_path)
    laeufe = []

    def lauf(args, timeout):
        laeufe.append(1)
        if len(laeufe) == 2:
            raise KeyboardInterrupt
        return 0
    with pytest.raises(KeyboardInterrupt):
        gp.gegenprobe(d, "pruefen()", "None", [], lauf=lauf)
    assert d.read_text() == "x = pruefen()\n"
    assert not (tmp_path / "modul.py.gegenprobe").exists()


def test_rest_eines_absturzes_wird_wiederhergestellt(tmp_path):
    d = _datei(tmp_path)
    (tmp_path / "modul.py.gegenprobe").write_text("x = pruefen()\n")
    d.write_text("x = None\n")                      # Mutation steht noch (Rest eines Absturzes)
    assert gp.gegenprobe(d, "pruefen()", "None", [], lauf=lambda a, t: 0) == 2
    assert d.read_text() == "x = pruefen()\n"
    assert not (tmp_path / "modul.py.gegenprobe").exists()


def test_ohne_grenze_startet_es_sich_im_scope_neu(monkeypatch):
    monkeypatch.setattr(gp.sys, "platform", "linux")
    monkeypatch.setattr(gp, "speicher_grenze", lambda: None)
    monkeypatch.delenv(gp._UMGEBUNG, raising=False)
    monkeypatch.setattr(gp.shutil, "which", lambda n: "/usr/bin/" + n)
    gestartet = []

    class _Exec(BaseException):
        pass

    def execvp(prog, befehl):
        gestartet.append(befehl)
        raise _Exec
    monkeypatch.setattr(gp.os, "execvp", execvp)
    with pytest.raises(_Exec):
        gp._absichern()
    b = gestartet[0]
    assert b[:3] == ["systemd-run", "--user", "--scope"]
    assert "MemoryMax=1G" in b and "MemorySwapMax=0" in b


def test_im_scope_ohne_grenze_abbruch(monkeypatch):
    monkeypatch.setattr(gp.sys, "platform", "linux")
    monkeypatch.setattr(gp, "speicher_grenze", lambda: None)
    monkeypatch.setenv(gp._UMGEBUNG, "1")
    with pytest.raises(SystemExit) as e:
        gp._absichern()
    assert "ABBRUCH" in str(e.value)


def test_reste_findet_sicherung_eines_absturzes(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py.gegenprobe").write_text("x")
    (tmp_path / "app" / "main.py").write_text("x")
    assert [x.name for x in gp.reste(tmp_path)] == ["main.py.gegenprobe"]
    (tmp_path / "app" / "main.py.gegenprobe").unlink()
    assert gp.reste(tmp_path) == []
