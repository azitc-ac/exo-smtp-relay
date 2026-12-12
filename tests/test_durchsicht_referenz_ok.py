"""Eine Referenzdatei der Oberflächenbilder zur laufenden Fassung gilt nur, wenn jede Zeile mit „ok“
(= Bild angesehen) endet; sonst weist die Prüfung vor der Veröffentlichung alle Bilder ab."""
import importlib.util
from pathlib import Path

import re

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


# ── Spalte „angesehen“: jede geänderte oder neue Szene ist mit Name, Datum und Bildsumme als angesehen eingetragen ──

P1 = "0123456789ab"      # Summe eines Bildes (zwölf Hexzeichen)
PNG = b"\x89PNG\r\n\x1a\n" + bytes(200)


def _zeile(name, text="x", ok=True, angesehen="", p=P1):
    sig = g.signatur_packen(bytes([5] * 64))
    return (f"{name}\tH=100\tT={text}\tS={sig}" + (f"\tP={p}" if p else "") + ("\tok" if ok else "")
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
                       f"({len(offen)}). Ansehen und mit `abnahme … --angesehen MUSTER` eintragen.")


def test_geaenderte_szene_ohne_angesehen_ist_offen_gegenprobe():
    vor = g.zeilen_lesen(_zeile("a") + _zeile("b"))
    # b unverändert, a geändert (Text), c neu
    neu = g.zeilen_lesen(_zeile("a", text="anders") + _zeile("b") + _zeile("c"))
    assert g.geaendert_ohne_ansicht(neu, vor) == ["a", "c"]


def test_angesehen_mit_der_bildsumme_schliesst_die_szene():
    vor = g.zeilen_lesen(_zeile("a"))
    neu = g.zeilen_lesen(_zeile("a", text="anders", angesehen=P1))
    assert g.geaendert_ohne_ansicht(neu, vor) == []


@pytest.mark.parametrize("wert", ["Max", "2026-12-12", "Max 12.12.2026", " ", "zzzz", "0123456789a", "0123456789abc",
                                  "0123456789AB", f"Max Mustermann 2026-12-12 {P1}", f"2026-12-12 {P1}"])
def test_unvollstaendiges_angesehen_gilt_nicht(wert):
    vor = g.zeilen_lesen(_zeile("a"))
    neu = g.zeilen_lesen(_zeile("a", text="anders", angesehen=wert))
    assert g.geaendert_ohne_ansicht(neu, vor) == ["a"]


def test_die_bildsumme_im_eintrag_muss_die_der_zeile_sein():
    """„angesehen“ hängt an genau diesem Bild: Wird das Bild danach ein anderes (andere Summe in der Zeile), gilt der
    Eintrag nicht mehr; ohne Summe in der Zeile gilt er auch nicht."""
    vor = g.zeilen_lesen(_zeile("a"))
    eintrag = P1
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders", angesehen=eintrag)), vor) == []
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders", angesehen=eintrag, p="ba9876543210")), vor) == ["a"]
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders", angesehen=eintrag, p="")), vor) == ["a"]


def test_unveraenderte_szene_braucht_kein_angesehen():
    vor = g.zeilen_lesen(_zeile("a") + _zeile("b"))
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a") + _zeile("b")), vor) == []


def test_ok_bleibt_erkennbar_auch_mit_der_neuen_spalte():
    roh = "# Kopf\n" + _zeile("a", angesehen=P1) + _zeile("b", ok=False)
    assert g.ohne_ok(roh) == ["b"]


# ── der Befehl `abnahme … --angesehen …` ──

def _aufbau(tmp_path, monkeypatch, namen, bilder=True):
    ordner = tmp_path / "bilder"
    ordner.mkdir()
    sig = g.signatur_packen(bytes([5] * 64))
    (ordner / "summen.txt").write_text("".join(g.zeile(n, 1, "t1", sig) + "\n" for n in namen), encoding="utf-8")
    if bilder:
        for n in namen:
            (ordner / f"{n}.png").write_bytes(PNG + n.encode())
    abn = tmp_path / "abnahme"
    abn.mkdir()
    (abn / "0.3.24-beta.txt").write_text("# K\n" + "".join(g.zeile(n, 1, "t0", sig) + "\tok\n" for n in namen), encoding="utf-8")
    monkeypatch.setattr(g, "ABNAHME", abn)
    return ordner, abn


def _abnahme(ordner, *args):
    return g.main(["x", "abnahme", str(ordner), "0.3.25-beta", *args])


