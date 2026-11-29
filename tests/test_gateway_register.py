"""Register Gateway → Relay (tools/gateway_register.py): Form und Ziele, auch ohne Gateway-Baum.

Die volle Prüfung (jede Gateway-Datei mit Zustellbezug eingeordnet) macht das Gateway
(tools/relay_register.py, in seiner CI und hier in test_register_gegen_gateway, wenn der
Gateway-Baum daneben liegt). Dieser Test fängt die Fehler, die nur das Relay sieht, schon in
der Relay-CI ab: Datei nicht als reine Daten lesbar, unbekannter Status, fehlende Pflichtfelder,
`ziel` nicht vorhanden, Pfad zugleich in MIRRORED. Regeln wie im Format
(claude-memory exo-smtp-relay/register-gateway-format.md).
"""
import ast
import datetime as dt
import subprocess
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
REGISTER_DATEI = WURZEL / "tools" / "gateway_register.py"
sys.path.insert(0, str(WURZEL / "tools"))

import driftcheck  # noqa: E402

STATUS = {"portiert", "bewusst_nicht", "offen"}
GRUND_MIN = 10


def register_lesen(text: str) -> dict:
    """Genau eine Zuweisung REGISTER = <Literal>; alles andere ist ein Fehler (nie ausführen)."""
    baum = ast.parse(text)
    zuweisungen = [k for k in baum.body if not isinstance(k, ast.Expr)]
    assert len(zuweisungen) == 1, "nur die Zuweisung REGISTER = {...} erlaubt"
    z = zuweisungen[0]
    assert isinstance(z, ast.Assign) and [getattr(t, "id", None) for t in z.targets] == ["REGISTER"]
    return ast.literal_eval(z.value)   # wirft bei Funktionsaufruf, Name, Comprehension …


def fehler(reg: dict, wurzel: Path = WURZEL) -> list[str]:
    out = []
    gespiegelt = {rel for rel, _ in driftcheck.MIRRORED}
    for pfad, e in reg.items():
        st = e.get("status")
        if st not in STATUS:
            out.append(f"{pfad}: status {st!r} unbekannt")
            continue
        if len(str(e.get("grund", "")).strip()) < GRUND_MIN:
            out.append(f"{pfad}: grund fehlt oder kürzer als {GRUND_MIN} Zeichen")
        if pfad in gespiegelt:
            out.append(f"{pfad}: steht zugleich in MIRRORED")
        if st == "portiert" and not (e.get("ziel") and (wurzel / e["ziel"]).is_file()):
            out.append(f"{pfad}: ziel {e.get('ziel')!r} fehlt im Relay")
        if st == "offen":
            try:
                dt.date.fromisoformat(str(e.get("bis", "")))
            except ValueError:
                out.append(f"{pfad}: bis {e.get('bis')!r} ist kein Datum JJJJ-MM-TT")
            if not str(e.get("wer", "")).strip():
                out.append(f"{pfad}: wer fehlt")
    return out


def test_register_ist_reine_daten_und_gueltig():
    reg = register_lesen(REGISTER_DATEI.read_text(encoding="utf-8"))
    assert reg, "Register leer"
    assert fehler(reg) == []


def test_offen_nicht_ueberfaellig():
    """Gleiche Regel wie im Gateway: nach `bis` rot — hier schon in der Relay-CI sichtbar."""
    reg = register_lesen(REGISTER_DATEI.read_text(encoding="utf-8"))
    heute = dt.date.today()
    ueber = [p for p, e in reg.items() if e["status"] == "offen" and dt.date.fromisoformat(e["bis"]) < heute]
    assert ueber == [], f"offen und überfällig: {ueber}"


# Gegenproben: jede Regel erkennt ihren Fehler (sonst prüft der Test nichts)
@pytest.mark.parametrize("eintrag, erwartet", [
    ({"status": "gespiegelt", "grund": "x" * 20}, "unbekannt"),
    ({"status": "bewusst_nicht", "grund": "kurz"}, "grund"),
    ({"status": "portiert", "ziel": "app/gibtsnicht.py", "grund": "x" * 20}, "ziel"),
    ({"status": "portiert", "grund": "x" * 20}, "ziel"),
    ({"status": "offen", "grund": "x" * 20, "bis": "31.12.2026", "wer": "Relay-Session"}, "bis"),
    ({"status": "offen", "grund": "x" * 20, "bis": "2026-12-31"}, "wer"),
])
def test_regel_erkennt_fehler(eintrag, erwartet):
    f = fehler({"app/probe.py": eintrag})
    assert f and erwartet in f[0], f


def test_regel_mirrored_doppelt():
    rel = driftcheck.MIRRORED[0][0]
    assert any("MIRRORED" in x for x in fehler({rel: {"status": "bewusst_nicht", "grund": "x" * 20}}))


@pytest.mark.parametrize("text", [
    "REGISTER = dict(a=1)\n",
    "REGISTER = {}\nimport os\n",
    "X = {}\n",
    "REGISTER = {k: 1 for k in 'ab'}\n",
])
def test_nicht_reine_daten_wird_abgewiesen(text):
    with pytest.raises((AssertionError, ValueError)):
        register_lesen(text)


def test_register_gegen_gateway():
    """Volle Prüfung des Gateways, wenn sein Baum daneben liegt. Erlaubt ist nur der Hinweis zur
    Scharfschaltung (PFLICHT = True im Gateway), solange die Gateway-Session ihn nicht gesetzt hat."""
    gw = driftcheck.gateway_finden(None)
    if gw is None or not (gw / "tools" / "relay_register.py").is_file():
        pytest.skip("kein Gateway-Baum mit relay_register.py daneben")
    sys.path.insert(0, str(gw / "tools"))
    try:
        import relay_register
    finally:
        sys.path.remove(str(gw / "tools"))
    bezug = relay_register.mit_bezug(gw)
    reg = register_lesen(REGISTER_DATEI.read_text(encoding="utf-8"))
    gespiegelt = {rel for rel, _ in driftcheck.MIRRORED}
    fehlt = sorted(p for p in bezug if p not in reg and p not in gespiegelt)
    assert fehlt == [], f"nicht eingeordnet: {fehlt}"
    veraltet = sorted(p for p in reg if not p.startswith("compose:") and not (gw / p).is_file())
    assert veraltet == [], f"veraltete Einträge (im Gateway nicht vorhanden): {veraltet}"
