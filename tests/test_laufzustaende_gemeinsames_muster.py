"""Texte, die einen LAUFENDEN Vorgang melden („wird geprüft …“, „Verbinde…“, „läuft …“), erscheinen nur in
Funktionen, die das gemeinsame Lademuster nutzen: `knopfAktion` oder `laeuftZeigen` (Knopf gesperrt, Pfeil
dreht) oder `statusZeigen(…, 'laedt', …)` (Zustandszeile mit drehendem Pfeil). Ein Text allein sieht nach
einem Hänger aus oder wird übersehen.

Geprüft wird nach der CODE-FORM: jedes Zeichenketten-Literal mit Laufzustand in Vorlagen und Skripten, dazu
die umgebende Funktion (nächster Funktionskopf davor). Hat sie das Muster nicht, ist das ein Verstoß.
Eine Ausnahmeliste gibt es nicht: Ein Vorgang dreht, oder der Text ist kein Vorgang.

`HELFER` sind Funktionen, die das Muster selbst anwenden (setStatus → laeuftZeigen, _aktLaufZeigen →
statusZeigen, _aktProtokoll schreibt in den Lauf-Kasten, dessen Zeile dreht). Ein eigener Test hält
sie ehrlich: jeder Helfer muss das Muster im Rumpf haben.
"""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "app" / "webui"

LAUF = re.compile(
    r"""(['"`])(?P<t>[^'"`\n]*?(?:läuft\s*(?:\.\.\.|…|\()|\bwird (?:geprüft|eingespielt|gesucht|geladen|gestartet|getestet|gelesen|abgerufen|aktualisiert|erstellt|gefragt|übermittelt|übernommen|wiederhergestellt)\b|\b(?:Verbinde|Prüfe|Teste|Lade|Suche|Sende|Setze zurück)\b[^'"`\n]{0,25}?(?:…|\.\.\.)|startet neu|lade neu|Suche läuft)[^'"`\n]*?)\1""",
    re.I)
FUNKTION = re.compile(r"(?:async\s+)?function\s+(\w+)\s*\(|\b(\w+)\s*=\s*(?:async\s*)?(?:function\s*)?\([^)]*\)\s*(?:=>)?\s*\{")
GRUNDMUSTER = r"\bknopfAktion\(|\blaeuftZeigen\(|\bstatusZeigen\([^;]*?'laedt'"
HELFER = {"setStatus": WEB / "templates" / "log.html",
          "_aktLaufZeigen": WEB / "templates" / "aktualisierung.html",
          "_aktProtokoll": WEB / "templates" / "aktualisierung.html"}
MUSTER = re.compile(GRUNDMUSTER + "|" + "|".join(rf"\b{h}\(" for h in HELFER))


def _dateien():
    yield from sorted((WEB / "templates").glob("*.html"))
    yield from sorted((WEB / "static").glob("*.js"))


def _treffer(text: str, name: str):
    """(Datei, Funktion, Zeile, Text, hat_muster) je Laufzustand-Literal."""
    zeilen = text.splitlines()
    funktionen = [(m.start(), m.group(1) or m.group(2)) for m in FUNKTION.finditer(text)]
    for m in LAUF.finditer(text):
        z = text.count("\n", 0, m.start()) + 1
        if zeilen[z - 1].lstrip().startswith(("//", "*", "/*", "<!--", "{#")):
            continue
        davor = [(s, n) for s, n in funktionen if s < m.start()]
        if not davor:
            continue                                   # kein Skript-Kontext (Fließtext der Vorlage)
        start, fn = davor[-1]
        nach = [s for s, _ in funktionen if s > m.start()]
        rumpf = text[start:(nach[0] if nach else len(text))]
        yield name, fn, z, m.group("t").strip()[:60], bool(MUSTER.search(rumpf))


def _alle():
    for p in _dateien():
        yield from _treffer(p.read_text(encoding="utf-8"), p.name)


def test_laufzustand_nur_ueber_das_lademuster():
    ohne = [(d, f, z, t) for d, f, z, t, ok in _alle() if not ok]
    assert not ohne, ("Laufzustand-Text ohne knopfAktion()/laeuftZeigen()/statusZeigen('laedt') in der Funktion — "
                      "Knopf sperren und Pfeil drehen lassen (common.js):\n"
                      + "\n".join(f"  {d}:{z} {f}(): „{t}“" for d, f, z, t in ohne))


def test_es_gibt_fundstellen():
    """Ein Prüfer ohne Treffer prüft nichts (Muster verrutscht, Pfade falsch)."""
    assert sum(1 for _ in _alle()) >= 15


def test_helfer_wenden_das_muster_selbst_an():
    for name, datei in HELFER.items():
        text = datei.read_text(encoding="utf-8")
        m = re.search(rf"function\s+{name}\s*\(", text)
        assert m, f"{name} nicht mehr in {datei.name} — Eintrag streichen"
        nach = [s for s, _ in ((x.start(), 0) for x in FUNKTION.finditer(text)) if s > m.start()]
        rumpf = text[m.start():(nach[0] if nach else len(text))]
        if name == "_aktProtokoll":
            continue                                   # schreibt nur in den Lauf-Kasten (Zeile dreht über _aktLaufZeigen)
        assert re.search(GRUNDMUSTER + r"|statusZeigen\(", rumpf), f"{name} setzt das Muster nicht um"


def test_pruefer_trennt_muster_von_handtext():
    mit = "async function a(){ await knopfAktion(b, 'Prüfe…', () => 1); }"
    ohne = "async function a(){ el.textContent = 'Verbinde…'; }"
    assert [t[4] for t in _treffer(mit, "x")] == [True]
    assert [t[4] for t in _treffer(ohne, "x")] == [False]
    assert not list(_treffer("function a(){ x = 'läuft · gesund'; }", "x"))      # Zustand, kein Vorgang
    assert not list(_treffer("function a(){ x = 'Abrechnung läuft über den Vertrag'; }", "x"))


def test_gegenprobe_ohne_muster_wird_rot():
    """Nimmt man einer echten Funktion das Muster, fällt sie auf."""
    quelle = (WEB / "templates" / "einstellungen.html").read_text(encoding="utf-8")
    assert "statusZeigen(zelle, 'laedt', 'DNS wird geprüft …')" in quelle
    mutiert = quelle.replace("statusZeigen(", "zeigeText(")
    assert any(not ok for *_, ok in _treffer(mutiert, "einstellungen.html"))
    assert all(ok for *_, ok in _treffer(quelle, "einstellungen.html"))