def test_abnahme_traegt_die_bildsumme_nur_fuer_die_gewaehlten_szenen_ein(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x", "zweite-x"])
    assert _abnahme(ordner, "--angesehen", "erste-*") == 0
    z = g.zeilen_lesen((abn / "0.3.25-beta.txt").read_text(encoding="utf-8"))
    assert z["erste-x"]["angesehen"] == z["erste-x"]["P"] and len(z["erste-x"]["P"]) == 12
    assert z["zweite-x"]["angesehen"] == ""
    assert g.geaendert_ohne_ansicht(z, g.zeilen_lesen((abn / "0.3.24-beta.txt").read_text(encoding="utf-8"))) == ["zweite-x"]


def test_ein_muster_mit_mehr_als_zehn_szenen_wird_abgelehnt_gegenprobe(tmp_path, monkeypatch):
    namen = [f"szene-{i:02d}" for i in range(11)]
    ordner, abn = _aufbau(tmp_path, monkeypatch, namen)
    assert _abnahme(ordner, "--angesehen", "*") == 2
    assert not (abn / "0.3.25-beta.txt").exists(), "bei Ablehnung wird nichts geschrieben"
    # Gegenprobe: genau zehn gehen
    assert _abnahme(ordner, "--angesehen", ",".join(namen[:10])) == 0


def test_ohne_lesbares_bild_im_ordner_wird_abgelehnt_gegenprobe(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x", "zweite-x"], bilder=False)
    assert _abnahme(ordner, "--angesehen", "erste-x") == 2
    (ordner / "erste-x.png").write_bytes(b"kein Bild")                                        # da, aber unlesbar
    assert _abnahme(ordner, "--angesehen", "erste-x") == 2
    (ordner / "erste-x.png").write_bytes(PNG)
    assert _abnahme(ordner, "--angesehen", "erste-x") == 0


def test_ein_muster_ohne_treffer_wird_abgelehnt(tmp_path, monkeypatch):
    ordner, _ = _aufbau(tmp_path, monkeypatch, ["erste-x"])
    assert _abnahme(ordner, "--angesehen", "gibtsnicht-*") == 2


def test_mehrere_aufrufe_ergaenzen_sich_und_ein_geaendertes_bild_streicht_den_eintrag(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x", "zweite-x"])
    assert _abnahme(ordner, "--angesehen", "erste-x") == 0
    assert _abnahme(ordner, "--angesehen", "zweite-x") == 0
    datei = abn / "0.3.25-beta.txt"
    z = g.zeilen_lesen(datei.read_text(encoding="utf-8"))
    assert z["erste-x"]["angesehen"] and z["zweite-x"]["angesehen"]
    (ordner / "erste-x.png").write_bytes(PNG + b"anderes Bild")                                  # ein anderes Bild …
    assert _abnahme(ordner, "--angesehen", "zweite-x") == 0
    z = g.zeilen_lesen(datei.read_text(encoding="utf-8"))
    assert z["erste-x"]["angesehen"] == "" and z["zweite-x"]["angesehen"]                         # … gilt der alte Eintrag nicht


def test_alter_vermerk_mit_name_und_datum_gilt_nicht_mehr(tmp_path, monkeypatch):
    """Name und Datum stehen nicht im Repo; ein Eintrag im früheren Format zählt nicht als angesehen."""
    vor = g.zeilen_lesen(_zeile("a"))
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders", angesehen=f"Max Mustermann 2026-12-12 {P1}")), vor) == ["a"]


def test_abnahme_lehnt_wer_ab(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x"])
    assert _abnahme(ordner, "--wer", "Max Mustermann", "--angesehen", "erste-x") == 2
    assert not (abn / "0.3.25-beta.txt").exists()


def test_der_eintrag_in_der_referenz_enthaelt_keinen_namen_und_kein_datum(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x"])
    assert _abnahme(ordner, "--angesehen", "erste-x") == 0
    zeile = [t for t in (abn / "0.3.25-beta.txt").read_text(encoding="utf-8").splitlines() if t.startswith("erste-x")][0]
    eintrag = [t for t in zeile.split("\t") if t.startswith("angesehen=")][0]
    assert re.fullmatch(r"angesehen=[0-9a-f]{12}", eintrag), eintrag


def test_die_beta_derselben_nummer_ist_die_vorreferenz_der_stable(tmp_path, monkeypatch):
    abn = tmp_path / "abnahme"
    abn.mkdir()
    for name in ("0.3.25-beta", "0.3.26-beta", "0.3.27-beta"):
        (abn / f"{name}.txt").write_text("# K\n", encoding="utf-8")
    assert g.vorreferenz("0.3.26", abn).name == "0.3.26-beta.txt"          # Beförderung: gleiche Oberfläche
    assert g.vorreferenz("0.3.26-beta", abn).name == "0.3.25-beta.txt"     # die Beta sieht die Stable nicht als Vorgängerin
    (abn / "0.3.26.txt").write_text("# K\n", encoding="utf-8")
    assert g.vorreferenz("0.3.27-beta", abn).name == "0.3.26.txt"
    assert g.vorreferenz("0.3.26-beta", abn).name == "0.3.25-beta.txt"
