"""`--teil=I/N`: die Teile ergeben zusammen genau alle Tests, jeder Test steht in genau einem.

Verteilt die Browser-Tests der CI auf mehrere Jobs. Ginge ein Test bei der Aufteilung
verloren, bliebe der Lauf grün — deshalb prüft dieser Test die Zerlegung selbst.
"""
import pytest

from conftest import teil_auswaehlen


@pytest.mark.parametrize("anzahl, teile", [(0, 3), (1, 3), (7, 3), (10, 2), (10, 10), (3, 5)])
def test_teile_decken_alles_genau_einmal_ab(anzahl, teile):
    items = list(range(anzahl))
    gesehen = []
    for i in range(1, teile + 1):
        behalten, abgewaehlt = teil_auswaehlen(items, f"{i}/{teile}")
        assert sorted(behalten + abgewaehlt) == items
        gesehen += behalten
    assert sorted(gesehen) == items


@pytest.mark.parametrize("teil", ["0/3", "4/3", "x", "1/", "2"])
def test_ungueltige_angabe_wird_abgelehnt(teil):
    with pytest.raises((pytest.UsageError, ValueError)):
        teil_auswaehlen([1, 2, 3], teil)


def test_teil_option_wirkt_im_echten_lauf(pytester=None):
    import subprocess
    import sys
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "test_x.py").write_text("\n".join(f"def test_{k}(): pass" for k in range(7)))
        (Path(d) / "conftest.py").write_text(
            "import importlib.util as u\n"
            "s = u.spec_from_file_location('projekt_conftest', %r)\nm = u.module_from_spec(s)\ns.loader.exec_module(m)\n"
            "pytest_addoption = m.pytest_addoption\npytest_collection_modifyitems = m.pytest_collection_modifyitems\n"
            % str(Path(__file__).parent / "conftest.py"))
        ergebnis = []
        for i in (1, 2, 3):
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--teil={i}/3", d],
                               capture_output=True, text=True, timeout=60)
            ergebnis.append(r.stdout)
        gezaehlt = [int(s.strip().split()[0]) for r in ergebnis for s in r.splitlines()
                    if " passed" in s and s.strip()[0].isdigit()]
        assert gezaehlt == [3, 2, 2] and sum(gezaehlt) == 7, ergebnis
