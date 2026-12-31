"""Ordner-Ziel: fsync auf einem Schreib-Handle. Windows lehnt fsync auf einer nur lesend geöffneten Datei mit
EBADF ab (_commit braucht Schreibzugriff); hier nachgestellt, indem fsync auf einem Lese-Handle scheitert."""
import errno
import os

import pytest

import sicherung_ziele

fcntl = pytest.importorskip("fcntl")                # unter Windows zeigt es die echte CI


def test_hochladen_synct_ueber_ein_schreib_handle(tmp_path, monkeypatch):
    echt = os.fsync

    def wie_windows(fd):
        if fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY:
            raise OSError(errno.EBADF, "Bad file descriptor")
        echt(fd)
    monkeypatch.setattr(sicherung_ziele.os, "fsync", wie_windows)
    daten, basis = tmp_path / "daten", tmp_path / "frei"
    daten.mkdir(), basis.mkdir()
    datei = daten / "a.sicherung"
    datei.write_bytes(b"x" * 1000)
    ziel = sicherung_ziele.Ordner(str(basis), "gw-test", daten)
    monkeypatch.setattr(sicherung_ziele.Ordner, "pruefen", lambda self: self.ordner.mkdir(parents=True, exist_ok=True))
    ziel.hochladen(datei, "a.sicherung")
    assert (ziel.ordner / "a.sicherung").read_bytes() == b"x" * 1000
