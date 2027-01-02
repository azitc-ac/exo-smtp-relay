"""Betriebssystem-Anzeige: Versionsvergleich nach dpkg-Regeln, Inventar gegen Referenz, Zustände der Karte."""
import importlib.util
import json
import os
import sys
import time
from datetime import date, timedelta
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


@pytest.mark.skipif(sys.platform == "win32", reason="Das Host-Skript läuft nur unter Linux (os.chown)")
def test_skript_schreibt_lesbare_datei(tmp_path, monkeypatch):
    m = _skript()
    ausgaben = {"pakete": "ii \tbash\t5.2-1\nrc \talt\t1\n", "kernel": "6.1.0-54", "arch": "arm64", "docker": "20.10.24"}
    monkeypatch.setattr(m, "_lauf", lambda k: ausgaben.get(k, ""))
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
    assert all(isinstance(b, list) and b[0] in ("dpkg-query", "uname", "dpkg", "docker", "systemctl", "apt-config", "apt-cache", "apt-get") for b in m.BEFEHLE.values())
    # apt-get nur als Simulation: -s steht im Befehl, kein Schreiben der Paketlisten oder Pakete.
    apt = [b for b in m.BEFEHLE.values() if b[0] == "apt-get"]
    assert apt and all(b[1] == "-s" for b in apt), apt


def test_dienst_ruft_inventar_und_setzt_stufe():
    w = (WURZEL / "linux" / "docker-update" / "exo-smtp-relay-docker-update.sh").read_text(encoding="utf-8")
    assert "app/os_inventar_host.py" in w and "HELFER_STUFE=4" in w and "INVENTAR_TAKT_S" in w
    # Verlangt wird Stufe 4: Ältere Dienste folgen in data/ Verweisen, die der Container setzen kann.
    import update_auftrag
    assert update_auftrag.HELFER_STUFE_MIN == 4


def test_referenz_gegen_sich_selbst_ist_ok(tmp_path):
    """Jede ausgelieferte Referenz, als Inventar eines Hosts, entspricht sich selbst — Anzeige „ok“, nichts abweichend."""
    namen = sorted(f.stem for f in oi.REFERENZ_ORDNER.glob("*.json"))
    assert {"debian12-amd64", "debian12-arm64", "debian13-amd64", "debian13-arm64"} <= set(namen)
    for n in namen:
        ref = oi.referenz_laden(n)
        (tmp_path / oi.INVENTAR_DATEI).write_text(json.dumps(ref))
        a = oi.anzeige(tmp_path, helfer_lebt=True)
        assert a["zustand"] == "ok", (n, a["text"])
        assert a["vergleich"]["aelter"] == [] and a["vergleich"]["verglichen"] > 100


# ── Zusatzzeilen: Neustart, Sicherheitsupdates, Debian-Fassung, Platte ────────────────────────────────
R12, L12 = oi.DEBIAN["12"]["regulaer"], oi.DEBIAN["12"]["lts"]
R13, L13 = oi.DEBIAN["13"]["regulaer"], oi.DEBIAN["13"]["lts"]
HEUTE = R12 + timedelta(days=30)          # Debian 12 in Langzeitunterstützung, Debian 13 weit vor dem Ende
T = timedelta


def _mit_zusatz(**z):
    inv = _inv({"a": "1"})
    inv["zusatz"] = z
    return inv


def _ebenen(zeilen):
    return {z["text"].split(":")[0].split(" (")[0]: z["ebene"] for z in zeilen}


def test_neustart_nur_wenn_noetig_mit_paketen():
    z = oi.zusatz_hinweise(_mit_zusatz(neustart={"noetig": True, "pakete": ["linux-image-6.1.0-54"]}), HEUTE)
    t = [x for x in z if x["text"].startswith("Neustart")]
    assert t and t[0]["ebene"] == "warn" and "linux-image-6.1.0-54" in t[0]["text"]
    assert "bereits installiert" in t[0]["text"] and "seit" not in t[0]["text"], "älterer Dienst: kein Datum erfinden"
    mit = oi.zusatz_hinweise(_mit_zusatz(neustart={"noetig": True, "pakete": [], "seit": "2026-12-24"}), HEUTE)
    assert any("seit 24.12.2026" in x["text"] for x in mit)
    assert not [x for x in oi.zusatz_hinweise(_mit_zusatz(neustart={"noetig": False, "pakete": []}), HEUTE)
                if x["text"].startswith("Neustart")]


