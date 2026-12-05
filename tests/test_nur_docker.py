"""Direktversand und DKIM sind außerhalb von Docker nicht erreichbar.

Rot, sobald
  * ein Relay-Modul (nicht gespiegelt) dkim_signatur/direktversand importiert, ohne in
    nur_docker.ZUGELASSEN zu stehen, oder als zugelassenes nicht nur_docker.pruefen() ruft,
  * die Einstellungen DKIM_*/DIREKT_* außerhalb von Docker annehmen,
  * nur_docker.pruefen() außerhalb von Docker durchlässt.
"""
import ast
import importlib.util
import pathlib

import pytest

import nur_docker

WURZEL = pathlib.Path(__file__).resolve().parents[1]


def _gespiegelt() -> set[str]:
    spec = importlib.util.spec_from_file_location("driftcheck", WURZEL / "tools" / "driftcheck.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {rel for rel, _ in mod.MIRRORED}


def _importiert_gesperrtes(baum) -> bool:
    for n in ast.walk(baum):
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] in nur_docker.GESPERRTE_MODULE
                                             for a in n.names):
            return True
        if isinstance(n, ast.ImportFrom) and n.module and n.module.split(".")[0] in nur_docker.GESPERRTE_MODULE:
            return True
    return False


def _ruft_pruefen(baum) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "pruefen" and getattr(n.func.value, "id", "") == "nur_docker"
               for n in ast.walk(baum))


def verletzungen(wurzel: pathlib.Path, gespiegelt: set[str], zugelassen) -> list[str]:
    aus = []
    for p in sorted((wurzel / "app").rglob("*.py")):
        rel = p.relative_to(wurzel).as_posix()
        if rel in gespiegelt or "__pycache__" in rel:
            continue
        baum = ast.parse(p.read_text(encoding="utf-8"))
        if not _importiert_gesperrtes(baum):
            continue
        if p.stem not in zugelassen:
            aus.append(f"{rel}: importiert Direktversand/DKIM, steht nicht in nur_docker.ZUGELASSEN")
        elif not _ruft_pruefen(baum):
            aus.append(f"{rel}: zugelassen, ruft aber nur_docker.pruefen() nicht")
    return aus


def test_kein_relay_modul_erreicht_dkim_ohne_sperre():
    assert verletzungen(WURZEL, _gespiegelt(), nur_docker.ZUGELASSEN) == []


def test_pruefung_erkennt_ungesperrten_aufruf(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "versand.py").write_text("def f():\n    import dkim_signatur\n")
    assert verletzungen(tmp_path, set(), frozenset()) != []
    assert verletzungen(tmp_path, set(), frozenset({"versand"})) != [], "zugelassen, aber ohne pruefen()"
    (tmp_path / "app" / "versand.py").write_text(
        "import nur_docker\ndef f():\n    nur_docker.pruefen()\n    import dkim_signatur\n")
    assert verletzungen(tmp_path, set(), frozenset({"versand"})) == []


@pytest.mark.parametrize("art,gesperrt", [("windows", True), ("systemd", True), ("manuell", True),
                                          ("docker", False)])
def test_pruefen_je_betriebsart(monkeypatch, art, gesperrt):
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    if gesperrt:
        with pytest.raises(nur_docker.NurDocker, match="nur in der Docker-Variante"):
            nur_docker.pruefen()
    else:
        nur_docker.pruefen()


@pytest.mark.parametrize("art,meldung", [("windows", "Docker-Variante"), ("systemd", "Docker-Variante"),
                                         ("docker", "eigenen Abschnitt")])
def test_einstellungen_nur_im_container(monkeypatch, art, meldung):
    """Außerhalb von Docker gesperrt; im Container nur über /api/dkim/* (dort entsteht der Schlüssel)."""
    from fastapi.testclient import TestClient
    import settings_store
    from webui.app import app
    from webui.deps import _require_admin
    monkeypatch.setenv("RELAY_BETRIEBSART", art)
    gespeichert = {}
    monkeypatch.setattr(settings_store, "update", lambda d: gespeichert.update(d))
    app.dependency_overrides[_require_admin] = lambda: "admin"
    try:
        r = TestClient(app, base_url="https://testserver").post(
            "/api/einstellungen", json={"DKIM_DOMAINS": {"firma.at": "s1"}})
        assert r.status_code == 400
        assert meldung in r.json()["error"] and "DKIM_DOMAINS" not in gespeichert
    finally:
        app.dependency_overrides.pop(_require_admin, None)
