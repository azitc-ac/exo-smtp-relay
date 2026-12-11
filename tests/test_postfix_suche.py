"""postfix_suche: rein, ohne Relay-Umgebung (nur die Datei selbst wird geladen)."""
import importlib.util
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("postfix_suche", WURZEL / "app" / "postfix_suche.py")
ps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ps)


def _datei(tmp_path, name, zeilen, ende="\n"):
    p = tmp_path / name
    p.write_bytes(("\n".join(zeilen) + ende).encode())
    return p


def test_rueckwaerts_ueber_blockgrenzen_vollstaendig(tmp_path):
    z = [f"zeile {i:04d} " + "x" * (i % 37) for i in range(400)]
    p = _datei(tmp_path, "a", z)
    for block in (1, 7, 64, 1000, 10**6):
        assert list(reversed(list(ps.zeilen_rueckwaerts(p, block)))) == [s.encode() for s in z], block


def test_ohne_zeilenende_am_schluss_und_leere_datei(tmp_path):
    assert list(ps.zeilen_rueckwaerts(_datei(tmp_path, "a", ["eins", "zwei"], ende=""), 4)) == [b"zwei", b"eins"]
    assert list(ps.zeilen_rueckwaerts(_datei(tmp_path, "b", []), 4)) == []


def test_findet_auch_aeltere_treffer_ueber_die_ganze_datei(tmp_path):
    """Gegenprobe zur früheren Grenze von 20 MB je Datei: der Treffer ganz am Anfang wird gefunden."""
    z = ["status=bounced alt"] + [f"status=sent {i}" for i in range(3000)]
    p = _datei(tmp_path, "a", z)
    r = ps.suchen([p], "BOUNCED", 10, block=512)
    assert r["zeilen"] == ["status=bounced alt"] and not r["unvollstaendig"] and not r["gekuerzt"]


def test_neueste_zuerst_ueber_mehrere_dateien_und_kuerzung(tmp_path):
    neu = _datei(tmp_path, "neu", ["n1", "n2", "n3"])
    alt = _datei(tmp_path, "alt", ["a1", "a2"])
    r = ps.suchen([neu, alt], "", 4)
    assert r["zeilen"] == ["a2", "n1", "n2", "n3"] and r["gekuerzt"]
    r = ps.suchen([neu, alt], "", 10)
    assert r["zeilen"] == ["a1", "a2", "n1", "n2", "n3"] and not r["gekuerzt"]


def test_mengengrenze_meldet_unvollstaendig_statt_still_abzuschneiden(tmp_path):
    z = ["treffer"] + [f"nichts {i}" for i in range(2000)]
    p = _datei(tmp_path, "a", z)
    r = ps.suchen([p], "treffer", 5, max_bytes=2000, block=256)
    assert r["unvollstaendig"] and r["zeilen"] == []          # der alte Treffer lag hinter der Grenze
    assert not ps.suchen([p], "treffer", 5, max_bytes=10**7, block=256)["unvollstaendig"]


def test_zeitgrenze_meldet_unvollstaendig(tmp_path):
    p = _datei(tmp_path, "a", [f"zeile {i}" for i in range(20000)])
    takte = iter(range(10**6))
    r = ps.suchen([p], "gibtsnicht", 5, max_sekunden=3, uhr=lambda: next(takte) * 1.0, block=4096)
    assert r["unvollstaendig"]


def test_unlesbare_datei_wird_uebersprungen(tmp_path):
    ok = _datei(tmp_path, "ok", ["x1"])
    r = ps.suchen([tmp_path / "fehlt", ok], "x", 5)
    assert r["zeilen"] == ["x1"]


def _gz(tmp_path, name, zeilen):
    import gzip
    p = tmp_path / name
    with gzip.open(p, "wb") as f:
        f.write(("\n".join(zeilen) + "\n").encode())
    return p


def test_gz_dateien_werden_vorwaerts_gelesen_und_neueste_treffer_zuerst(tmp_path):
    neu = _datei(tmp_path, "postfix.log", ["n1 bounce", "n2"])
    gz1 = _gz(tmp_path, "postfix.log.20261210.gz", ["g1 bounce", "g2", "g3 bounce"])
    gz2 = _gz(tmp_path, "postfix.log.20261209.gz", ["h1 bounce", "h2"])
    r = ps.suchen([neu, gz1, gz2], "bounce", 10, block=5)
    assert r["zeilen"] == ["h1 bounce", "g1 bounce", "g3 bounce", "n1 bounce"] and not r["gekuerzt"]
    r = ps.suchen([neu, gz1, gz2], "bounce", 2, block=5)
    assert r["zeilen"] == ["g3 bounce", "n1 bounce"] and r["gekuerzt"]      # die jüngsten zwei


def test_gz_mit_mengengrenze_ist_unvollstaendig_und_ganze_zeilen_ueber_blockgrenzen(tmp_path):
    z = [f"zeile {i:05d} abc" for i in range(3000)]
    gz = _gz(tmp_path, "postfix.log.1.gz", z)
    assert list(ps.zeilen_gz(gz, 7)) == [s.encode() for s in z]
    assert ps.suchen([gz], "zeile", 5, max_bytes=1000)["unvollstaendig"]
    assert not ps.suchen([gz], "zeile 02999", 5)["unvollstaendig"]


def test_crlf_datei_liefert_zeilen_ohne_wagenruecklauf(tmp_path):
    """Windows schreibt Textdateien mit CRLF: Die Zeilen enden nie auf \\r, auch nicht an Blockgrenzen."""
    z = [f"zeile {i:03d} status=bounced (550 5.1.1)" for i in range(120)]
    p = tmp_path / "crlf"
    p.write_bytes(("\r\n".join(z) + "\r\n").encode())
    for block in (1, 2, 7, 64, 10**6):
        assert list(reversed(list(ps.zeilen_rueckwaerts(p, block)))) == [s.encode() for s in z], block
    treffer = ps.suchen([p], "bounced", 1000)["zeilen"]
    assert treffer == z
    import gzip
    g = tmp_path / "crlf.gz"
    g.write_bytes(gzip.compress(("\r\n".join(z) + "\r\n").encode()))
    for block in (1, 7, 10**6):
        assert list(ps.zeilen_gz(g, block)) == [s.encode() for s in z], block
