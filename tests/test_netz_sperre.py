"""Die Netz-Sperre der Testsuite (netz_sperre.py) hält auch, wenn der Code unter Test den Fehler abfängt."""
import asyncio
import os
import re
import shutil
import smtplib
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

import netz_sperre

FREMD = "192.0.2.1"           # Dokumentationsadresse: selbst ohne Sperre antwortet dort niemand


def _versuche() -> list[str]:
    """Abholen und leeren, sonst macht conftest diesen Test rot. Genau das ist die Wirkung."""
    v = list(netz_sperre.versuche)
    netz_sperre.versuche.clear()
    return v


async def _httpx_async():
    async with httpx.AsyncClient(timeout=2) as c:
        await c.get(f"http://{FREMD}/")


@pytest.mark.parametrize("weg", [
    lambda: socket.create_connection((FREMD, 25), timeout=1),
    lambda: socket.socket().connect_ex((FREMD, 443)),
    lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", (FREMD, 53)),
    lambda: socket.getaddrinfo("fremd.example", 443),
    lambda: httpx.get(f"http://{FREMD}/", timeout=2),
    lambda: httpx.get("https://fremd.example/", timeout=2),
    lambda: asyncio.run(_httpx_async()),
    lambda: asyncio.run(asyncio.open_connection(FREMD, 25)),
    lambda: smtplib.SMTP(FREMD, 25, local_hostname="netz-sperre.example", timeout=1)],
    ids=["tcp", "connect_ex", "udp", "dns", "httpx-ip", "httpx-name", "httpx-async", "asyncio", "smtplib"])
def test_jeder_weg_nach_aussen_scheitert_und_wird_vermerkt(weg):
    with pytest.raises(Exception):
        weg()
    assert _versuche()


def test_eigene_adresse_erfragen_ist_kein_verkehr():
    """Nur UDP-connect und nur zu Dokumentationsadressen; Senden bleibt gesperrt."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((FREMD, 9))
        except OSError:
            pass                                          # Rechner ganz ohne Netzweg
        assert not _versuche()
        with pytest.raises(OSError):
            s.connect(("198.18.0.1", 9))
    assert _versuche()


def test_eigener_rechner_bleibt_erreichbar():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        socket.create_connection(s.getsockname(), timeout=2).close()
        socket.create_connection(("localhost", s.getsockname()[1]), timeout=2).close()
    assert not _versuche()


@pytest.mark.parametrize("aufruf, ziel", [("import socket; socket.create_connection(('192.0.2.1', 25), 1)", "192.0.2.1:25"),
                                          ("import httpx; httpx.get('https://fremd.example/', timeout=2)", "fremd.example")])
def test_abgefangener_versuch_macht_den_test_rot(tmp_path, aufruf, ziel):
    """Mit der echten conftest als Plugin, die Probe liegt außerhalb von tests/. Sie ist ein Kindprozess wie die Arbeiter von
    xdist: Bliebe der geerbte Proxy stehen, fehlte bei HTTP das Ziel."""
    (tmp_path / "test_probe.py").write_text(
        f"def test_x():\n    try:\n        {aufruf}\n    except Exception:\n        pass\n")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "conftest", "-p", "no:cacheprovider", "-c", os.devnull, "--rootdir", str(tmp_path),
                        str(tmp_path)], capture_output=True, text=True, timeout=60, cwd=tmp_path,
                       env={**os.environ, "PYTHONPATH": str(Path(__file__).parent)})
    assert r.returncode == 1 and re.search(r"^E .*gehört ersetzt: .*" + re.escape(ziel), r.stdout, re.M), r.stdout + r.stderr


@pytest.mark.netz_lesend("erlaubt.example")
def test_ausnahme_gilt_nur_fuer_den_genannten_rechner(monkeypatch):
    monkeypatch.setattr(netz_sperre, "_getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.0.2.7", 443))])
    assert socket.getaddrinfo("erlaubt.example", 443) and netz_sperre.lokal("192.0.2.7") and not _versuche()
    with pytest.raises(OSError):
        socket.getaddrinfo("fremd.example", 443)
    assert _versuche()


def test_kein_geerbter_proxy_verdeckt_das_ziel():
    """Auch im xdist-Arbeiter, der selbst ein Kindprozess ist: Vermerkt wird das Ziel, nicht der Proxy."""
    with pytest.raises(httpx.HTTPError):
        httpx.get("https://fremd.example/", timeout=2)
    assert "fremd.example" in " ".join(_versuche())


def test_kindprozesse_kommen_nicht_hinaus():
    r = subprocess.run([sys.executable, "-c", "import urllib.request as u; u.urlopen('http://192.0.2.1/', timeout=3)"], capture_output=True, text=True)
    assert r.returncode and "refused" in r.stderr.lower(), "Python geht über den Proxy ins Leere"
    if node := shutil.which("node"):
        r = subprocess.run([node, "-e", "fetch('http://192.0.2.1/').catch(e => console.log(String(e.cause || e)))"], capture_output=True, text=True, timeout=20)
        assert "Netz-Sperre der Tests" in r.stdout + r.stderr
