"""Jede gespiegelte Datei findet im Relay die Einstellungen, Module und Attribute, die sie braucht.

Die Module aus tools/driftcheck.py MIRRORED werden im Relay nicht angepasst. Liest eines
einen Schlüssel, der in den Relay-DEFAULTS fehlt, verwirft settings_store.update() ihn still über
nur_bekannte() — die Einstellung lässt sich nie setzen, und niemand merkt es. Ebenso bricht ein
Aufruf settings_store.<funktion>, die es im Relay nicht gibt, erst zur Laufzeit.

Geprüft per AST, ohne die Module zu importieren:
  * settings_store.get/get_bool/get_int("SCHLUESSEL") — auch get(KONSTANTE), wenn KONSTANTE im
    Modul als String festgelegt ist (smtp_proxy liest so SMTP_PROXY_QUELLEN; ein Abgleich nur
    über String-Literale fände das nicht).
  * jedes Attribut settings_store.<name> existiert im Relay-settings_store.
  * jedes Attribut eines Relay-Moduls (config.<name>, smtp_relay.<name>, auch `from config import
    name`) existiert im Relay — eine Gateway-Einstellung wie config.TENANT_ID bräche sonst erst
    beim ersten Aufruf.
  * jedes importierte Modul gibt es im Relay (Standardbibliothek, Relay-Modul, installiertes
    Paket) oder es steht in NAHT, mit dem Grund, warum es nie erreicht wird.

Gegenprobe: domain_routing.py des Gateways (liest config.EXO_SMARTHOST, config.TENANT_ID und
importiert exo_mailusers) fiele hier durch — test_gegenprobe_*.
"""
import ast
import importlib
import importlib.util
import pathlib
import sys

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


# Zugriffe mit berechnetem Schlüssel — je Datei der Ausdruck (wie ast.unparse ihn schreibt) und die
# Schlüssel, die er erreichen kann, aus dem echten Modul abgeleitet statt abgeschrieben.
def _azure_dynamisch(ausdruck: str, m) -> set[str]:
    import re
    if ausdruck == "settings_store.get(_feld(f))":
        return {m._feld(f) for f in m.ANZEIGE_FELDER}
    if ausdruck == "settings_store.get(schluessel)":            # hostname(): erst LE, dann öffentlich
        return {"LE_DOMAIN", "PUBLIC_HOSTNAME"}
    feld = re.fullmatch(r"settings_store\.get\(_feld\('(\w+)'\)\)", ausdruck)
    return {m._feld(feld.group(1))} if feld else set()


DYNAMISCH = {"app/azure_dns_app.py": ("azure_dns_app", _azure_dynamisch)}


@pytest.mark.parametrize("rel", _mirrored())
def test_gespiegelte_datei_findet_ihre_einstellungen(rel):
    ss = _relay_store()
    schluessel, attribute, offen = zugriffe((WURZEL / rel).read_text(encoding="utf-8"))
    if rel in DYNAMISCH:
        modul, aufloesen = DYNAMISCH[rel]
        m = importlib.import_module(modul)
        rest = []
        for eintrag in offen:
            erreichbar = aufloesen(eintrag.split(": ", 1)[1], m)
            if erreichbar:
                schluessel |= erreichbar
            else:
                rest.append(eintrag)
        offen = rest
    fehlen = sorted(s for s in schluessel if s not in ss.DEFAULTS)
    assert not fehlen, f"{rel}: Schlüssel fehlen in den Relay-DEFAULTS: {fehlen}"
    keine = sorted(a for a in attribute if not hasattr(ss, a))
    assert not keine, f"{rel}: settings_store.{keine} gibt es im Relay nicht"
    assert not offen, f"{rel}: Schlüssel nicht statisch bestimmbar: {offen}"


