"""Betriebssystem-Anzeige: Versionsvergleich nach dpkg-Regeln, Inventar gegen Referenz, Zustände der Karte."""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

import pytest
from test_docker_update import docker_anlage, schluessel  # noqa: F401
from test_oberflaeche import client  # noqa: F401

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))
import os_inventar as oi  # noqa: E402


@pytest.mark.parametrize("a,b,erwartet", [
    ("1.0", "1.0", 0), ("1.0~rc1", "1.0", -1), ("1.0", "1.0~rc1", 1), ("1:1.0", "2.0", 1),
    ("1.0-1", "1.0-2", -1), ("1.0+deb12u1", "1.0", 1), ("2.10", "2.9", 1), ("1.2.3-1+b1", "1.2.3-1", 1),
    ("1.0a", "1.0", 1), ("1.0-1~bpo12+1", "1.0-1", -1), ("6.1.0-54", "6.1.0-53", 1), ("20.10.24+dfsg1", "20.10.24+dfsg1", 0),
    ("1.0.0", "1.0", 1), ("0.9.9", "1.0", -1),
])
def test_version_vergleich_wie_dpkg(a, b, erwartet):
    assert oi.version_vergleich(a, b) == erwartet
    assert oi.version_vergleich(b, a) == -erwartet


def _inv(pakete, kernel="6.1.0-54-cloud-arm64", docker="20.10.24+dfsg1", os_id="debian", vid="12", arch="arm64"):
    return {"format": 1, "erzeugt": "2026-12-20T00:00:00Z", "os": {"id": os_id, "version_id": vid, "pretty": "Debian GNU/Linux"},
            "arch": arch, "kernel": kernel, "docker": docker, "pakete": pakete}


def _ablegen(daten, inv, ref=None, ref_ordner=None):
    (daten / oi.INVENTAR_DATEI).write_text(json.dumps(inv))
    if ref is not None:
        (ref_ordner / "debian12-arm64.json").write_text(json.dumps(ref))


def test_pakete_aus_dpkg_nur_installierte():
    text = "ii \tbash\t5.2-1\nrc \talt\t1.0\nii \tzlib1g\t1:1.2.13\nkaputt\n"
    assert oi.pakete_aus_dpkg(text) == {"bash": "5.2-1", "zlib1g": "1:1.2.13"}


def test_gleicher_stand_ist_ok(tmp_path):
    pk = {"bash": "5.2-1", "curl": "7.88.1-10+deb12u5"}
    ref_o = tmp_path / "ref"; ref_o.mkdir()
    _ablegen(tmp_path, _inv(pk), _inv(pk), ref_o)
    a = oi.anzeige(tmp_path, helfer_lebt=True, referenz_ordner=ref_o)
    assert a["zustand"] == "ok" and "2 Pakete verglichen" in a["text"]


def test_aelter_neuer_und_zusatzpakete_getrennt(tmp_path):
    ref_o = tmp_path / "ref"; ref_o.mkdir()
    ref = _inv({"bash": "5.2-2", "curl": "7.88.1-10+deb12u5", "libc6": "2.36-9+deb12u9"})
    inv = _inv({"bash": "5.2-1", "curl": "7.88.1-10+deb12u6", "libc6": "2.36-9+deb12u9", "lab-werkzeug": "1.0"})
    _ablegen(tmp_path, inv, ref, ref_o)
    a = oi.anzeige(tmp_path, helfer_lebt=True, referenz_ordner=ref_o)
    v = a["vergleich"]
    assert a["zustand"] == "abweichung"
    assert v["aelter"] == ["bash"] and v["neuer"] == 1 and v["gleich"] == 1 and v["nicht_in_referenz"] == 1
    assert "1 Pakete älter" in a["text"] and "lab-werkzeug" not in a["text"]


