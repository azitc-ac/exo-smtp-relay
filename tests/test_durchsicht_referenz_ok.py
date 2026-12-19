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


# ── Vermerk „angesehen“: jede geänderte oder neue Szene trägt in der Vermerkdatei die Bildsumme ──

P1 = "0123456789ab"      # Summe eines Bildes (zwölf Hexzeichen)
PNG = b"\x89PNG\r\n\x1a\n" + bytes(200)


def _zeile(name, text="x", ok=True, p=P1):
    sig = g.signatur_packen(bytes([5] * 64))
    return f"{name}\tH=100\tT={text}\tS={sig}" + (f"\tP={p}" if p else "") + ("\tok" if ok else "") + "\n"


def test_referenz_der_laufenden_fassung_hat_alle_geaenderten_szenen_als_angesehen():
    version = (WURZEL / "VERSION").read_text(encoding="utf-8").strip()
    if g.fassung(version) < g.ANGESEHEN_AB:
        pytest.skip(f"Pflicht gilt ab {'.'.join(map(str, g.ANGESEHEN_AB))}")
    datei = WURZEL / "docs" / "durchsicht" / f"{version}.txt"
    if not datei.exists():
        pytest.skip("noch keine Referenzdatei zur Fassung")
    vor = g.vorreferenz(version)
    assert vor is not None, "keine Vorreferenz zum Vergleichen"
    if not g.vermerke_vorhanden():
        pytest.skip("Ordner der Vermerke nicht gesetzt (CI); verbindlich ist `vermerke` vor dem Tag")
    offen = g.geaendert_ohne_ansicht(g.zeilen_lesen(datei.read_text(encoding="utf-8")),
                                     g.zeilen_lesen(vor.read_text(encoding="utf-8")), g.vermerke_lesen(version))
    assert not offen, (f"Szenen mit geänderter Summe gegenüber {vor.name} ohne Vermerk: {offen[:5]} … "
                       f"({len(offen)}). Ansehen und mit `abnahme … --angesehen MUSTER` eintragen.")


def test_geaenderte_szene_ohne_angesehen_ist_offen_gegenprobe():
    vor = g.zeilen_lesen(_zeile("a") + _zeile("b"))
    # b unverändert, a geändert (Text), c neu
    neu = g.zeilen_lesen(_zeile("a", text="anders") + _zeile("b") + _zeile("c"))
    assert g.geaendert_ohne_ansicht(neu, vor) == ["a", "c"]
    assert g.geaendert_ohne_ansicht(neu, vor, {"b": P1}) == ["a", "c"]          # ein Vermerk für eine andere Szene hilft nicht


def test_angesehen_mit_der_bildsumme_schliesst_die_szene():
    vor = g.zeilen_lesen(_zeile("a"))
    neu = g.zeilen_lesen(_zeile("a", text="anders"))
    assert g.geaendert_ohne_ansicht(neu, vor, {"a": P1}) == []


@pytest.mark.parametrize("wert", ["Max", "2026-12-12", "Max 12.12.2026", " ", "zzzz", "0123456789a", "0123456789abc",
                                  "0123456789AB", f"Max Mustermann 2026-12-12 {P1}", f"2026-12-12 {P1}"])
def test_unvollstaendiges_angesehen_gilt_nicht(wert):
    vor = g.zeilen_lesen(_zeile("a"))
    neu = g.zeilen_lesen(_zeile("a", text="anders"))
    assert g.geaendert_ohne_ansicht(neu, vor, {"a": wert}) == ["a"]


def test_die_bildsumme_im_eintrag_muss_die_der_zeile_sein():
    """„angesehen“ hängt an genau diesem Bild: Wird das Bild danach ein anderes (andere Summe in der Zeile), gilt der
    Eintrag nicht mehr; ohne Summe in der Zeile gilt er auch nicht."""
    vor = g.zeilen_lesen(_zeile("a"))
    v = {"a": P1}
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders")), vor, v) == []
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders", p="ba9876543210")), vor, v) == ["a"]
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders", p="")), vor, v) == ["a"]


def test_unveraenderte_szene_braucht_kein_angesehen():
    vor = g.zeilen_lesen(_zeile("a") + _zeile("b"))
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a") + _zeile("b")), vor) == []


def test_ok_bleibt_erkennbar_auch_mit_der_neuen_spalte():
    roh = "# Kopf\n" + _zeile("a") + _zeile("b", ok=False)
    assert g.ohne_ok(roh) == ["b"]


