"""README, Anleitung und Oberfläche sagen dasselbe: welche DNS-Provider es gibt, wer den
Connector anlegt, in welcher Reihenfolge Let's Encrypt eingerichtet wird und wie man ohne
echtes Gerät eine Testmail schickt."""
import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

from test_oberflaeche import _anmelden, client  # noqa: E402,F401  (Fixture)

README = (WURZEL / "README.md").read_text(encoding="utf-8")
VORLAGEN = WURZEL / "app/webui/templates"


def _alle_texte():
    yield "README.md", README
    yield "docs/azure-dns.md", (WURZEL / "docs/azure-dns.md").read_text(encoding="utf-8")
    for p in VORLAGEN.glob("*.html"):
        yield p.name, p.read_text(encoding="utf-8")


def test_jede_nennung_der_dns_api_nennt_alle_provider():
    """Wo die README DNS-01 „über die DNS-API von …“ beschreibt, stehen alle Provider des Katalogs."""
    import dns_provider
    titel = [cls.TITEL for cls in dns_provider.PROVIDER.values()]
    stellen = re.findall(r"DNS-API von (.{0,80})", README.replace("\n", " "))
    assert stellen, "keine Stelle „DNS-API von …“"
    for st in stellen:
        for t in titel:
            assert t in st, (t, st)


def test_connector_legt_der_assistent_an_ueberall_gleich():
    """README (Rückweg und Einrichtung Schritt 4) und Oberfläche Schritt 4: Der Assistent legt den
    Connector an, PowerShell läuft nur intern — kein „per PowerShell“ als Anweisung an den Betreiber."""
    schritt4 = (VORLAGEN / "einrichtung.html").read_text(encoding="utf-8")
    for name, text in (("README", README), ("einrichtung.html", schritt4)):
        assert "du tippst nichts" in text, name
    assert "Variante, per PowerShell." not in README
    assert "Läuft per PowerShell mit dem Modul" not in schritt4


def test_eine_reihenfolge_fuer_lets_encrypt():
    """Überall: erst „DNS-Provider testen“, dann ausstellen; Speichern macht das Ausstellen selbst.
    Kein Text verlangt „speichern, dann …“, und jeder Ausstellweg speichert wirklich vorher."""
    for name, text in _alle_texte():
        flach = " ".join(text.split())
        assert not re.search(r"[Ss]peichern\*?,? (dann|→)", flach), name
        assert "*Speichern* →" not in flach, name
    js = (VORLAGEN / "_letsencrypt.html").read_text(encoding="utf-8")
    for fn in ("dns01Auto", "leHttp", "dns01Start"):
        rumpf = js.split(f"async function {fn}(", 1)[1].split("\nasync function", 1)[0]
        assert "await leVorherSpeichern(" in rumpf, fn
    assert "Gespeichert wird beim Ausstellen von selbst" in js
    assert "Gespeichert wird beim Ausstellen von selbst" in (VORLAGEN / "einrichtung.html").read_text(encoding="utf-8")


def test_testmail_ohne_echtes_geraet_erklaert(client):  # noqa: F811
    """Ohne freigegebenes Gerät sagt Schritt 6, wie man trotzdem testet — und die README auch."""
    _anmelden(client)
    seite = client.get("/einrichtung").text
    hinweis = seite.split('id="testmail-ohne-geraet"', 1)[1].split("</p>", 1)[0]
    assert "<code>192.0.2.10</code>" in hinweis and "löschen" in hinweis
    schritt6 = README.split("6. **Abschluss**", 1)[1][:600]
    assert "Testmail" in schritt6 and "`192.0.2.10`" in schritt6


def test_zwischenablage_nur_ueber_den_gemeinsamen_weg():
    """Jeder Kopieren-Knopf nutzt zwischenablage() aus base.html (mit Zeitgrenze) — ein direkter
    Aufruf von clipboard.writeText bliebe bei einer offenen Berechtigungsabfrage stumm."""
    funde = [p.name for p in VORLAGEN.glob("*.html")
             if "clipboard.writeText(" in p.read_text(encoding="utf-8") and p.name != "base.html"]
    assert not funde, funde
