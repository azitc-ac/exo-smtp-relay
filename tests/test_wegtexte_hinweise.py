"""Wegbeschreibungen und Sprungmarken in Hinweisen müssen auf etwas zeigen, das es gibt.

Ein Hinweis wie „Einstellungen → Erweitert → Vorgeschaltete Firewall“ ist nur so gut wie der Weg: Heißt der
Bereich später anders oder ist er verschoben, läuft der Kunde ins Leere. Geprüft wird am Quelltext der
Einstellungsseite: Jeder Schritt eines Wegs kommt dort vor, in dieser Reihenfolge, und jeder Sprung
`/einstellungen#<Kennung>` trifft eine vorhandene Kennung."""
import re
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
APP = WURZEL / "app"
SEITE = (APP / "webui" / "templates" / "einstellungen.html").read_text(encoding="utf-8")
# Texte, die ein Betreiber als Hinweis liest: Dashboard, Skripte der Oberfläche, Protokollzeile der PROXY-Meldung.
QUELLEN = [APP / "webui" / "templates" / "dashboard.html", APP / "proxy_meldung.py"] + sorted(
    (APP / "webui" / "static").glob("*.js"))
WEG = re.compile(r"Einstellungen → ([^<>'\"\n.]+?)(?=\s*(?:<|'|\"|\.\s|\.$|,|\)\s*$|$))")


def _wege(text: str) -> list[list[str]]:
    aus = []
    for m in WEG.finditer(text):
        schritte = [s.strip(" „“\"'") for s in m.group(1).split("→")]
        aus.append([s for s in schritte if s])
    return aus


def _weg_stimmt(schritte: list[str], seite: str = SEITE) -> bool:
    pos = 0
    for s in schritte:
        i = seite.find(s, pos)
        if i < 0:
            return False
        pos = i
    return True


def _alle_wege():
    return [(q.name, w) for q in QUELLEN if q.exists() for w in _wege(q.read_text(encoding="utf-8"))]


def test_es_gibt_wege_zu_pruefen():
    namen = {" → ".join(w) for _q, w in _alle_wege()}
    assert any("Vorgeschaltete Firewall" in n for n in namen), namen
    assert len(namen) >= 4, namen


@pytest.mark.parametrize("quelle,weg", _alle_wege(), ids=lambda v: v if isinstance(v, str) else " → ".join(v))
def test_jeder_schritt_eines_wegs_kommt_in_der_einstellungsseite_vor_in_dieser_reihenfolge(quelle, weg):
    assert _weg_stimmt(weg), f"{quelle}: „Einstellungen → {' → '.join(weg)}“ — ein Schritt fehlt oder steht an anderer Stelle"


def test_ein_falscher_schritt_wird_erkannt_gegenprobe():
    assert _weg_stimmt(["Erweitert", "Vorgeschaltete Firewall (PROXY-Protokoll)"])
    assert not _weg_stimmt(["Erweitert", "Vorgeschaltete Weiche"])
    assert not _weg_stimmt(["Vorgeschaltete Firewall (PROXY-Protokoll)", "Erweitert"]), "Reihenfolge zählt"


def test_sprungmarken_auf_die_einstellungen_treffen_eine_vorhandene_kennung():
    marken = set()
    for q in sorted((APP / "webui" / "templates").glob("*.html")) + QUELLEN:
        if q.exists():
            marken |= set(re.findall(r"/einstellungen#([A-Za-z0-9_-]+)", q.read_text(encoding="utf-8")))
    assert "proxy-details" in marken, "der PROXY-Hinweis springt zum Bereich"
    fehlt = sorted(m for m in marken if not m.startswith("reiter-") and f'id="{m}"' not in SEITE)
    assert not fehlt, f"Sprungmarken ohne Ziel in der Einstellungsseite: {fehlt}"
