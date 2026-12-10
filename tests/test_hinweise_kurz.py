"""Hinweise in der Oberfläche sind Kurzfassungen; die Langfassung steht in der Doku.

Regeln:
* Ein Hinweis (Klasse `hint` oder `alert`) hat höchstens HINWEIS_MAX Zeichen sichtbaren Text:
  ein, zwei Sätze, wie man sie im Alltag liest.
* In einem Hinweis steht kein `<details>` und keine Tabelle: Was mehr braucht, gehört in die Doku.
* Keine Versionsnummern in Hinweisen: Sie veralten und sagen dem Betreiber nichts.
* Jeder Link „Mehr dazu“ zeigt auf eine Doku-Datei des Repos, die es gibt; hat er einen Anker, gibt
  es die Überschrift.

Gegenprobe: jede Regel wird an einem veränderten Text vorgeführt."""
import re
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
QUELLEN = sorted((WURZEL / "app" / "webui" / "templates").glob("*.html")) \
    + sorted((WURZEL / "app" / "webui" / "static").glob("*.js"))
HINWEIS_MAX = 300
DOKU_BASIS = "https://github.com/azitc-ac/exo-smtp-relay/blob/main/"

_HINWEIS = re.compile(
    r'<(div|p|span|small)\b[^>]*class="[^"]*\b(?:alert|hint)\b[^"]*"[^>]*>(.*?)</\1>', re.S)
_VERSION = re.compile(r"\b(?:Version|Fassung|v)\s?\d+\.\d+(?:\.\d+)?\b")


def _sichtbar(innen: str) -> str:
    """Sichtbarer Text eines Hinweises: ohne Tags, Jinja und zusammengesetzte Skript-Teile."""
    t = re.sub(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", "", innen, flags=re.S)
    t = re.sub(r"'\s*\+\s*[^'<>]*?\s*\+\s*'", "", t)          # ' + esc(x) + '
    t = re.sub(r"'\s*\+\s*\n?\s*'", "", t)                    # ' + '  (Zeilenumbruch im Skript)
    t = re.sub(r"<[^>]+>", "", t)
    return " ".join(t.split())


def hinweise(text: str):
    """(Rohinhalt, sichtbarer Text) je Hinweis."""
    for m in _HINWEIS.finditer(text):
        yield m.group(2), _sichtbar(m.group(2))


def _slug(ueberschrift: str) -> str:
    """GitHub-Anker einer Überschrift."""
    s = ueberschrift.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    return re.sub(r"\s", "-", s)


def verstoesse(text: str) -> list[str]:
    fehler = []
    for roh, sicht in hinweise(text):
        if len(sicht) > HINWEIS_MAX:
            fehler.append(f"zu lang ({len(sicht)} Zeichen): {sicht[:60]}…")
        if re.search(r"<details|<table", roh):
            fehler.append(f"Aufklappbereich oder Tabelle im Hinweis: {sicht[:60]}…")
        if _VERSION.search(sicht):
            fehler.append(f"Versionsnummer im Hinweis: {sicht[:60]}…")
    return fehler


def mehr_dazu_ziele(text: str) -> list[str]:
    return re.findall(r'<a\s[^>]*href="([^"]+)"[^>]*>\s*Mehr dazu\s*</a>', text)


def ziel_fehler(href: str) -> str | None:
    if not href.startswith(DOKU_BASIS):
        return f"{href}: zeigt nicht in die Doku des Repos"
    pfad, _, anker = href[len(DOKU_BASIS):].partition("#")
    datei = WURZEL / pfad
    if not (pfad.startswith("docs/") and datei.is_file()):
        return f"{href}: Datei {pfad} gibt es nicht"
    if anker:
        ueberschriften = {_slug(m.group(1)) for m in re.finditer(r"^#{1,6}\s+(.+)$",
                                                                 datei.read_text("utf-8"), re.M)}
        if anker not in ueberschriften:
            return f"{href}: Überschrift #{anker} gibt es in {pfad} nicht"
    return None


@pytest.mark.parametrize("quelle", QUELLEN, ids=lambda p: p.name)
def test_hinweise_sind_kurz(quelle):
    fehler = verstoesse(quelle.read_text("utf-8"))
    assert not fehler, (
        f"{quelle.name}: Hinweise gehören kurz in die Oberfläche, die Langfassung in docs/hintergruende.md "
        "mit Link „Mehr dazu“:\n  " + "\n  ".join(fehler))


@pytest.mark.parametrize("quelle", QUELLEN, ids=lambda p: p.name)
def test_mehr_dazu_zeigt_auf_vorhandene_doku(quelle):
    fehler = [f for f in (ziel_fehler(h) for h in mehr_dazu_ziele(quelle.read_text("utf-8"))) if f]
    assert not fehler, f"{quelle.name}: " + "; ".join(fehler)


def test_es_gibt_mehr_dazu_links():
    """Ohne Links wäre die Kürzung ein Verlust: Die Langfassung muss erreichbar sein."""
    assert sum(len(mehr_dazu_ziele(p.read_text("utf-8"))) for p in QUELLEN) >= 15


# ── Gegenproben ────────────────────────────────────────────────────────────

def test_gegenprobe_langer_hinweis():
    assert verstoesse('<p class="hint">' + "Satz. " * 60 + "</p>")
    assert not verstoesse('<p class="hint">Kurz und klar.</p>')


def test_gegenprobe_aufklappbereich_und_tabelle():
    assert verstoesse('<div class="alert"><details><summary>x</summary>y</details></div>')
    assert verstoesse('<div class="hint"><table><tr><td>x</td></tr></table></div>')


def test_gegenprobe_version():
    assert verstoesse('<p class="hint">Ab Version 0.3.17 gilt das.</p>')


def test_gegenprobe_jinja_und_skriptteile_zaehlen_nicht():
    lang = "{% if x %}" + "lang " * 80 + "{% endif %}"
    assert not verstoesse('<p class="hint">' + "{{ wert }}" * 80 + " ok</p>")
    assert verstoesse('<p class="hint">' + lang.replace("{% if x %}", "").replace("{% endif %}", "") + "</p>")
    assert not verstoesse("""<div class="hint">Name ' + esc(d.name) + ' bleibt.</div>""")


def test_gegenprobe_ziel_pruefung():
    gut = DOKU_BASIS + "docs/hintergruende.md#lernmodus"
    assert ziel_fehler(gut) is None
    assert ziel_fehler(DOKU_BASIS + "docs/hintergruende.md#gibt-es-nicht")
    assert ziel_fehler(DOKU_BASIS + "docs/fehlt.md")
    assert ziel_fehler("https://example.org/x")
