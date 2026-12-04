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


def _cli_teil() -> str:
    text = (WURZEL / "docs/azure-dns.md").read_text(encoding="utf-8")
    return text.split("## Dasselbe per Azure CLI", 1)[1].split("\n## ", 1)[0]


def test_azure_cli_sagt_fuer_welche_shell():
    """Die Befehle sind Bash-Syntax. Vor dem ersten Block steht, dass sie für Bash bzw. die Cloud Shell
    sind und in Windows PowerShell so nicht laufen."""
    vorspann = _cli_teil().split("```", 1)[0]
    assert "Bash" in vorspann and "Cloud Shell" in vorspann and "PowerShell" in vorspann, vorspann


def test_azure_cli_unterzone_vor_der_rolle():
    """Mit Unterzone: erst anlegen, dann ZONE auf die Unterzone setzen, dann die Rolle auf $ZONE —
    sonst bekäme die App das Recht auf die Hauptzone, gegen die Empfehlung der Anleitung."""
    cli = _cli_teil()
    anlegen = cli.index("az network dns zone create")
    umsetzen = cli.index("ZONE=mail.$ZONE")
    rolle = cli.index("az role assignment create")
    assert anlegen < umsetzen < rolle, (anlegen, umsetzen, rolle)
    assert cli[rolle:].split("\n", 2)[1].rstrip().endswith("/dnszones/$ZONE")


def test_readme_docker_aktualisieren_und_belegte_ports():
    """Selbst gebaut: Update im vorhandenen Ordner (Daten in ./data), nicht neu klonen; belegte Ports
    über docker-compose.override.yml mit !override. Der Daten-Pfad muss zur docker-compose.yml passen."""
    docker = README.split("### Docker (Linux, Raspberry Pi)", 1)[1].split("\n### ", 1)[0]
    assert "git fetch --tags && git checkout v<version>" in docker and "nicht neu klonen" in docker
    assert "./data" in docker and "- ./data:/app/data" in (WURZEL / "docker-compose.yml").read_text(encoding="utf-8")
    assert "docker-compose.override.yml" in docker and "ports: !override" in docker
