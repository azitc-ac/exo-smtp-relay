"""Docker gegen Windows: Was in der Docker-Fassung dazukommt, braucht eine Antwort für Windows.

Gelesen wird tools/windows_register.py (reine Daten). Der Test ist rot, wenn
  - ein Port in docker-compose.yml weder eine Firewall-Regel in windows\\install.ps1 noch einen Vermerk hat,
  - ein Ordner aus docker-compose.yml (Host-Seite) weder gehärtet noch als „bewusst nur Docker“ begründet ist,
  - eine neue Einstellung weder im Bestand noch mit Windows-Eintrag steht,
  - ein Register-Eintrag „portiert“ ohne vorhandenen Beleg ist, oder „bewusst_nicht/offen“ ohne Grund.
Gegenproben: Firewall-Regel 587 entfernen → rot; Härtung für schluessel\\ entfernen → rot (siehe die Tests unten).
"""
import ast
import re
import sys
from pathlib import Path

import pytest

from conftest import WURZEL

sys.path.insert(0, str(WURZEL / "app"))

INSTALL = WURZEL / "windows" / "install.ps1"
STATI = {"portiert", "bewusst_nicht", "bewusst_nur_docker", "offen", "kein_bezug"}


def _register() -> dict:
    baum = ast.parse((WURZEL / "tools" / "windows_register.py").read_text(encoding="utf-8"))
    return {t.id: ast.literal_eval(n.value) for n in baum.body if isinstance(n, ast.Assign)
            for t in n.targets if isinstance(t, ast.Name)}


def _compose_relay() -> dict:
    """Ports (Container-Seite) und Host-Ordner des Dienstes exo-smtp-relay aus docker-compose.yml — ohne YAML-Bibliothek."""
    zeilen = (WURZEL / "docker-compose.yml").read_text(encoding="utf-8").splitlines()
    ports, ordner, abschnitt, dienst = [], [], None, None
    for z in zeilen:
        if re.match(r"^  [A-Za-z0-9_-]+:\s*$", z):
            dienst = z.strip().rstrip(":")
        m = re.match(r"^    (\w+):\s*$", z)
        if m:
            abschnitt = m.group(1)
        if dienst != "exo-smtp-relay":
            continue
        e = re.match(r'^      - "?([^"#\s]+)"?', z)
        if e and abschnitt == "ports":
            ports.append(int(e.group(1).split(":")[-1]))
        if e and abschnitt == "volumes" and e.group(1).startswith("./"):
            ordner.append(e.group(1).split(":")[0])
    return {"ports": ports, "ordner": ordner}


def _installer() -> str:
    return INSTALL.read_text(encoding="utf-8-sig")


def _grund_oder_beleg(name: str, e: dict) -> None:
    assert e.get("windows") in STATI, f"{name}: windows muss eines von {sorted(STATI)} sein"
    if e["windows"] == "portiert":
        assert e.get("beleg") or e.get("regel") or e.get("aufruf") or e.get("grund"), f"{name}: portiert ohne Beleg"
        for pfad in e.get("beleg", []):
            assert (WURZEL / pfad).exists(), f"{name}: Beleg {pfad} fehlt"
    elif e["windows"] in ("bewusst_nicht", "bewusst_nur_docker", "offen"):
        assert (e.get("grund") or "").strip(), f"{name}: {e['windows']} braucht einen Grund"


def test_funktionen_sind_eingeordnet_und_belegt():
    r = _register()["FUNKTIONEN"]
    assert r, "keine Funktionen eingetragen"
    for name, e in r.items():
        _grund_oder_beleg(name, e)


