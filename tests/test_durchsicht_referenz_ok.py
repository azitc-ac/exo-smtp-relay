"""Eine Referenzdatei der Oberflächenbilder zur laufenden Fassung gilt nur, wenn jede Zeile mit „ok“
(= Bild angesehen) endet; sonst weist die Prüfung vor der Veröffentlichung alle Bilder ab."""
from pathlib import Path

import pytest

from tools import durchsicht_gate as g

WURZEL = Path(__file__).resolve().parents[1]


def test_referenzdatei_der_laufenden_fassung_ist_ganz_bestaetigt():
    version = (WURZEL / "VERSION").read_text(encoding="utf-8").strip()
    datei = WURZEL / "docs" / "durchsicht" / f"{version}.txt"
    if not datei.exists():
        pytest.skip("noch keine Referenzdatei zur Fassung")
    offen = g.ohne_ok(datei.read_text(encoding="utf-8"))
    assert not offen, f"nicht mit „ok“ bestätigt: {offen[:5]} … ({len(offen)} Zeilen)"


def test_erkennung_gegenprobe():
    roh = "# Kopf\nbild-a\tH=1\tT=x\tS=y\nbild-b\tH=1\tT=x\tS=y\tok\n"
    assert g.ohne_ok(roh) == ["bild-a"]
    assert g.ohne_ok(roh.replace("bild-a\tH=1\tT=x\tS=y", "bild-a\tH=1\tT=x\tS=y\tok")) == []
