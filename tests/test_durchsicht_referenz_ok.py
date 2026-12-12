"""Eine Referenzdatei der Oberflächenbilder zur laufenden Fassung gilt nur, wenn jede Zeile mit „ok“
(= Bild angesehen) endet; sonst weist die Prüfung vor der Veröffentlichung alle Bilder ab."""
import importlib.util
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("durchsicht_gate", WURZEL / "tools" / "durchsicht_gate.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def test_referenzdatei_der_laufenden_fassung_ist_ganz_bestaetigt():
    version = (WURZEL / "VERSION").read_text(encoding="utf-8").strip()
    datei = WURZEL / "docs" / "durchsicht" / f"{version}.txt"
    if not datei.exists():
        pytest.skip("noch keine Referenzdatei zur Fassung")
    offen = g.ohne_ok(datei.read_text(encoding="utf-8"))
    assert not offen, f"nicht mit „ok“ bestätigt: {offen[:5]} … ({len(offen)} Zeilen)"


def test_erkennung_gegenprobe():
    roh = "# Kopf\nbild-a\tH=1\tT=x\tS=y\nbild-b\tH=1\tT=x\tS=y\tok\n"
    assert g.ohne_ok(roh) == ["bild-a"]
    assert g.ohne_ok(roh.replace("bild-a\tH=1\tT=x\tS=y", "bild-a\tH=1\tT=x\tS=y\tok")) == []


# ── Spalte „angesehen“: jede geänderte oder neue Szene ist mit Name und Datum als angesehen eingetragen ──

def _zeile(name, text="x", ok=True, angesehen=""):
    sig = g.signatur_packen(bytes([5] * 64))
    return (f"{name}\tH=100\tT={text}\tS={sig}" + ("\tok" if ok else "")
            + (f"\tangesehen={angesehen}" if angesehen else "") + "\n")


def test_referenz_der_laufenden_fassung_hat_alle_geaenderten_szenen_als_angesehen():
    version = (WURZEL / "VERSION").read_text(encoding="utf-8").strip()
    if g.fassung(version) < g.ANGESEHEN_AB:
        pytest.skip(f"Pflicht gilt ab {'.'.join(map(str, g.ANGESEHEN_AB))}")
    datei = WURZEL / "docs" / "durchsicht" / f"{version}.txt"
    if not datei.exists():
        pytest.skip("noch keine Referenzdatei zur Fassung")
    vor = g.vorreferenz(version)
    assert vor is not None, "keine Vorreferenz zum Vergleichen"
    offen = g.geaendert_ohne_ansicht(g.zeilen_lesen(datei.read_text(encoding="utf-8")),
                                     g.zeilen_lesen(vor.read_text(encoding="utf-8")))
    assert not offen, (f"Szenen mit geänderter Summe gegenüber {vor.name} ohne „angesehen“: {offen[:5]} … "
                       f"({len(offen)}). Ansehen und mit `abnahme … --wer NAME --angesehen MUSTER` eintragen.")


def test_geaenderte_szene_ohne_angesehen_ist_offen_gegenprobe():
    vor = g.zeilen_lesen(_zeile("a") + _zeile("b"))
    # b unverändert, a geändert (Text), c neu
    neu = g.zeilen_lesen(_zeile("a", text="anders") + _zeile("b") + _zeile("c"))
    assert g.geaendert_ohne_ansicht(neu, vor) == ["a", "c"]


def test_angesehen_mit_wer_und_datum_schliesst_die_szene():
    vor = g.zeilen_lesen(_zeile("a"))
    neu = g.zeilen_lesen(_zeile("a", text="anders", angesehen="Max Mustermann 2026-12-12"))
    assert g.geaendert_ohne_ansicht(neu, vor) == []


@pytest.mark.parametrize("wert", ["Max", "2026-12-12", "Max 12.12.2026", " "])
def test_unvollstaendiges_angesehen_gilt_nicht(wert):
    vor = g.zeilen_lesen(_zeile("a"))
    neu = g.zeilen_lesen(_zeile("a", text="anders", angesehen=wert))
    assert g.geaendert_ohne_ansicht(neu, vor) == ["a"]


def test_unveraenderte_szene_braucht_kein_angesehen():
    vor = g.zeilen_lesen(_zeile("a") + _zeile("b"))
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a") + _zeile("b")), vor) == []


def test_ok_bleibt_erkennbar_auch_mit_der_neuen_spalte():
    roh = "# Kopf\n" + _zeile("a", angesehen="Max Mustermann 2026-12-12") + _zeile("b", ok=False)
    assert g.ohne_ok(roh) == ["b"]


def test_abnahme_traegt_wer_und_datum_nur_fuer_die_gewaehlten_szenen_ein(tmp_path, monkeypatch):
    """Der Befehl `abnahme … --wer --angesehen`: nur passende Szenen bekommen die Spalte; die Meldung nennt den Rest."""
    ordner = tmp_path / "bilder"
    ordner.mkdir()
    sig = g.signatur_packen(bytes([5] * 64))
    (ordner / "summen.txt").write_text(
        g.zeile("erste-x", 1, "t1", sig) + "\n" + g.zeile("zweite-x", 1, "t2", sig) + "\n", encoding="utf-8")
    abn = tmp_path / "abnahme"
    abn.mkdir()
    (abn / "0.3.24-beta.txt").write_text("# K\n" + g.zeile("erste-x", 1, "t0", sig) + "\tok\n", encoding="utf-8")
    monkeypatch.setattr(g, "ABNAHME", abn)
    assert g.main(["x", "abnahme", str(ordner), "0.3.25-beta", "--wer", "Max Mustermann", "--angesehen", "erste-*"]) == 0
    z = g.zeilen_lesen((abn / "0.3.25-beta.txt").read_text(encoding="utf-8"))
    assert z["erste-x"]["angesehen"].startswith("Max Mustermann 20") and z["zweite-x"]["angesehen"] == ""
    assert g.geaendert_ohne_ansicht(z, g.zeilen_lesen((abn / "0.3.24-beta.txt").read_text(encoding="utf-8"))) == ["zweite-x"]