# ── der Befehl `abnahme … --angesehen …` ──

def _aufbau(tmp_path, monkeypatch, namen, bilder=True):
    monkeypatch.setattr(g, "VERMERKE", tmp_path / "ablage" / "vermerke")
    (tmp_path / "ablage").mkdir(parents=True)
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
    v = g.vermerke_lesen("0.3.25-beta")
    assert v == {"erste-x": z["erste-x"]["P"]} and len(z["erste-x"]["P"]) == 12
    assert g.geaendert_ohne_ansicht(z, g.zeilen_lesen((abn / "0.3.24-beta.txt").read_text(encoding="utf-8")), v) == ["zweite-x"]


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
    assert set(g.vermerke_lesen("0.3.25-beta")) == {"erste-x", "zweite-x"}
    (ordner / "erste-x.png").write_bytes(PNG + b"anderes Bild")                                  # ein anderes Bild …
    assert _abnahme(ordner, "--angesehen", "zweite-x") == 0
    assert set(g.vermerke_lesen("0.3.25-beta")) == {"zweite-x"}                                   # … gilt der alte Eintrag nicht


def test_alter_vermerk_mit_name_und_datum_gilt_nicht_mehr(tmp_path, monkeypatch):
    """Name und Datum stehen nicht im Repo; ein Eintrag im früheren Format zählt nicht als angesehen."""
    vor = g.zeilen_lesen(_zeile("a"))
    assert g.geaendert_ohne_ansicht(g.zeilen_lesen(_zeile("a", text="anders")), vor, {"a": f"Max Mustermann 2026-12-12 {P1}"}) == ["a"]


def test_abnahme_lehnt_wer_ab(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x"])
    assert _abnahme(ordner, "--wer", "Max Mustermann", "--angesehen", "erste-x") == 2
    assert not (abn / "0.3.25-beta.txt").exists()


def test_der_vermerk_steht_in_der_vermerkdatei_und_nicht_in_der_referenz(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x"])
    assert _abnahme(ordner, "--angesehen", "erste-x") == 0
    oeffentlich = (abn / "0.3.25-beta.txt").read_text(encoding="utf-8")
    assert "angesehen" not in oeffentlich
    zeile = [t for t in g.vermerke_pfad("0.3.25-beta").read_text(encoding="utf-8").splitlines() if t.startswith("erste-x")][0]
    assert re.fullmatch(r"erste-x\tangesehen=[0-9a-f]{12}", zeile), zeile


def test_ohne_erreichbaren_vermerkordner_wird_der_vermerk_abgelehnt_und_nichts_geschrieben(tmp_path, monkeypatch):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x"])
    monkeypatch.setattr(g, "VERMERKE", tmp_path / "gibts-nicht" / "x" / "vermerke")
    assert _abnahme(ordner, "--angesehen", "erste-x") == 2
    assert not (abn / "0.3.25-beta.txt").exists()


def test_keine_oeffentliche_referenzdatei_enthaelt_den_vermerk():
    """In docs/durchsicht stehen nur Bildsummen."""
    mit = [d.name for d in sorted((WURZEL / "docs" / "durchsicht").glob("*.txt")) if "angesehen" in d.read_text(encoding="utf-8")]
    assert not mit, f"Vermerk „angesehen“ gehört in die Vermerkdatei, nicht in: {mit}"


def test_sperre_vor_dem_tag(tmp_path, monkeypatch, capsys):
    ordner, abn = _aufbau(tmp_path, monkeypatch, ["erste-x", "zweite-x"])
    assert _abnahme(ordner, "--angesehen", "erste-x") == 0
    assert g.vermerke_sperre("0.3.25-beta") == 1                                                  # zweite-x ohne Vermerk
    assert "OHNE VERMERK zweite-x" in capsys.readouterr().out
    assert _abnahme(ordner, "--angesehen", "zweite-x") == 0
    assert g.vermerke_sperre("0.3.25-beta") == 0
    # Gegenprobe: Vermerk weg → Sperre zu; Ordner weg → Sperre zu (kein Überspringen)
    g.vermerke_pfad("0.3.25-beta").unlink()
    assert g.vermerke_sperre("0.3.25-beta") == 1
    monkeypatch.setattr(g, "VERMERKE", tmp_path / "gibts-nicht" / "x" / "vermerke")
    assert g.vermerke_sperre("0.3.25-beta") == 1
    assert g.vermerke_sperre("9.9.9-beta") == 1                                                   # keine Referenz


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