def test_nur_neuere_pakete_sind_keine_abweichung(tmp_path):
    ref_o = tmp_path / "ref"; ref_o.mkdir()
    _ablegen(tmp_path, _inv({"bash": "5.2-3"}), _inv({"bash": "5.2-2"}), ref_o)
    assert oi.anzeige(tmp_path, helfer_lebt=True, referenz_ordner=ref_o)["zustand"] == "ok"


def test_kernel_und_docker_abweichung(tmp_path):
    ref_o = tmp_path / "ref"; ref_o.mkdir()
    _ablegen(tmp_path, _inv({"a": "1"}, kernel="6.1.0-53-cloud-arm64", docker="20.10.23"), _inv({"a": "1"}), ref_o)
    a = oi.anzeige(tmp_path, helfer_lebt=True, referenz_ordner=ref_o)
    assert a["zustand"] == "abweichung"
    assert "Kernel 6.1.0-53-cloud-arm64 statt 6.1.0-54-cloud-arm64" in a["text"]
    assert "Docker 20.10.23 statt 20.10.24+dfsg1" in a["text"]


def test_raspberry_pi_wird_nicht_verglichen(tmp_path):
    ref_o = tmp_path / "ref"; ref_o.mkdir()
    ref = _inv({"raspi-config": "20250101+rpt1", "bash": "5.2-1"}, kernel="6.12.34+rpt-rpi-2712")
    inv = _inv({"raspi-config": "20240101+rpt1", "bash": "5.2-1"}, kernel="6.18.65+rpt-rpi-2712")
    _ablegen(tmp_path, inv, ref, ref_o)
    a = oi.anzeige(tmp_path, helfer_lebt=True, referenz_ordner=ref_o)
    assert a["zustand"] == "ok", a["text"]
    assert a["vergleich"]["rpi_nicht_verglichen"] == 1 and not a["vergleich"]["kernel_verglichen"]


def test_ohne_referenz_nur_inventar(tmp_path):
    ref_o = tmp_path / "ref"; ref_o.mkdir()
    _ablegen(tmp_path, _inv({"a": "1"}, vid="13", arch="amd64"))
    a = oi.anzeige(tmp_path, helfer_lebt=True, referenz_ordner=ref_o)
    assert a["zustand"] == "ohne_referenz" and "debian13-amd64" in a["text"]


def test_fremdes_system_hat_keine_referenz(tmp_path):
    inv = _inv({"a": "1"}, os_id="ubuntu")
    assert oi.referenz_name(inv) == ""


def test_dienst_alt_und_dienst_fehlt(tmp_path):
    assert oi.anzeige(tmp_path, helfer_lebt=True)["zustand"] == "dienst_alt"
    assert oi.anzeige(tmp_path, helfer_lebt=False)["zustand"] == "keine_daten"


def test_veraltetes_inventar(tmp_path):
    _ablegen(tmp_path, _inv({"a": "1"}))
    alt = time.time() - oi.ALTER_MAX_S - 60
    os.utime(tmp_path / oi.INVENTAR_DATEI, (alt, alt))
    assert oi.anzeige(tmp_path, helfer_lebt=True)["zustand"] == "veraltet"


def test_kaputte_datei_gilt_als_fehlend(tmp_path):
    (tmp_path / oi.INVENTAR_DATEI).write_text("{nicht json")
    assert oi.inventar_lesen(tmp_path) is None
    (tmp_path / oi.INVENTAR_DATEI).write_text(json.dumps({"format": 2, "pakete": {}}))
    assert oi.inventar_lesen(tmp_path) is None


@pytest.mark.parametrize("name", ["../etc/passwd", "debian12-arm64/../x", "debian12", "", "DEBIAN12-arm64"])
def test_referenzname_wird_streng_geprueft(name, tmp_path):
    assert oi.referenz_laden(name, tmp_path) is None


def test_ausgelieferte_referenzen_sind_gueltig():
    for f in (WURZEL / "app" / "os_referenz").glob("*.json"):
        d = json.loads(f.read_text())
        assert oi._gueltig(d), f.name
        assert f.stem == oi.referenz_name(d), f"{f.name}: Dateiname passt nicht zu Inhalt"


