"""Die Tests laufen gegen genau die Paketfassungen, die ausgeliefert werden (app/requirements.lock).

Sonst prüft ein lokaler Lauf eine andere Bibliothek als die, die beim Betreiber läuft — etwa ein
anderes Verhalten von starlette bei abgebrochenen Anfragen. Ein fehlendes Paket zählt als
Abweichung, außer seine Plattformmarke greift hier nicht (z. B. sys_platform == "win32" unter
Linux). Abgleichen:
    .venv/bin/pip install --require-hashes --only-binary :all: -r app/requirements.lock
"""
from __future__ import annotations

import os
import re
import sys
from importlib import metadata
from pathlib import Path

import pytest

LOCK = Path(__file__).resolve().parent.parent / "app" / "requirements.lock"

# Name, optionale Extras ([crypto]), Fassung, optionale Plattformmarke.
_ZEILE = re.compile(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;\\]+)[ \t]*(?:;([^\n\\]*))?", re.M)
# Unterstützte Marken: genau ein Vergleich `name ==|!= "wert"`. Alles andere ist unbekannt und
# lässt den Test rot werden, statt still zu raten.
_MARKE = re.compile(r'^\s*(sys_platform|os_name|platform_system)\s*(==|!=)\s*"([^"]*)"\s*$')


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _umgebung() -> dict[str, str]:
    import platform
    return {"sys_platform": sys.platform, "os_name": os.name, "platform_system": platform.system()}


def marke_greift(marke: str, umgebung: dict[str, str]) -> bool:
    if not marke.strip():
        return True
    m = _MARKE.match(marke)
    if not m:
        raise ValueError(f"Plattformmarke nicht unterstützt: {marke.strip()!r}")
    name, op, wert = m.groups()
    return (umgebung[name] == wert) == (op == "==")


def gefordert(text: str) -> dict[str, tuple[str, str]]:
    """Name → (Fassung, Plattformmarke oder "")."""
    return {_norm(n): (v, (marke or "").strip()) for n, v, marke in _ZEILE.findall(text)}


def abweichungen(soll: dict[str, tuple[str, str]], umgebung: dict[str, str],
                 version=metadata.version) -> dict[str, str]:
    aus = {}
    for name, (fassung, marke) in soll.items():
        if not marke_greift(marke, umgebung):
            continue                       # hier nicht gebraucht
        try:
            ist = version(name)
        except metadata.PackageNotFoundError:
            aus[name] = f"fehlt (Lock {fassung})"
            continue
        if ist != fassung:
            aus[name] = f"{ist} statt {fassung}"
    return aus


def test_installierte_fassungen_wie_lock():
    text = LOCK.read_text(encoding="utf-8")
    soll = gefordert(text)
    zeilen = re.findall(r"^[A-Za-z0-9_.-]+(?:\[[^\]]*\])?==", text, flags=re.M)
    assert soll and len(soll) == len(zeilen), "nicht jede gepinnte Zeile gelesen — Muster prüfen"
    assert all(re.fullmatch(r"[0-9][0-9A-Za-z.+!-]*", v) for v, _ in soll.values()), \
        "Fassung mit Resten der Plattformmarke gelesen (z. B. „0.4.6;“) — Muster prüfen"
    aus = abweichungen(soll, _umgebung())
    assert not aus, f"Umgebung weicht von der Lock-Datei ab: {aus}"


def test_gegenprobe_fehlen_extras_und_marken():
    soll = gefordert('starlette==1.4.0 \\\n    --hash=sha256:ab\n'
                     'PyJWT[crypto]==2.15.0 \\\n'
                     'colorama==0.4.6; sys_platform == "win32" \\\n')
    assert soll == {"starlette": ("1.4.0", ""), "pyjwt": ("2.15.0", ""),
                    "colorama": ("0.4.6", 'sys_platform == "win32"')}
    da = {"starlette": "1.4.0", "pyjwt": "2.15.0", "colorama": "0.4.6"}

    def version(name):
        if name not in da:
            raise metadata.PackageNotFoundError(name)
        return da[name]
    linux, windows = {"sys_platform": "linux"}, {"sys_platform": "win32"}
    assert abweichungen(soll, linux, version) == {}
    del da["starlette"]
    assert abweichungen(soll, linux, version) == {"starlette": "fehlt (Lock 1.4.0)"}, "Fehlen ist eine Abweichung"
    da["starlette"] = "1.4.0"
    del da["colorama"]
    assert abweichungen(soll, linux, version) == {}, "Marke greift unter Linux nicht"
    assert abweichungen(soll, windows, version) == {"colorama": "fehlt (Lock 0.4.6)"}
    with pytest.raises(ValueError):
        marke_greift('python_version < "3.12"', linux)