def test_jeder_port_der_compose_datei_hat_eine_windows_antwort():
    soll, ports = _register()["PORTS"], _compose_relay()["ports"]
    assert ports, "keine Ports aus docker-compose.yml gelesen"
    fehlt = [p for p in ports if p not in soll]
    assert not fehlt, (f"Port {fehlt} steht in docker-compose.yml, aber nicht in tools/windows_register.py PORTS. "
                       "Eine Firewall-Regel in windows\\install.ps1 anlegen (und eintragen) oder begründen.")
    for p in ports:
        e = soll[p]
        _grund_oder_beleg(f"Port {p}", {**e, "beleg": e.get("beleg", [])})
        if e["windows"] == "portiert":
            assert f'"{e["regel"]}' in _installer() or e["regel"] in _installer(), \
                f"Port {p}: die Regel {e['regel']!r} kommt in windows\\install.ps1 nicht vor"
    assert not [p for p in soll if p not in ports], "Register-Eintrag für einen Port, den die Compose-Datei nicht mehr hat"


def test_jeder_ordner_der_compose_datei_ist_gehaertet_oder_begruendet():
    soll, ordner = _register()["ORDNER"], _compose_relay()["ordner"]
    assert "./data" in ordner and "./schluessel" in ordner, ordner
    fehlt = [o for o in ordner if o not in soll]
    assert not fehlt, (f"Ordner {fehlt} steht in docker-compose.yml, aber nicht in tools/windows_register.py ORDNER. "
                       "Härtung (icacls) in windows\\install.ps1 oder Begründung eintragen.")
    code = _installer()
    for o in ordner:
        e = soll[o]
        _grund_oder_beleg(f"Ordner {o}", {**e, "beleg": []})
        if e["windows"] == "portiert":
            assert e["aufruf"] in code, f"Ordner {o}: {e['aufruf']!r} kommt in windows\\install.ps1 nicht vor"


def test_neue_einstellungen_brauchen_eine_windows_antwort():
    import settings_store
    reg = _register()
    bekannt = set(reg["EINSTELLUNGEN_BESTAND"]) | set(reg["EINSTELLUNGEN"])
    neu = sorted(set(settings_store.DEFAULTS) - bekannt)
    assert not neu, (f"Neue Einstellung(en) {neu}: Wirkt sie auf einen Dienst, Port oder Ordner? In "
                     "tools/windows_register.py EINSTELLUNGEN eintragen (windows = portiert | bewusst_nur_docker mit Grund "
                     "| kein_bezug mit Grund) und, falls nötig, windows\\install.ps1 anpassen.")
    for k, e in reg["EINSTELLUNGEN"].items():
        assert k in settings_store.DEFAULTS, f"{k}: Einstellung gibt es nicht mehr"
        assert e.get("windows") in STATI and (e.get("grund") or "").strip(), k


# ── Gegenproben: die Prüfung muss bei der Lücke rot werden ───────────────────

def test_gegenprobe_regel_587_fehlt_im_installer(monkeypatch):
    original = _installer()
    monkeypatch.setattr(sys.modules[__name__], "_installer", lambda: original.replace("EXO SMTP Relay - SMTP 587", "weg"))
    with pytest.raises(AssertionError, match="587"):
        test_jeder_port_der_compose_datei_hat_eine_windows_antwort()


def test_gegenprobe_schluessel_haertung_fehlt_im_installer(monkeypatch):
    original = _installer()
    monkeypatch.setattr(sys.modules[__name__], "_installer", lambda: original.replace("Set-RelaySchluesselAcl -InstallDir $InstallDir", "weg"))
    with pytest.raises(AssertionError, match="schluessel"):
        test_jeder_ordner_der_compose_datei_ist_gehaertet_oder_begruendet()


def test_gegenprobe_neuer_port_ohne_eintrag(monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "_compose_relay", lambda: {"ports": [25, 587, 8080, 80, 2525], "ordner": ["./data", "./schluessel"]})
    with pytest.raises(AssertionError, match="2525"):
        test_jeder_port_der_compose_datei_hat_eine_windows_antwort()


def test_gegenprobe_neue_einstellung_ohne_eintrag(monkeypatch):
    import settings_store
    monkeypatch.setitem(settings_store.DEFAULTS, "NEUE_DIENST_EINSTELLUNG", "")
    with pytest.raises(AssertionError, match="NEUE_DIENST_EINSTELLUNG"):
        test_neue_einstellungen_brauchen_eine_windows_antwort()
