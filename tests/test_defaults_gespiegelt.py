"""Jede gespiegelte Datei findet im Relay die Einstellungen, die sie liest.

Die Module aus tools/driftcheck.py MIRRORED werden im Relay nicht angepasst. Liest eines
einen Schlüssel, der in den Relay-DEFAULTS fehlt, verwirft settings_store.update() ihn still über
nur_bekannte() — die Einstellung lässt sich nie setzen, und niemand merkt es. Ebenso bricht ein
Aufruf settings_store.<funktion>, die es im Relay nicht gibt, erst zur Laufzeit.

Geprüft per AST, ohne die Module zu importieren:
  * settings_store.get/get_bool/get_int("SCHLUESSEL") — auch get(KONSTANTE), wenn KONSTANTE im
    Modul als String festgelegt ist (smtp_proxy liest so SMTP_PROXY_QUELLEN; ein Abgleich nur
    über String-Literale fände das nicht).
  * jedes Attribut settings_store.<name> existiert im Relay-settings_store.
"""
import ast
import importlib.util
import pathlib

import pytest

WURZEL = pathlib.Path(__file__).resolve().parents[1]
_LESER = {"get", "get_bool", "get_int"}


def _mirrored() -> list[str]:
    spec = importlib.util.spec_from_file_location("driftcheck", WURZEL / "tools" / "driftcheck.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return [rel for rel, _ in mod.MIRRORED if rel.endswith(".py") and rel.startswith("app/")]


def zugriffe(quelltext: str) -> tuple[set[str], set[str], list[str]]:
    """(Schlüssel, Attribute von settings_store, unauflösbare get-Aufrufe)."""
    baum = ast.parse(quelltext)
    konst = {}
    for n in baum.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) \
                and isinstance(n.value.value, str):
            for z in n.targets:
                if isinstance(z, ast.Name):
                    konst[z.id] = n.value.value
    schluessel, attribute, offen = set(), set(), []
    for n in ast.walk(baum):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) \
                and n.value.id == "settings_store":
            attribute.add(n.attr)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "settings_store" \
                and n.func.attr in _LESER and n.args:
            a = n.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                schluessel.add(a.value)
            elif isinstance(a, ast.Name) and a.id in konst:
                schluessel.add(konst[a.id])
            else:
                offen.append(f"Zeile {n.lineno}: {ast.unparse(n)}")
    return schluessel, attribute, offen


def _relay_store():
    import settings_store
    return settings_store


@pytest.mark.parametrize("rel", _mirrored())
def test_gespiegelte_datei_findet_ihre_einstellungen(rel):
    ss = _relay_store()
    schluessel, attribute, offen = zugriffe((WURZEL / rel).read_text(encoding="utf-8"))
    fehlen = sorted(s for s in schluessel if s not in ss.DEFAULTS)
    assert not fehlen, f"{rel}: Schlüssel fehlen in den Relay-DEFAULTS: {fehlen}"
    keine = sorted(a for a in attribute if not hasattr(ss, a))
    assert not keine, f"{rel}: settings_store.{keine} gibt es im Relay nicht"
    assert not offen, f"{rel}: Schlüssel nicht statisch bestimmbar: {offen}"


def test_konstante_wird_aufgeloest():
    s, _, offen = zugriffe('import settings_store\nK = "X_Y"\ndef f():\n'
                           '    return settings_store.get(K), settings_store.get_bool("Z")\n')
    assert s == {"X_Y", "Z"} and offen == []


def test_unaufloesbarer_schluessel_faellt_auf():
    _, _, offen = zugriffe("import settings_store\ndef f(k):\n    return settings_store.get(k)\n")
    assert offen


def importe(quelltext: str) -> set[str]:
    """Oberste Modulnamen aller Importe — auch innerhalb von Funktionen (spät geladen)."""
    namen = set()
    for n in ast.walk(ast.parse(quelltext)):
        if isinstance(n, ast.Import):
            namen.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            namen.add(n.module.split(".")[0])
    return namen


# Fremde Importe einer gespiegelten Datei, die im Relay nie erreicht werden — je mit der
# Stelle, die sie ersetzt. Die Ersetzung wird unten geprüft, nicht nur behauptet.
NAHT = {
    "app/direktversand.py": {"aussenadresse"},   # nur in _helo(); direktweg setzt _helo = helo
}


def _naht_sitzt(rel: str) -> None:
    if rel == "app/direktversand.py":
        import direktversand
        import direktweg
        assert direktversand._helo is direktweg.helo, "direktweg ersetzt direktversand._helo nicht"


@pytest.mark.parametrize("rel", _mirrored())
def test_gespiegelte_datei_findet_ihre_bibliotheken(rel):
    """dkim_signatur lädt `dkim` (dkimpy) erst beim Signieren — ein fehlendes Paket fiele also
    erst bei der ersten signierten Mail auf. Jeder Import muss auflösbar sein
    (Standardbibliothek, Relay-Modul oder Paket aus requirements.lock)."""
    import importlib.util as iu
    import nur_docker
    fehlen = sorted(m for m in importe((WURZEL / rel).read_text(encoding="utf-8"))
                    if iu.find_spec(m) is None and m not in NAHT.get(rel, set()))
    if rel in NAHT:
        _naht_sitzt(rel)
    if fehlen and set(fehlen) <= nur_docker.BIBLIOTHEKEN and not nur_docker.aktiv():
        pytest.skip(f"{rel}: {fehlen} nur im Docker-Image (requirements-docker.lock); außerhalb "
                    "sperrt nur_docker den Pfad (tests/test_nur_docker.py). Im Image geprüft.")
    assert not fehlen, f"{rel}: im Relay nicht auflösbar: {fehlen}"


def test_spaeter_import_wird_erkannt():
    assert importe("def f():\n    import dkim\n    from dns import resolver\n") == {"dkim", "dns"}
