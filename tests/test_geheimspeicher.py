"""Geheimablage: verschlüsselt auf der Platte, nie im Backup, Verfahren austauschbar."""
import io
import logging
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

GEHEIM = "refresh-token-GEHEIMER-WERT-123"


@pytest.fixture
def ablage(monkeypatch, tmp_path):
    import config
    import geheimspeicher
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    alt = geheimspeicher.backend_setzen(geheimspeicher.SchluesseldateiBackend())
    yield geheimspeicher
    geheimspeicher.backend_setzen(alt)


def _dateien(tmp_path):
    return [d for d in (tmp_path / "geheim").rglob("*") if d.is_file()]


def test_hin_und_zurueck_und_loeschen(ablage):
    assert ablage.lesen("a") is None
    ablage.schreiben("a", GEHEIM)
    ablage.schreiben("b", "zwei")
    assert ablage.lesen("a") == GEHEIM and ablage.namen() == ["a", "b"]
    assert ablage.loeschen("a") is True and ablage.loeschen("a") is False
    assert ablage.lesen("a") is None and ablage.lesen("b") == "zwei"


def test_auf_der_platte_steht_kein_klartext_und_nur_der_besitzer_darf_lesen(ablage, tmp_path):
    ablage.schreiben("rt", GEHEIM)
    dateien = _dateien(tmp_path)
    assert len(dateien) == 2, dateien
    for datei in dateien:
        assert GEHEIM.encode() not in datei.read_bytes(), datei.name
        assert datei.stat().st_mode & 0o077 == 0, f"{datei.name}: nur für den Besitzer"


def test_falscher_oder_fehlender_schluessel_gibt_klaren_fehler(ablage, tmp_path):
    ablage.schreiben("rt", GEHEIM)
    schluessel = next(d for d in _dateien(tmp_path) if d.name != ablage.BESTAND)
    schluessel.write_bytes(b"x" * 32)
    with pytest.raises(ablage.GeheimFehler, match="passt nicht"):
        ablage.lesen("rt")
    schluessel.unlink()
    with pytest.raises(ablage.GeheimFehler, match="fehlt"):
        ablage.lesen("rt")


def test_verfahren_austauschbar_ohne_aenderung_der_aufrufer(ablage):
    class Umgedreht:                       # Beispiel für ein anderes Verfahren
        def verschluesseln(self, klar): return b"G1" + klar[::-1] + b"x" * 40
        def entschluesseln(self, blob): return blob[2:-40][::-1]
    alt = ablage.backend_setzen(Umgedreht())
    try:
        ablage.schreiben("rt", GEHEIM)
        assert ablage.lesen("rt") == GEHEIM
    finally:
        ablage.backend_setzen(alt)


def test_wert_steht_nie_im_protokoll(ablage, caplog):
    with caplog.at_level(logging.DEBUG):
        ablage.schreiben("rt", GEHEIM)
        ablage.loeschen("rt")
    assert GEHEIM not in caplog.text and "gespeichert" in caplog.text


def test_backup_enthaelt_die_geheimablage_nie(ablage, tmp_path, monkeypatch):
    import backup_manager
    monkeypatch.setattr(backup_manager, "DATA_DIR", tmp_path)     # steht beim Import fest
    ablage.schreiben("rt", GEHEIM)
    (tmp_path / "settings.json").write_text("{}", encoding="utf-8")
    inhalt, _ = backup_manager.create_backup()
    namen = zipfile.ZipFile(io.BytesIO(inhalt)).namelist()
    assert not [n for n in namen if "geheim" in n], namen
    assert any(n.endswith("settings.json") for n in namen), "Gegenprobe: normale Dateien sind im Backup"
