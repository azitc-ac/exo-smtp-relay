"""secure_io schreibt erst auf den Datenträger, dann gibt es der Datei ihren Namen: Ein Stromausfall zwischen Schreiben
und Umbenennen lässt keine leere oder halbe Datei unter dem alten Namen zurück."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import secure_io  # noqa: E402


def _aufzeichnen(monkeypatch, verzeichnis):
    """Hält fest, in welcher Reihenfolge fsync (Datei oder Verzeichnis) und das Umbenennen laufen. Das Öffnen des
    Verzeichnisses wird ersetzt (unter Windows geht es nicht), damit der Ablauf auf jedem System derselbe ist."""
    folge = []
    verz_fds = set()
    echt_fsync, echt_ersetzen, echt_open = os.fsync, secure_io._ersetzen, os.open

    def open_(pfad, *a, **k):
        if os.fspath(pfad) == str(verzeichnis):
            fd = echt_open(__file__, os.O_RDONLY | getattr(os, "O_BINARY", 0))
            verz_fds.add(fd)
            return fd
        return echt_open(pfad, *a, **k)

    def fsync(fd):
        folge.append("fsync-verzeichnis" if fd in verz_fds else "fsync-datei")
        return echt_fsync(fd) if fd not in verz_fds else None

    def ersetzen(tmp, ziel):
        folge.append("umbenennen")
        return echt_ersetzen(tmp, ziel)
    monkeypatch.setattr(secure_io.os, "open", open_)
    monkeypatch.setattr(secure_io.os, "fsync", fsync)
    monkeypatch.setattr(secure_io, "_ersetzen", ersetzen)
    return folge


def test_datei_wird_vor_dem_umbenennen_gesichert_und_danach_das_verzeichnis(tmp_path, monkeypatch):
    monkeypatch.setattr(secure_io, "_WINDOWS", False)
    folge = _aufzeichnen(monkeypatch, tmp_path)
    secure_io.write_secret_json(tmp_path / "x.json", {"a": 1})
    assert folge == ["fsync-datei", "umbenennen", "fsync-verzeichnis"], folge
    assert (tmp_path / "x.json").read_text(encoding="utf-8").count('"a": 1') == 1


def test_unter_windows_entfaellt_nur_das_verzeichnis(tmp_path, monkeypatch):
    monkeypatch.setattr(secure_io, "_WINDOWS", True)
    folge = _aufzeichnen(monkeypatch, tmp_path)
    secure_io.write_secret_bytes(tmp_path / "y.bin", b"abc")
    assert folge == ["fsync-datei", "umbenennen"], folge


def test_scheitert_das_sichern_bleibt_die_alte_datei_ganz(tmp_path, monkeypatch):
    ziel = tmp_path / "z.json"
    secure_io.write_secret_json(ziel, {"alt": True})

    def kaputt(fd):
        raise OSError("Datenträger voll")
    monkeypatch.setattr(secure_io.os, "fsync", kaputt)
    try:
        secure_io.write_secret_json(ziel, {"neu": True})
        raise AssertionError("OSError erwartet")
    except OSError:
        pass
    assert '"alt": true' in ziel.read_text(encoding="utf-8")
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")], "kein Rest der Temp-Datei"