@pytest.mark.parametrize("a,erwartet", [
    ({"installiert": True, "timer": True, "periodic": True}, ("info", "an")),
    ({"installiert": False, "timer": True, "periodic": True}, ("warn", "nicht installiert")),
    ({"installiert": True, "timer": False, "periodic": True}, ("warn", "nicht aktiv")),
    ({"installiert": True, "timer": True, "periodic": False}, ("warn", "nicht aktiv")),
])
def test_automatische_sicherheitsupdates(a, erwartet):
    z = [x for x in oi.zusatz_hinweise(_mit_zusatz(auto_updates=a), HEUTE) if x["text"].startswith("Automatische")][0]
    assert z["ebene"] == erwartet[0] and erwartet[1] in z["text"]
    # Je fehlendem Teil genau sein Befehl, sonst keiner.
    for fehlt, befehl in ((not a["installiert"], "apt install unattended-upgrades"), (not a["periodic"], "dpkg-reconfigure"),
                          (not a["timer"], "systemctl enable --now")):
        assert (befehl in z["text"]) is fehlt, z["text"]


@pytest.mark.parametrize("vid,arch,heute,ebene,teil", [
    ("12", "arm64", HEUTE, "warn", "Umstieg auf Debian 13 empfohlen"),
    ("12", "amd64", R12 + T(days=400), "warn", "30.06.2028"),
    ("12", "arm64", L12, "warn", "Umstieg auf Debian 13 empfohlen"),                 # letzter LTS-Tag
    ("12", "arm64", L12 + T(days=1), "error", "keine Sicherheitsupdates"),
    ("12", "riscv64", HEUTE, "error", "nicht vorgesehen"),                           # LTS nur für die genannten Architekturen
    ("12", "arm64", R12, "warn", "bis 11.07.2026"),                                  # letzter Tag der regulären Unterstützung
    ("13", "amd64", HEUTE, "info", "09.08.2028"),
    ("13", "amd64", R13 - T(days=181), "info", "09.08.2028"),
    ("13", "amd64", R13 - T(days=180), "warn", "09.08.2028"),                        # Warnfrist beginnt
    ("13", "arm64", R13 + T(days=1), "warn", "30.06.2030"),
    ("13", "arm64", L13 + T(days=1), "error", "keine Sicherheitsupdates"),
])
def test_debian_unterstuetzung(vid, arch, heute, ebene, teil):
    u = oi.unterstuetzung({"id": "debian", "version_id": vid}, arch, heute)
    assert u["ebene"] == ebene and teil in u["text"], u


def test_unbekannte_fassung_ergibt_keine_zeile():
    assert oi.unterstuetzung({"id": "debian", "version_id": "14"}, "amd64", HEUTE) is None
    assert oi.unterstuetzung({"id": "ubuntu", "version_id": "12"}, "amd64", HEUTE) is None


@pytest.mark.parametrize("pct,ebene", [(10, "info"), (84.9, "info"), (85, "warn"), (94.9, "warn"), (95, "error"), (100, "error")])
def test_platte_schwellen(pct, ebene):
    z = oi.zusatz_hinweise(_mit_zusatz(platte=[{"name": "data", "prozent": pct}]), HEUTE)
    zeile = [x for x in z if x["text"].startswith("Platte")][0]
    assert zeile["ebene"] == ebene and ("vergrößere" in zeile["text"]) is (ebene != "info"), "ab der Warnung steht da, was zu tun ist"


def test_alter_dienst_ohne_zusatz_ergibt_keine_erfundenen_zeilen():
    inv = _inv({"a": "1"})                     # kein Schlüssel „zusatz“
    z = oi.zusatz_hinweise(inv, HEUTE)
    assert all(not x["text"].startswith(("Neustart", "Automatische", "Platte")) for x in z)


def test_kaputte_zusatzangaben_stoeren_nicht():
    inv = _inv({"a": "1"})
    inv["zusatz"] = {"neustart": "ja", "auto_updates": 3, "platte": [{"name": "data", "prozent": "viel"}, "x"]}
    assert all(not x["text"].startswith(("Neustart", "Automatische", "Platte")) for x in oi.zusatz_hinweise(inv, HEUTE))


def test_anzeige_liefert_hinweise_auch_ohne_referenz(tmp_path):
    inv = _mit_zusatz(platte=[{"name": "docker", "prozent": 97}])
    inv.update(arch="riscv64", os={"id": "debian", "version_id": "13"})
    (tmp_path / oi.INVENTAR_DATEI).write_text(json.dumps(inv))
    a = oi.anzeige(tmp_path, helfer_lebt=True, heute=HEUTE)
    assert a["zustand"] == "ohne_referenz"
    assert any(h["ebene"] == "error" and "Docker-Ordner" in h["text"] for h in a["hinweise"])


