"""Knöpfe folgen auf allen Seiten einer Linie.

Die Linie:

* **Blau (`primary`)** ist der eine nächste Schritt eines Ablaufs: Anmelden,
  Zustimmen, der Einrichtungsassistent, die Bestätigung in einem Dialog, eine
  Verbindung oder ein Kauf, der abgeschlossen wird. Erlaubt nur, wo
  `PRIMARY_ERLAUBT` es nennt.
* **Grau (`secondary`)** für alles andere, auch Speichern, Senden, Herunterladen.
* **Rot (`danger`)** für Löschen, Verwerfen, Entfernen, Wiederherstellen.
* **Grösse** über die Klasse: normal, oder `btn-sm` in Tabellen-, Listen- und
  Kopfzeilen. Keine Schriftgrösse, kein Innenabstand, keine Farbe im
  `style`-Attribut — das ginge bei jeder Änderung an `.btn` verloren und im
  Dunkelmodus nicht mit.

Alle Seiten laden `style.css`; `AUSGENOMMEN` bleibt für künftige Seiten mit eigenem Stylesheet.
"""
import re
from pathlib import Path

import pytest

VORLAGEN = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
SEITE = VORLAGEN / "einstellungen.html"

# Vorlage -> onclick-Handler, deren Knopf blau sein darf ("*" = ganze Seite).
PRIMARY_ERLAUBT = {
    "login.html": "*",                        # Anmelden
    "einrichtung.html": "*",                  # Einrichtungsassistent: jeder Schritt
    "_letsencrypt.html": {"azureAnmelden", "leHttp", "dns01Auto", "dns01Fertig"},
    "_dns_provider.html": {"azureEinrichten"},
                                              # Baustein im Assistenten: der eine Schritt je Weg (Azure-App, Zertifikat)
    "aktualisierung.html": {"einspielen", "_aktSchliessen"},   # Update einspielen; Dialog nach dem Neustart
    "_sicherung.html": {"sichEin"},                            # Sicherung einschalten; danach steht das Formular nicht mehr da
    "einstellungen.html": {"connectorEinrichten"},             # Verbindung zu Exchange Online herstellen
}
AUSGENOMMEN: set[str] = set()                 # alle Seiten laden style.css
VERBOTEN_IM_STIL = ("font-size", "padding", "background", "color", "font-weight",
                    "border-radius", "border-color", "border-bottom")


def _seiten():
    return sorted(p for p in VORLAGEN.glob("*.html") if p.name not in AUSGENOMMEN)


def _tags(text: str, name: str) -> list[str]:
    # auch Knöpfe, die JavaScript als Zeichenkette baut
    return re.findall(rf"<{name}\b[^>]*>", text)


def _attr(tag: str, name: str) -> str:
    m = re.search(rf'\b{name}="([^"]*)"', tag)
    return m.group(1) if m else ""


def _knoepfe(text: str) -> list[str]:
    """Alle <button>/<a> mit Klasse btn — auch die, die JavaScript als String baut."""
    return [t for t in _tags(text, "button") + _tags(text, "a") if "btn" in _attr(t, "class").split()]


def _handler(tag: str) -> str:
    m = re.search(r'onclick="([^"(]*)', tag)
    return m.group(1) if m else ""


def test_suchmuster_findet_die_knoepfe():
    """Schutz gegen ein Muster, das still nichts mehr findet."""
    assert len(_tags(SEITE.read_text(encoding="utf-8"), "button")) >= 10
    assert sum(len(_knoepfe(p.read_text(encoding="utf-8"))) for p in _seiten()) >= 60


@pytest.mark.parametrize("seite", _seiten(), ids=lambda p: p.name)
def test_blau_nur_fuer_den_naechsten_schritt(seite):
    erlaubt = PRIMARY_ERLAUBT.get(seite.name, set())
    if erlaubt == "*":
        return
    blaue = [_handler(t) or t for t in _knoepfe(seite.read_text(encoding="utf-8"))
             if "primary" in _attr(t, "class").split()]
    assert set(blaue) <= erlaubt, f"{seite.name}: {blaue} — neu blau? Dann in PRIMARY_ERLAUBT begründen."


@pytest.mark.parametrize("seite", _seiten(), ids=lambda p: p.name)
def test_jeder_knopf_hat_eine_farbklasse(seite):
    for t in _knoepfe(seite.read_text(encoding="utf-8")):
        klassen = _attr(t, "class")
        assert any(f in klassen for f in ("primary", "secondary", "danger")), f"{seite.name}: {t}"


_ENTFERNEN = re.compile(r"(?i)lösch|entfern|widerruf")


@pytest.mark.parametrize("seite", _seiten(), ids=lambda p: p.name)
def test_loeschen_entfernen_widerrufen_ist_rot(seite):
    """Ein Knopf, der etwas löscht, entfernt oder widerruft, ist rot (`btn danger`) —
    auch ohne Klasse oder in per JavaScript gebauten Zeilen."""
    text = seite.read_text(encoding="utf-8")
    falsch = [f"{tag[:90]} | {beschriftung.strip()[:30]}"
              for tag, beschriftung in re.findall(r"(<button\b[^>]*>)([^<]{0,60})", text)
              if _ENTFERNEN.search(beschriftung) and "danger" not in _attr(tag, "class").split()]
    assert not falsch, f"{seite.name}: " + "; ".join(falsch)


@pytest.mark.parametrize("seite", _seiten(), ids=lambda p: p.name)
def test_keine_handgeschriebenen_groessen_oder_farben(seite):
    for t in _knoepfe(seite.read_text(encoding="utf-8")):
        stil = [teil.split(":")[0].strip() for teil in _attr(t, "style").split(";") if teil.strip()]
        assert not set(stil) & set(VERBOTEN_IM_STIL), f"{seite.name}: {t}"


@pytest.mark.parametrize("seite", _seiten(), ids=lambda p: p.name)
def test_kein_link_im_knopf_gewand(seite):
    """Ein <a> mit eigenem Hintergrund ist ein nachgebauter Knopf — dann die Klasse."""
    for a in _tags(seite.read_text(encoding="utf-8"), "a"):
        assert "background" not in _attr(a, "style"), f"{seite.name}: {a}"
