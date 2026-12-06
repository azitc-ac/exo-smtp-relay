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

# Name, optionale Extras ([crypto]), `==` (auch mit Leerzeichen, nie `===`), Fassung, optionale
# Plattformmarke.
_ZEILE = re.compile(r"^([A-Za-z0-9_.-]+)[ \t]*(?:\[[^\]]*\])?[ \t]*==(?!=)[ \t]*([^\s;\\]+)[ \t]*(?:;([^\n\\]*))?",
                    re.M)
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


def anforderungszeilen(text: str) -> int:
    """Zählt Anforderungen UNABHÄNGIG vom Lesemuster: jede nicht eingerückte Zeile, die weder
    leer noch Kommentar noch Option (`--…`, `-r …`) ist."""
    return sum(1 for z in text.splitlines()
               if z.strip() and not z[0].isspace() and not z.startswith(("#", "-")))


def lock_lesen(text: str) -> dict[str, tuple[str, str]]:
    """Gepinnte Fassungen; ValueError, wenn nicht jede Anforderung sauber gelesen wurde."""
    soll = gefordert(text)
    if len(soll) != anforderungszeilen(text):
        raise ValueError(f"{anforderungszeilen(text)} Anforderungen, aber {len(soll)} gelesen — "
                         "Zeilenform nicht unterstützt (z. B. `===`) oder Paket doppelt")
    schief = {n: v for n, (v, _) in soll.items() if not re.fullmatch(r"[0-9][0-9A-Za-z.+!-]*", v)}
    if schief:
        raise ValueError(f"Fassung nicht sauber gelesen: {schief}")
    return soll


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
    soll = lock_lesen(LOCK.read_text(encoding="utf-8"))
    assert len(soll) >= 20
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


@pytest.mark.parametrize("zusatz, erwartet", [
    ("neu===2.0 \\\n    --hash=sha256:ab\n", None),               # `===` (beliebige Zeichenkette): rot
    ("neu == 2.0 \\\n    --hash=sha256:ab\n", ("2.0", "")),       # mit Leerzeichen: richtig gelesen
    ("neu[extra] == 2.0; os_name == \"nt\" \\\n", ("2.0", 'os_name == "nt"')),
    ("neu>=2.0 \\\n", None),                                     # nicht gepinnt: rot
    ("starlette==9.9.9 \\\n", None),                             # doppelt: rot
])
def test_gegenprobe_an_einer_kopie_der_lock_datei(tmp_path, zusatz, erwartet):
    kopie = tmp_path / "requirements.lock"
    kopie.write_text(LOCK.read_text(encoding="utf-8") + zusatz, encoding="utf-8")
    text = kopie.read_text(encoding="utf-8")
    if erwartet is None:
        with pytest.raises(ValueError):
            lock_lesen(text)
    else:
        assert lock_lesen(text)["neu"] == erwartet