def test_dynamische_schluessel_werden_aufgeloest():
    """Gegenprobe: ein berechneter Schlüssel, der im Relay fehlt, fällt auf."""
    import azure_dns_app
    assert _azure_dynamisch("settings_store.get(_feld('gibts_nicht'))", azure_dns_app) == {"DNS01_AZURE_GIBTS_NICHT"}
    assert "DNS01_AZURE_GIBTS_NICHT" not in _relay_store().DEFAULTS
    assert _azure_dynamisch("settings_store.get(irgendwas)", azure_dns_app) == set()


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
NAHT: dict[str, dict[str, str]] = {
    "app/direktversand.py": {
        "aussenadresse": "nur in _helo(); direktweg setzt direktversand._helo = helo",
    },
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
    import nur_docker
    fehlen = fehlende_module((WURZEL / rel).read_text(encoding="utf-8"), NAHT.get(rel, {}))
    if rel in NAHT:
        _naht_sitzt(rel)
    if fehlen and set(fehlen) <= nur_docker.BIBLIOTHEKEN and not nur_docker.aktiv():
        pytest.skip(f"{rel}: {fehlen} nur im Docker-Image (requirements-docker.lock); außerhalb "
                    "sperrt nur_docker den Pfad (tests/test_nur_docker.py). Im Image geprüft.")
    assert not fehlen, f"{rel}: im Relay nicht auflösbar: {fehlen}"


def test_spaeter_import_wird_erkannt():
    assert importe("def f():\n    import dkim\n    from dns import resolver\n") == {"dkim", "dns"}


# ── Attribute der Relay-Module und Herkunft der Importe ──────────────────────

APP = WURZEL / "app"


def relay_modul(name: str) -> bool:
    return (APP / f"{name}.py").is_file() or (APP / name / "__init__.py").is_file()


def vorhanden(name: str) -> bool:
    """Standardbibliothek, Relay-Modul oder installiertes Paket. Ein Fund im Repo außerhalb von
    app/ (tests/, tools/) zählt nicht — dort sucht der Dienst nicht."""
    if name in sys.stdlib_module_names or relay_modul(name):
        return True
    spec = importlib.util.find_spec(name)
    if spec is None:
        return False
    herkunft = pathlib.Path(spec.origin or (list(spec.submodule_search_locations or []) or [""])[0]).resolve()
    # Nur tests/ und tools/ zählen nicht; eine venv im Repo-Ordner (.venv) ist ein installiertes Paket.
    return not any(ordner in herkunft.parents for ordner in (WURZEL / "tests", WURZEL / "tools"))


def fehlende_module(quelltext: str, naht: dict[str, str] | None = None) -> list[str]:
    return sorted(m for m in importe(quelltext) if not vorhanden(m) and m not in (naht or {}))


def modul_attribute(quelltext: str) -> dict[str, set[str]]:
    """{Modul: gelesene Attribute} für `import m [as a]` + `a.x` und `from m import x`."""
    baum = ast.parse(quelltext)
    namen, attr = {}, {}
    for n in ast.walk(baum):
        if isinstance(n, ast.Import):
            for a in n.names:
                if "." not in a.name:
                    namen[a.asname or a.name] = a.name
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0 and "." not in n.module:
            attr.setdefault(n.module, set()).update(a.name for a in n.names if a.name != "*")
    for n in ast.walk(baum):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in namen:
            attr.setdefault(namen[n.value.id], set()).add(n.attr)
    return attr


def fehlende_attribute(quelltext: str) -> list[str]:
    """`modul.name`, die es in einem Relay-Modul nicht gibt (Module anderer Herkunft: nicht hier)."""
    fehlen = []
    for modul, namen in modul_attribute(quelltext).items():
        if not relay_modul(modul):
            continue
        m = importlib.import_module(modul)
        fehlen += [f"{modul}.{a}" for a in sorted(namen)
                   if not hasattr(m, a) and not relay_modul(f"{modul}/{a}")]
    return sorted(fehlen)


# Attribute, die es im Relay nicht gibt, deren Stelle das Relay aber nie erreicht — je mit den
# Funktionen, die dorthin führen. test_attribut_naht_wird_nie_erreicht prüft, dass keine davon
# außerhalb der Datei aufgerufen wird.
ATTR_NAHT: dict[str, dict[str, tuple[str, set[str]]]] = {}


@pytest.mark.parametrize("rel", _mirrored())
def test_gespiegelte_datei_findet_config_und_modul_attribute(rel):
    fehlen = [a for a in fehlende_attribute((WURZEL / rel).read_text(encoding="utf-8"))
              if a not in ATTR_NAHT.get(rel, {})]
    assert not fehlen, f"{rel}: im Relay nicht vorhanden: {fehlen}"


def test_attribut_naht_wird_nie_erreicht():
    for rel, eintraege in ATTR_NAHT.items():
        modul = pathlib.Path(rel).stem
        assert rel in _mirrored(), rel
        assert set(eintraege) <= set(fehlende_attribute((WURZEL / rel).read_text("utf-8"))), \
            f"{rel}: Ausnahme veraltet — das Attribut gibt es inzwischen, Eintrag streichen"
        for attr, (grund, wege) in eintraege.items():
            assert len(grund) >= 10, f"{rel}: {attr} ohne Grund"
            for datei in APP.rglob("*.py"):
                if datei == WURZEL / rel:
                    continue
                a = modul_attribute(datei.read_text(encoding="utf-8")).get(modul, set())
                assert not (a & wege), f"{datei.relative_to(WURZEL)} ruft {sorted(a & wege)} — " \
                                       f"erreicht {attr}, das es im Relay nicht gibt"


def test_naht_hat_einen_grund():
    for rel, eintraege in NAHT.items():
        assert rel in _mirrored(), f"NAHT nennt {rel}, das nicht gespiegelt ist"
        for modul, grund in eintraege.items():
            assert len(grund.strip()) >= 10, f"{rel}: {modul} ohne Grund"


# Gegenprobe ohne Gateway-Baum: die Zugriffe aus domain_routing.py des Gateways, wörtlich.
_PROBE = """
import routing_kern
import settings_store

def _intern(adresse):
    import exo_mailusers
    return exo_mailusers.ist_intern(adresse)

def _exo_ziel():
    import config
    port = settings_store.get("EXO_PORT") or config._ENV_SEEDS.get("EXO_PORT") or 25
    return config.EXO_SMARTHOST or settings_store.get("EXO_SMARTHOST") or "", port

def _eigen():
    import config
    return (config.TENANT_ID or settings_store.get("TENANT_ID") or "").strip().lower()
"""


def test_gegenprobe_gateway_zugriffe_fallen_auf():
    assert fehlende_attribute(_PROBE) == ["config.EXO_SMARTHOST", "config.TENANT_ID"]
    assert fehlende_module(_PROBE) == ["exo_mailusers"]
    assert fehlende_module(_PROBE, {"exo_mailusers": "Probe"}) == []


def test_gegenprobe_domain_routing_des_gateways():
    """Mit der echten Gateway-Datei: gespiegelt würde sie im Relay rot."""
    sys.path.insert(0, str(WURZEL / "tools"))
    try:
        import driftcheck
    finally:
        sys.path.remove(str(WURZEL / "tools"))
    gw = driftcheck.gateway_finden(None)
    datei = gw / "app" / "domain_routing.py" if gw else None
    if datei is None or not datei.is_file():
        pytest.skip("Quelle des Schwesterprodukts liegt nicht daneben")
    text = datei.read_text(encoding="utf-8")
    attr = fehlende_attribute(text)
    assert {"config.EXO_SMARTHOST", "config.TENANT_ID"} <= set(attr), attr
    assert "exo_mailusers" in fehlende_module(text), fehlende_module(text)


def test_from_import_und_alias_werden_erkannt():
    a = modul_attribute("import config as c\nfrom smtp_relay import gibts_nicht\nx = c.GIBTS_NICHT\n")
    assert a == {"config": {"GIBTS_NICHT"}, "smtp_relay": {"gibts_nicht"}}
    assert fehlende_attribute("from config import DATA_DIR\n") == []
