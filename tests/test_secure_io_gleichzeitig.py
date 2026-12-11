"""Gleichzeitiges Schreiben derselben Datei über secure_io (Zeitplaner-Thread und Oberfläche).

Mit einer festen Temp-Datei („<datei>.tmp“) benennt der erste Schreiber sie um, während der zweite sie noch
chmodet — FileNotFoundError. Jeder Aufruf braucht seine eigene Temp-Datei."""
import os
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import secure_io  # noqa: E402

SCHREIBER, RUNDEN = 12, 25


def _gleichzeitig(schreiben, ziel: Path) -> tuple[list[BaseException], set[bytes]]:
    fehler: list[BaseException] = []
    inhalte = {f"schreiber-{i}".encode() * 50 for i in range(SCHREIBER)}
    start = threading.Barrier(SCHREIBER)

    def lauf(i: int):
        try:
            start.wait()
            for _ in range(RUNDEN):
                schreiben(ziel, f"schreiber-{i}".encode() * 50)
        except BaseException as exc:                      # noqa: BLE001
            fehler.append(exc)

    faeden = [threading.Thread(target=lauf, args=(i,)) for i in range(SCHREIBER)]
    [f.start() for f in faeden]
    [f.join() for f in faeden]
    return fehler, inhalte


def _alt_fester_name(path, data, mode):
    """Der frühere Weg, nur für die Gegenprobe."""
    path = Path(path)
    secure_io.ensure_dir(path.parent)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.chmod(mode)
    tmp.replace(path)
    return path


@pytest.mark.parametrize("schreiben", [secure_io.write_secret_bytes, secure_io.write_public_bytes])
def test_gleichzeitige_schreiber_ohne_fehler_ohne_reste(tmp_path, schreiben):
    ziel = tmp_path / "daten" / "datei.bin"
    fehler, inhalte = _gleichzeitig(schreiben, ziel)
    assert not fehler, f"{len(fehler)} Fehler, erster: {fehler[0]!r}"
    assert ziel.read_bytes() in inhalte, "der Inhalt ist genau der EINES Schreibers, nie gemischt"
    assert not list(ziel.parent.glob("*.tmp")), "keine Temp-Reste"
    if os.name != "nt":
        assert (ziel.stat().st_mode & 0o777) == (0o600 if schreiben is secure_io.write_secret_bytes else 0o644)


def test_gegenprobe_mit_festem_namen_scheitert(tmp_path, monkeypatch):
    monkeypatch.setattr(secure_io, "_atomic_write", _alt_fester_name)
    ziel = tmp_path / "daten" / "datei.bin"
    fehler, _ = _gleichzeitig(secure_io.write_secret_bytes, ziel)
    assert fehler, "mit dem festen Namen kollidieren die Schreiber (sonst belegt der Test nichts)"
    assert any(isinstance(f, (FileNotFoundError, PermissionError, OSError)) for f in fehler)


def test_ein_fehler_beim_schreiben_hinterlaesst_keine_temp_datei(tmp_path, monkeypatch):
    ziel = tmp_path / "d" / "x.bin"
    secure_io.write_secret_bytes(ziel, b"alt")
    echt = Path.replace

    def kaputt(self, *a, **k):
        raise OSError("Platte voll")
    monkeypatch.setattr(Path, "replace", kaputt)
    with pytest.raises(OSError):
        secure_io.write_secret_bytes(ziel, b"neu")
    monkeypatch.setattr(Path, "replace", echt)
    assert ziel.read_bytes() == b"alt" and not list(ziel.parent.glob("*.tmp"))


def test_zertifikat_schreiben_nutzt_secure_io_und_rechte_bleiben(tmp_path, monkeypatch):
    import config
    import tls_cert
    monkeypatch.setattr(config, "SMTP_TLS_CERT", str(tmp_path / "certs" / "cert.pem"))
    monkeypatch.setattr(config, "SMTP_TLS_KEY", str(tmp_path / "certs" / "key.pem"))
    tls_cert._schreiben(b"CERT", b"KEY")
    assert (tmp_path / "certs" / "cert.pem").read_bytes() == b"CERT"
    if os.name != "nt":
        assert ((tmp_path / "certs" / "cert.pem").stat().st_mode & 0o777) == 0o644
        assert ((tmp_path / "certs" / "key.pem").stat().st_mode & 0o777) == 0o600
    assert ".tmp" not in Path(tls_cert.__file__).read_text(encoding="utf-8").split("def _schreiben")[1].split("def install_pfx")[0]


# ── Windows-Verhalten auch hier nachgestellt ─────────────────────────────────

def _windows_replace(monkeypatch):
    """replace() scheitert wie unter Windows mit PermissionError, wenn zur selben Zeit ein anderer Thread
    dieselbe Zieldatei ersetzt."""
    import time
    im_gange: dict[str, int] = {}
    echt = Path.replace

    def replace(self, ziel):
        k = str(ziel)
        if im_gange.get(k):
            raise PermissionError(13, "Access is denied")
        im_gange[k] = 1
        try:
            time.sleep(0.002)
            return echt(self, ziel)
        finally:
            im_gange[k] = 0
    monkeypatch.setattr(Path, "replace", replace)


def test_windows_nachgestellt_die_pfadsperre_ordnet_die_schreiber(tmp_path, monkeypatch):
    _windows_replace(monkeypatch)
    monkeypatch.setattr(secure_io, "_WINDOWS", False)             # ohne Wiederholung: nur die Sperre hilft
    fehler, inhalte = _gleichzeitig(secure_io.write_secret_bytes, tmp_path / "d" / "x.bin")
    assert not fehler, f"{len(fehler)} Fehler, erster: {fehler[0]!r}"
    assert (tmp_path / "d" / "x.bin").read_bytes() in inhalte


def test_gegenprobe_ohne_pfadsperre_und_ohne_wiederholung_scheitert(tmp_path, monkeypatch):
    import contextlib
    _windows_replace(monkeypatch)
    monkeypatch.setattr(secure_io, "_WINDOWS", False)
    monkeypatch.setattr(secure_io, "_pfad_sperre", lambda p: contextlib.nullcontext())
    fehler, _ = _gleichzeitig(secure_io.write_secret_bytes, tmp_path / "d" / "x.bin")
    assert fehler and all(isinstance(f, PermissionError) for f in fehler), "ohne Sperre kollidiert replace()"


def test_windows_wiederholt_replace_bei_kurzer_sperre_durch_einen_fremden_leser(tmp_path, monkeypatch):
    echt = Path.replace
    versuche = []

    def replace(self, ziel):
        versuche.append(1)
        if len(versuche) <= 2:
            raise PermissionError(13, "Access is denied")
        return echt(self, ziel)
    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(secure_io, "_WINDOWS", True)
    monkeypatch.setattr(secure_io, "ERSETZEN_PAUSEN_S", (0.0, 0.0, 0.0))
    ziel = tmp_path / "x.bin"
    secure_io.write_secret_bytes(ziel, b"neu")
    assert ziel.read_bytes() == b"neu" and len(versuche) == 3 and not list(tmp_path.glob("*.tmp"))


def test_nicht_windows_wiederholt_nicht_und_gibt_den_fehler_weiter(tmp_path, monkeypatch):
    def replace(self, ziel):
        raise PermissionError(13, "kein Windows: echte Berechtigung fehlt")
    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(secure_io, "_WINDOWS", False)
    with pytest.raises(PermissionError):
        secure_io.write_secret_bytes(tmp_path / "x.bin", b"x")
    assert not list(tmp_path.glob("*.tmp"))
