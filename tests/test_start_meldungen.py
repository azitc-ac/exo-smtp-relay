"""Meldungen beim Start eines Docker-Containers ohne Zertifikat: keine Warnung im Takt des Healthchecks, die
TLS-Warnung nur einmal."""
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import main  # noqa: E402

WURZEL = Path(__file__).resolve().parent.parent


def _healthcheck_befehl() -> str:
    text = (WURZEL / "Dockerfile").read_text(encoding="utf-8")
    m = re.search(r"^HEALTHCHECK[^\n]*\\\n\s*CMD (.+)$", text, re.M)
    assert m, "HEALTHCHECK mit CMD nicht gefunden"
    return m.group(1)


def _erste_abfragen(tmp_path, befehl: str, mit_zertifikat: bool) -> list[str]:
    """Führt den Healthcheck mit einem nachgebauten curl aus (antwortet immer „gesund“) und liefert die Adressen."""
    if sys.platform == "win32":
        pytest.skip("Der Healthcheck läuft nur im Linux-Container; PATH mit „:“ und Laufwerkspfade passen nicht zur Shell")
    tmp_path.mkdir(parents=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "curl").write_text('#!/bin/sh\nfor a in "$@"; do case "$a" in http*) echo "$a" >> "$AUFRUFE";; esac; done\nexit 0\n',
                               encoding="utf-8")
    (bin_ / "curl").chmod(0o755)
    cert = tmp_path / "cert.pem"
    if mit_zertifikat:
        cert.write_text("x", encoding="utf-8")
    befehl = befehl.replace("/app/data/certs/cert.pem", str(cert))
    env = {"PATH": f"{bin_}:{os.environ['PATH']}", "AUFRUFE": str(tmp_path / "aufrufe")}
    r = subprocess.run(["sh", "-c", befehl], env=env, capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return (tmp_path / "aufrufe").read_text(encoding="utf-8").split()


def test_healthcheck_fragt_zuerst_die_art_ab_die_der_dienst_spricht(tmp_path):
    befehl = _healthcheck_befehl()
    assert _erste_abfragen(tmp_path / "a", befehl, mit_zertifikat=False) == ["http://localhost:8080/health"]
    assert _erste_abfragen(tmp_path / "b", befehl, mit_zertifikat=True) == ["https://localhost:8080/health"]


def test_gegenprobe_der_alte_healthcheck_fragte_ohne_zertifikat_zuerst_https(tmp_path):
    alt = "curl -fk https://localhost:8080/health || curl -f http://localhost:8080/health || exit 1"
    assert _erste_abfragen(tmp_path / "c", alt, mit_zertifikat=False)[0].startswith("https://")


def _ohne_dateien(tmp_path, monkeypatch):
    monkeypatch.setattr(main.config, "SMTP_TLS_CERT", str(tmp_path / "fehlt-1.pem"))
    monkeypatch.setattr(main.config, "SMTP_TLS_KEY", str(tmp_path / "fehlt-2.pem"))


def test_fehlendes_zertifikat_wird_beim_start_einmal_gemeldet(tmp_path, monkeypatch, caplog):
    _ohne_dateien(tmp_path, monkeypatch)
    monkeypatch.setattr(main, "_tls_fehlt_gemeldet", False)
    with caplog.at_level(logging.WARNING):
        assert main._build_tls_context() is None
        assert main._build_tls_context(exo=True) is None
    meldungen = [r for r in caplog.records if "TLS-Zertifikat fehlt" in r.getMessage()]
    assert len(meldungen) == 1


def test_fehlendes_zertifikat_wird_wieder_gemeldet_wenn_es_zwischendurch_da_war(tmp_path, monkeypatch):
    cert, schluessel = tmp_path / "c.pem", tmp_path / "s.pem"
    monkeypatch.setattr(main.config, "SMTP_TLS_CERT", str(cert))
    monkeypatch.setattr(main.config, "SMTP_TLS_KEY", str(schluessel))
    monkeypatch.setattr(main, "_tls_fehlt_gemeldet", True)
    cert.write_text("x")
    schluessel.write_text("x")
    try:
        main._build_tls_context()                       # Dateien da, aber ungültig: wirft, setzt aber zurück
    except Exception:                                   # noqa: BLE001
        pass
    assert main._tls_fehlt_gemeldet is False
