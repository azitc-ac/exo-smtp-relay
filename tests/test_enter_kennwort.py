"""Enter in einem Kennwortfeld löst den Knopf daneben aus, in jedem Kennwortfeld der Oberfläche."""
import re
from pathlib import Path

VORLAGEN = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
TEXTE = {p.name: p.read_text("utf-8") for p in VORLAGEN.glob("*.html")}
ALLES = "\n".join(TEXTE.values())
MINDESTENS = 12


def _attr(tag, name):
    m = re.search(r'(?<![\w-])' + name + r'="([^"]*)"', tag)
    return m[1] if m else ""


def _im_formular(text, pos):
    return text.rfind("<form", 0, pos) > text.rfind("</form", 0, pos)


def test_jedes_kennwortfeld_kennt_seinen_knopf():
    ueberwacht = {i.strip() for liste in re.findall(r'data-wache="([^"]*)"', ALLES) for i in liste.split(",")}
    behaelter = {b.lstrip("#") for b in re.findall(r'data-wache-container="([^"]*)"', ALLES)}
    ohne, n = [], 0
    for name, text in TEXTE.items():
        for m in re.finditer(r'<input\b[^>]*type="password"[^>]*>', text):
            n += 1
            feld, ziel = _attr(m[0], "id"), _attr(m[0], "data-enter")
            if ziel:
                fehlt = [k for k in ziel.split(",") if f'id="{k.strip()}"' not in ALLES]
                assert not fehlt, f"{name}: {feld} nennt einen Knopf, den es nicht gibt: {fehlt}"
            elif not ("Enter" in _attr(m[0], "onkeydown") or feld in ueberwacht or _im_formular(text, m.start())
                      or any(0 <= text.rfind(f'id="{b}"', 0, m.start()) for b in behaelter)):
                ohne.append(f"{name}: {feld}")
    assert n >= MINDESTENS, f"nur {n} Felder gefunden, Suchmuster veraltet?"
    assert not ohne, ohne
