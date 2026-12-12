"""Das Durchsicht-Gate bricht ab, wenn eine Szene ein Fehlerband zeigt, das sie nicht ausdrücklich zeigen soll.

Das Rendern selbst läuft im Gate (und in der CI); hier die Struktur dahinter:
* Jede Kennung in der Bänderliste des Gates gibt es in den Vorlagen (sonst prüfte das Gate ein Band, das nie erscheint).
* Jede Szene in ERWARTETE_BAENDER gibt es im Gate (sonst bliebe eine Erlaubnis für eine gelöschte Szene stehen).
* Der Testaufbau stellt Zertifikat, Namensauflösung und certbot wie im Betrieb (sonst trüge jede Seite ein Band).
"""
import importlib.util
import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("durchsicht_gate", WURZEL / "tools" / "durchsicht_gate.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
QUELLE = (WURZEL / "tools" / "durchsicht_gate.py").read_text(encoding="utf-8")
VORLAGEN = "".join(p.read_text(encoding="utf-8") for p in (WURZEL / "app" / "webui" / "templates").glob("*.html"))


def test_jedes_band_der_liste_steht_in_den_vorlagen():
    ids = re.findall(r"#([a-z-]+-banner)(?![a-z])", g.BAENDER_JS)
    assert len(ids) == 7, ids
    fehlt = [i for i in ids if f'id="{i}"' not in VORLAGEN]
    assert not fehlt, fehlt
    assert 'id="db-warnungen"' in VORLAGEN


def test_jede_erlaubte_szene_gibt_es_im_gate():
    szenen = set(re.findall(r'aufnehmen\(s, "([a-z0-9-]+)"', QUELLE)) | set(re.findall(r'\("([a-z0-9-]+)", ', QUELLE))
    unbekannt = [n for n in g.ERWARTETE_BAENDER if n not in szenen and n != "aktualisierung-fehler"]
    assert not unbekannt, unbekannt


def test_der_aufbau_stellt_zertifikat_namensaufloesung_und_certbot_wie_im_betrieb():
    for muster in ("tls_cert.info = lambda", "dns_pruefung.pruefen = lambda", "le_certbot.verfuegbar = lambda: True",
                   "le_certbot.verwaltet = lambda: True", '"LE_AUTO_RENEW": True'):
        assert muster in QUELLE, muster


def test_die_abbruchpruefung_sitzt_in_aufnehmen():
    """Jede Aufnahme läuft durch aufnehmen(): die Prüfung steht dort, nicht an einzelnen Szenen."""
    teil = QUELLE.split("def aufnehmen(", 1)[1].split("png = seite.screenshot", 1)[0]
    assert "BAENDER_JS" in teil and "ERWARTETE_BAENDER" in teil and "sys.exit" in teil