# ── Host-Skript ──────────────────────────────────────────────────────────────
def _skript():
    spec = importlib.util.spec_from_file_location("os_inventar_skript", WURZEL / "app" / "os_inventar_host.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_skript_schreibt_lesbare_datei(tmp_path, monkeypatch):
    m = _skript()
    ausgaben = {"pakete": "ii \tbash\t5.2-1\nrc \talt\t1\n", "kernel": "6.1.0-54", "arch": "arm64", "docker": "20.10.24"}
    monkeypatch.setattr(m, "_lauf", lambda k: ausgaben[k])
    assert m.main(["os_inventar_host.py", str(tmp_path)]) == 0
    assert (tmp_path / ".os-inventar.json").stat().st_mode & 0o777 == 0o644
    inv = oi.inventar_lesen(tmp_path)
    assert inv and inv["pakete"] == {"bash": "5.2-1"} and inv["arch"] == "arm64"


def test_skript_schreibt_nichts_bei_leerer_ausgabe(tmp_path, monkeypatch):
    m = _skript()
    monkeypatch.setattr(m, "_lauf", lambda k: "")
    assert m.main(["os_inventar_host.py", str(tmp_path)]) == 1
    assert not (tmp_path / ".os-inventar.json").exists()


def test_skript_nimmt_keine_befehle_von_aussen():
    m = _skript()
    assert all(isinstance(b, list) and b[0] in ("dpkg-query", "uname", "dpkg", "docker") for b in m.BEFEHLE.values())


def test_dienst_ruft_inventar_und_setzt_stufe():
    w = (WURZEL / "linux" / "docker-update" / "exo-smtp-relay-docker-update.sh").read_text(encoding="utf-8")
    assert "app/os_inventar_host.py" in w and "HELFER_STUFE=3" in w and "INVENTAR_TAKT_S" in w
    # Die Stufe, die diese Fassung vom Dienst verlangt, bleibt 2: ein Dienst der Stufe 2 aktualisiert weiterhin
    # richtig, ihm fehlt nur das Inventar (die Karte sagt das selbst).
    import update_auftrag
    assert update_auftrag.HELFER_STUFE_MIN == 2


def test_referenz_gegen_sich_selbst_ist_ok(tmp_path):
    """Jede ausgelieferte Referenz, als Inventar eines Hosts, entspricht sich selbst — Anzeige „ok“, nichts abweichend."""
    namen = sorted(f.stem for f in oi.REFERENZ_ORDNER.glob("*.json"))
    assert {"debian12-arm64", "debian13-amd64", "debian13-arm64"} <= set(namen)
    for n in namen:
        ref = oi.referenz_laden(n)
        (tmp_path / oi.INVENTAR_DATEI).write_text(json.dumps(ref))
        a = oi.anzeige(tmp_path, helfer_lebt=True)
        assert a["zustand"] == "ok", (n, a["text"])
        assert a["vergleich"]["aelter"] == [] and a["vergleich"]["verglichen"] > 100


def test_seite_zeigt_die_karte_betriebssystem(client, docker_anlage):  # noqa: F811
    from test_docker_update import _herzschlag
    from test_oberflaeche import _anmelden
    _anmelden(client)
    _herzschlag(docker_anlage)
    html = client.get("/aktualisierung").text
    assert 'id="os-anzeige"' in html and "noch kein Inventar" in html      # Dienst lebt, liefert aber nichts
    ref = oi.referenz_laden("debian12-arm64")
    ref["pakete"]["bash"] = "0.1-1"                                         # ein Paket älter als der erprobte Stand
    (docker_anlage / oi.INVENTAR_DATEI).write_text(json.dumps(ref))
    html = client.get("/aktualisierung").text
    assert "1 Pakete älter als der erprobte Stand" in html
