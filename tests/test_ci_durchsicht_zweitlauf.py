"""Rot im Durchsicht-Job muss sofort erklärbar sein: Bei einem Fehler lädt die CI die Bilder des Erstlaufs
und die des Zweitlaufs hoch, denn der Vergleich läuft zwischen beiden."""
import re

from conftest import WURZEL

SCHRITT = re.compile(r"- uses: actions/upload-artifact@v4\n\s+if: failure\(\)\n\s+with:\n"
                     r"\s+name: durchsicht-bilder-zweitlauf\n\s+path: bilder-zweitlauf/\n")


def _ci() -> str:
    return (WURZEL / ".github" / "workflows" / "ci.yml").read_text("utf-8")


def test_der_zweitlauf_wird_bei_rot_hochgeladen():
    assert SCHRITT.search(_ci())


def test_gegenprobe_ohne_den_schritt_faellt_auf():
    assert not SCHRITT.search(SCHRITT.sub("", _ci()))
    assert not SCHRITT.search(_ci().replace("if: failure()", "if: always()"))
