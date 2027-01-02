"""Offline-Probe: Die venv wird gegen requirements.lock geprüft, nicht gegen eine eingetragene Fassung.

`Lock-Abweichungen` liest die Fassungen aus der Lock-Datei des Pakets; damit folgt die Probe jedem Anheben des
Locks von selbst und prüft jedes Paket, nicht nur eines.
"""
import re
import shutil
from pathlib import Path

import pytest
from ps_lauf import ps_run

WURZEL = Path(__file__).resolve().parent.parent
PROBE = WURZEL / "tools" / "offline_probe.ps1"
LOCK = WURZEL / "app" / "requirements.lock"

pytestmark = pytest.mark.skipif(not shutil.which("pwsh"), reason="pwsh fehlt")


def _pins() -> dict[str, str]:
    pins = {}
    for z in LOCK.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)(\[[^\]]*\])?==([^\s;\\]+)", z)
        if m:
            pins[m[1]] = m[3]
    return pins


def _abweichungen(freeze: list[str], tmp_path) -> list[str]:
    text = PROBE.read_text(encoding="utf-8-sig")
    m = re.search(r"(?ms)^function Lock-Abweichungen\b.*?^\}", text)
    assert m, "Funktion Lock-Abweichungen fehlt in offline_probe.ps1"
    (tmp_path / "freeze.txt").write_text("\n".join(freeze), encoding="utf-8")
    skript = tmp_path / "lauf.ps1"
    skript.write_text(m.group(0) + f"""
$a = Lock-Abweichungen @(Get-Content '{LOCK}') @(Get-Content '{tmp_path / "freeze.txt"}')
"ANZAHL=$($a.Count)"
$a | ForEach-Object {{ "ABW=$_" }}
""", encoding="utf-8")
    aus = ps_run([shutil.which("pwsh"), "-NoProfile", "-NonInteractive", "-File", str(skript)], timeout=60)
    assert aus.returncode == 0, aus.stderr
    assert "ANZAHL=" in aus.stdout, aus.stdout
    return [z[4:] for z in aus.stdout.splitlines() if z.startswith("ABW=")]


def test_probe_traegt_keine_fassung_fest_ein():
    text = PROBE.read_text(encoding="utf-8-sig")
    assert not re.search(r"==\\?\d+\\?\.\d+", text), "Paketfassung in offline_probe.ps1 fest eingetragen"
    assert "app\\requirements.lock" in text


def test_venv_wie_lock_ergibt_keine_abweichung(tmp_path):
    # pip schreibt Namen wie im Paket; Groß-/Kleinschreibung und _ gegen - dürfen nicht zählen.
    freeze = [f"{n.replace('-', '_').upper()}=={v}" for n, v in _pins().items()] + ["pip==25.0"]
    assert _abweichungen(freeze, tmp_path) == []


def test_andere_fassung_und_fehlendes_paket_werden_rot(tmp_path):
    pins = _pins()
    assert "cryptography" in pins and "PyJWT" in pins
    freeze = [f"{n}=={v}" for n, v in pins.items() if n != "PyJWT"]
    freeze = [("cryptography==0.0.1" if z.startswith("cryptography==") else z) for z in freeze]
    abw = _abweichungen(freeze, tmp_path)
    assert any(a.startswith(f"cryptography {pins['cryptography']} (venv: 0.0.1)") for a in abw), abw
    assert any(a.startswith(f"pyjwt {pins['PyJWT']} (venv: )") for a in abw), abw
    assert len(abw) == 2, abw
