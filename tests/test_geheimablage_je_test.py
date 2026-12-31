"""Jeder Test beginnt mit leerer Geheimablage im gemeinsamen Datenordner (conftest._schluesselordner_je_test).

Sonst hinterließe ein Test, der über die Oberfläche speichert, einen Bestand mit seinem Schlüssel, und jeder spätere
Test desselben Prozesses, der die Ablage liest, scheiterte an „Schlüssel fehlt“. Der erste Test hinterlässt genau das;
der zweite läuft im selben Prozess danach, wenn beide auf denselben Arbeiter fallen (ohne Verteilung immer)."""


def test_1_hinterlaesst_einen_bestand():
    import geheimspeicher
    geheimspeicher.schreiben("probe-je-test", "x")
    assert (geheimspeicher.ordner() / geheimspeicher.BESTAND).exists()


def test_2_findet_keinen_fremden_bestand():
    import geheimspeicher
    assert geheimspeicher.lesen("probe-je-test") is None
