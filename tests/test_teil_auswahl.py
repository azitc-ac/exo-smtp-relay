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


def test_option_ist_angemeldet_und_wirkt_auf_die_gesammelten_tests():
    """Ohne Unterlauf (ein zweiter pytest-Prozess lud die conftest unter Windows doppelt): die Option
    wird angemeldet, und die Auswahl hängt die abgewählten Tests aus und lässt die gewählten stehen."""
    import conftest

    class Parser:
        namen = []

        def addoption(self, name, **kw):
            self.namen.append(name)

    p = Parser()
    conftest.pytest_addoption(p)
    assert p.namen == ["--teil"]

    class Haken:
        abgewaehlt = []

        def pytest_deselected(self, items):
            self.abgewaehlt += items

    class Konfig:
        hook = Haken()

        def __init__(self, teil):
            self.teil = teil

        def getoption(self, name):
            assert name == "--teil"
            return self.teil

    items = list(range(7))
    k = Konfig("2/3")
    conftest.pytest_collection_modifyitems(k, items)
    assert items == [1, 4] and sorted(k.hook.abgewaehlt) == [0, 2, 3, 5, 6]
    alle = list(range(7))
    conftest.pytest_collection_modifyitems(Konfig(""), alle)
    assert alle == list(range(7)), "ohne --teil bleibt alles"
