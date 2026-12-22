"""PowerShell-Skripte: mit BOM gespeichert und unter Windows PowerShell 5.1 lauffähig.

Ohne BOM liest PowerShell 5.1 eine UTF-8-Datei als Windows-1252 — Umlaute
werden zu Zeichensalat, und in einem String-Literal bricht das Skript. PS-7-
Syntax (`&&`, `||`, `?:`, `??`) ist in 5.1 ein Parse-Fehler.
"""
import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
SKRIPTE = sorted(list((WURZEL / "app" / "scripts").glob("*.ps1")) + list((WURZEL / "windows").glob("*.ps1")))

# PS-7-Konstrukte, die 5.1 nicht kennt. Zeilen mit Kommentar werden nicht geprüft.
PS7 = [
    (re.compile(r"\S\s*&&\s*\S"), "Pipeline-Verkettung `&&`"),
    (re.compile(r"\S\s*\|\|\s*\S"), "Pipeline-Verkettung `||`"),
    (re.compile(r"\?\?"), "Null-Coalescing `??`"),
    (re.compile(r"\?\."), "Null-conditional `?.`"),
    (re.compile(r"\$\w+\s*\?\s*[^:]+:\s*"), "Ternary `? :`"),
    (re.compile(r"::new\("), "`::new()` — in 5.1 nur mit .NET 4.6+; New-Object ist überall sicher"),
    (re.compile(r"\bForEach-Object\s+-Parallel\b"), "ForEach-Object -Parallel"),
]


def _code_zeilen(text: str):
    im_block = False
    for nr, zeile in enumerate(text.splitlines(), 1):
        s = zeile.strip()
        if s.startswith("<#"):
            im_block = True
        if im_block:
            if "#>" in s:
                im_block = False
            continue
        if s.startswith("#"):
            continue
        yield nr, zeile.split(" #")[0]


def test_es_gibt_skripte():
    assert SKRIPTE


def test_bom():
    for s in SKRIPTE:
        assert s.read_bytes()[:3] == b"\xef\xbb\xbf", f"{s.name}: kein UTF-8-BOM"


def test_kein_ps7_only():
    for s in SKRIPTE:
        for nr, zeile in _code_zeilen(s.read_text(encoding="utf-8-sig")):
            for muster, name in PS7:
                assert not muster.search(zeile), f"{s.name}:{nr}: {name}"


def test_keine_umlaute_in_app_skripten():
    """Die Ausgabe dieser Skripte liest das Relay ein; unter 5.1 kommt sie in der Codepage der Konsole."""
    for s in SKRIPTE:
        if s.parent.name == "windows":
            continue
        text = s.read_text(encoding="utf-8-sig")
        assert not re.search(r"[äöüÄÖÜß]", text), f"{s.name}: Umlaut gefunden"


ERSATZ = re.compile(r"(?i)\b(?:zurueck|ueber|fuer|laeuft|pruef|geraet|loesch|ausfuehr|vollstaend|abhaengig|unveraendert"
                    r"|aender|ergaenz|naechst|laesst|haelt|ruecknahme|weboberflaeche|startmenue|eintraege|waehl|gueltig)")


def test_installer_schreibt_umlaute():
    """Installer und Deinstallation sprechen mit dem Administrator: echte Umlaute in jeder Ausgabe."""
    for name in ("install.ps1", "uninstall.ps1"):
        for nr, zeile in _code_zeilen((WURZEL / "windows" / name).read_text(encoding="utf-8-sig")):
            for text in re.findall(r'"((?:`.|[^"`])*)"', zeile):
                frei = re.sub(r"\$\(?[\w:.]+|\w+\.json|\w+\\", "", text)
                assert not ERSATZ.search(frei), f"{name}:{nr}: {text}"


def test_pruefskripte_suchen_keine_texte_in_ersatzschreibung():
    """Die echten Windows-Läufe vergleichen Ausgaben und Quelltext des Installers. Ein Muster mit „ue“ träfe dort nie
    und fiele erst in der CI auf. Schreibweise: `.{1,2}` für den Umlaut, das trifft auch frühere Fassungen."""
    for pfad in ("tests/installer_echt.ps1", "tools/offline_probe.ps1"):
        for nr, zeile in enumerate((WURZEL / pfad).read_text(encoding="utf-8-sig").splitlines(), 1):
            for _q, muster in re.findall(r"""-(?:not|c|i)?(?:match|like|replace) (["'])(.*?)\1""", zeile):
                assert not ERSATZ.search(muster), f"{pfad}:{nr}: {muster}"


def test_powershell_in_tests_nur_ueber_ps_run():
    """Sonst liest der Test die Ausgabe unter Windows in der falschen Codepage; auf dem Mac und unter Linux fällt das
    nicht auf."""
    for t in (WURZEL / "tests").glob("test_*.py"):
        for nr, zeile in enumerate(t.read_text(encoding="utf-8").splitlines(), 1):
            assert not re.search(r"subprocess\.run\(\[(?:_ps\(\)|ps,|shutil\.which\(.powershell|.pwsh.)", zeile) \
                or "re.search" in zeile, f"{t.name}:{nr}"


def test_ps_run_liest_beide_codepages(tmp_path):
    import sys

    from ps_lauf import ps_run
    for kodierung in ("utf-8", "cp850"):
        r = ps_run([sys.executable, "-c", f"import sys; sys.stdout.buffer.write('für Geräte\\r\\n'.encode('{kodierung}'))"],
                   text=True, timeout=30)
        if kodierung == "utf-8" or sys.platform != "win32":     # unter Windows gilt die Codepage des Rechners
            assert r.stdout == "für Geräte\n"