def test_veraltetes_inventar_zeigt_keine_hinweise(tmp_path):
    (tmp_path / oi.INVENTAR_DATEI).write_text(json.dumps(_mit_zusatz(platte=[{"name": "data", "prozent": 99}])))
    alt = time.time() - oi.ALTER_MAX_S - 60
    os.utime(tmp_path / oi.INVENTAR_DATEI, (alt, alt))
    assert oi.anzeige(tmp_path, helfer_lebt=True, heute=HEUTE)["hinweise"] == []


@pytest.mark.skipif(sys.platform == "win32", reason="Das Host-Skript läuft nur unter Linux (os.chown)")
def test_skript_liefert_zusatz(tmp_path, monkeypatch):
    m = _skript()
    ausgaben = {"pakete": "ii \tbash\t5\nii \tunattended-upgrades\t2\n", "kernel": "6.1", "arch": "arm64", "docker": "20",
                "docker_ordner": str(tmp_path), "update_timer": "enabled",
                "update_periodic": 'APT::Periodic::Unattended-Upgrade "1";'}
    monkeypatch.setattr(m, "_lauf", lambda k: ausgaben.get(k, ""))      # apt-Angaben: im Gateway getestet
    monkeypatch.setattr(m, "NEUSTART_DATEI", str(tmp_path / "rb"))
    monkeypatch.setattr(m, "NEUSTART_PAKETE", str(tmp_path / "rb.pkgs"))
    (tmp_path / "rb").write_text("")
    (tmp_path / "rb.pkgs").write_text("linux-image-6.1\nlibc6\nlinux-image-6.1\n")
    assert m.main(["x", str(tmp_path)]) == 0
    z = oi.inventar_lesen(tmp_path)["zusatz"]
    assert z["neustart"] == {"noetig": True, "pakete": ["libc6", "linux-image-6.1"], "seit": time.strftime("%Y-%m-%d")}
    assert z["auto_updates"] == {"installiert": True, "timer": True, "periodic": True}
    assert {p["name"] for p in z["platte"]} == {"data", "docker"} and all(0 <= p["prozent"] <= 100 for p in z["platte"])


@pytest.mark.skipif(sys.platform == "win32", reason="Das Host-Skript läuft nur unter Linux (os.chown)")
def test_skript_periodic_aus(tmp_path, monkeypatch):
    m = _skript()
    ausgaben = {"pakete": "ii \tbash\t5\n", "kernel": "6.1", "arch": "arm64", "docker": "20", "docker_ordner": "",
                "update_timer": "disabled", "update_periodic": 'APT::Periodic::Unattended-Upgrade "0";'}
    monkeypatch.setattr(m, "_lauf", lambda k: ausgaben.get(k, ""))      # apt-Angaben: im Gateway getestet
    monkeypatch.setattr(m, "NEUSTART_DATEI", str(tmp_path / "nichts"))
    z = m.zusatz({"bash": "5"}, str(tmp_path))
    assert z["neustart"]["noetig"] is False
    assert z["auto_updates"] == {"installiert": False, "timer": False, "periodic": False}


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


def test_seite_zeigt_warnungen_als_eigene_zeile(client, docker_anlage):  # noqa: F811
    from test_docker_update import _herzschlag
    from test_oberflaeche import _anmelden
    _anmelden(client)
    _herzschlag(docker_anlage)
    inv = oi.referenz_laden("debian12-arm64")
    inv["zusatz"] = {"neustart": {"noetig": True, "pakete": ["linux-image-6.1"]},
                     "auto_updates": {"installiert": True, "timer": True, "periodic": True},
                     "platte": [{"name": "data", "prozent": 97}]}
    (docker_anlage / oi.INVENTAR_DATEI).write_text(json.dumps(inv))
    html = client.get("/aktualisierung").text
    assert 'class="alert error"' in html and "Platte (Datenordner): 97 % voll." in html
    assert 'class="alert warn"' in html and "Neustart des Hosts nötig. Updates" in html and "bereits installiert" in html
    assert "Betroffen: linux-image-6.1." in html
    assert "Automatische Updates des Betriebssystems: an, nach den Regeln von unattended-upgrades" in html           # Hinweis ohne Handlungsbedarf bei den Einzelheiten
