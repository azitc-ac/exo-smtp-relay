"""Postfix-Protokoll: Die Beschreibung steht mit Abstand über dem Suchfeld."""
import re
from pathlib import Path

SEITE = Path(__file__).resolve().parent.parent / "app/webui/templates/postfix_log.html"


def _beschreibung_style() -> str:
    m = re.search(r'<p class="hint" style="([^"]*)">Jede Zustellung', SEITE.read_text(encoding="utf-8"))
    assert m, "Beschreibungsabsatz nicht gefunden"
    return m.group(1)


def test_beschreibung_hat_abstand_nach_unten():
    stil = _beschreibung_style()
    m = re.search(r"margin:\s*0\s+0\s+(\d+)px", stil) or re.search(r"margin-bottom:\s*(\d+)px", stil)
    assert m and int(m.group(1)) >= 8, f"kein Abstand unter der Beschreibung: {stil!r}"
