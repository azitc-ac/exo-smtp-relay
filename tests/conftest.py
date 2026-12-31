"""Gemeinsame Vorbereitung der Testsuite.

⚠️ DATA_DIR wird gesetzt, BEVOR irgendein Anwendungsmodul importiert wird: Die
Module lesen `config.DATA_DIR` beim Import und legen daraus ihre Pfade fest.
Ein Wegwerf-Verzeichnis, das es ausserhalb des Laufs nicht gibt, kann niemand
versehentlich treffen — auch nicht die echten Daten eines Betreibers.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import netz_sperre  # noqa: E402

netz_sperre.einrichten()          # vor jedem Anwendungsmodul: wer sich socket-Funktionen beim Import merkt, bekommt die gesperrten


@pytest.fixture(autouse=True)
def _kein_netz(request, monkeypatch):
    """Rot, sobald ein Test nach außen will, auch wenn der Code den Fehler abfängt. Erste Fixture, also zuletzt geprüft."""
    netz_sperre.versuche.clear()
    netz_sperre.erlaubt = {h for m in request.node.iter_markers("netz_lesend") for h in m.args}
    monkeypatch.setattr("urllib.request.urlopen", netz_sperre.nebenabruf)
    yield
    netz_sperre.erlaubt = set()
    offen = list(dict.fromkeys(netz_sperre.versuche))
    netz_sperre.versuche.clear()
    assert not offen, "Der Test will ins Netz, die Gegenstelle gehört ersetzt: " + "; ".join(offen)


_TEST_DATA = Path(tempfile.mkdtemp(prefix="exo-relay-tests-"))
os.environ["DATA_DIR"] = str(_TEST_DATA)
os.environ.setdefault("PWSH", "pwsh-gibt-es-im-test-nicht")

WURZEL = Path(__file__).resolve().parent.parent
APP = WURZEL / "app"
sys.path.insert(0, str(APP))

# Mögliche Orte des Vergleichsbaums für die Abgleichstests.
# Für die Spiegelprüfung.
GATEWAY_KANDIDATEN = (WURZEL.parent / "app", WURZEL.parent / "EXO-Signature-Gateway" / "app")
# EXO_GATEWAY_PFAD: fester Stand statt des Nachbarordners, in dem gerade jemand arbeiten kann.
if os.environ.get("EXO_GATEWAY_PFAD"):
    GATEWAY_KANDIDATEN = (Path(os.environ["EXO_GATEWAY_PFAD"]) / "app",)


def gateway_app() -> Path | None:
    for k in GATEWAY_KANDIDATEN:
        if (k / "smtp_relay.py").is_file():
            return k
    return None


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    yield d
    for p in sorted(d.rglob("*"), reverse=True):
        try:
            p.chmod(0o700 if p.is_dir() else 0o600)
        except OSError:
            pass


@pytest.fixture
def einstellungen(monkeypatch):
    """Einstellungen als Wörterbuch — `settings_store.get` liest daraus."""
    werte = {
        "SMTP_RELAY_ENABLED": True,
        "SMTP_RELAY_LERN_NETZE": [],
        "SMTP_RELAY_LERN_BIS": "",
        "SMTP_RELAY_EXTERN_VORGABE": False,
        "REINJECT_MODE": "smtp",
        "TENANT_DOMAIN": "firma.onmicrosoft.com",
        "PUBLIC_HOSTNAME": "relay.firma.at",
        "EXO_SUBMIT_MODE": "smarthost",
        "EXO_SMARTHOST": "firma-at.mail.protection.outlook.com",
        "ADRESSEN_ZUSAETZLICH": [],
    }
    import settings_store
    for k in ("DOMAIN_ROUTES", "EXTERN_ROUTE"):         # Mail-Routing: wie ab Werk
        werte[k] = settings_store.DEFAULTS[k]
    monkeypatch.setattr(settings_store, "get", lambda k, *a, **kw: werte.get(k))
    monkeypatch.setattr(settings_store, "update", lambda patch: werte.update(patch))
    return werte


# Gemessen mit --durations: längster Test rund 25 s (Ankersprung), alle anderen < 5 s.
# Rund das Dreifache plus Reserve für langsamere Runner — ein höheres Limit ließe Hänger zu spät auffallen.
ZEITLIMIT_S = 90


@pytest.fixture(autouse=True)
def _zeitlimit_je_test(request):
    """Ein hängender Test wird ROT statt still (etwa ein Browsertest, der an einem endlosen
    Live-Stream hängt — die GitHub-CI würde sonst bis zu ihrem 6-h-Limit warten).
    SIGALRM unterbricht auch blockierende Aufrufe (PEP 475: der Handler läuft, seine Ausnahme bricht den Aufruf ab). Unter Windows gibt es kein SIGALRM — dort greift
    nur das Zeitlimit des Laufs. Eigene Grenze je Test: @pytest.mark.zeitlimit(s)."""
    import signal
    if not hasattr(signal, "SIGALRM"):
        yield
        return
    marke = request.node.get_closest_marker("zeitlimit")
    grenze = int(marke.args[0]) if marke else ZEITLIMIT_S

    def abbruch(signum, frame):
        raise TimeoutError(f"{request.node.nodeid}: länger als {grenze} s — der Test hängt")
    alt = signal.signal(signal.SIGALRM, abbruch)
    signal.alarm(grenze)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, alt)


@pytest.fixture(autouse=True)
def _schluesselordner_je_test(monkeypatch, tmp_path_factory):
    """Der Schlüssel der Geheimablage liegt außerhalb des Datenordners; jeder Test bekommt einen eigenen Ordner,
    damit kein Test einen Schlüssel im gemeinsamen Elternordner hinterlässt oder von dort erbt.

    Dazu gehört der Bestand: Schreibt ein Test über den gemeinsamen Datenordner in die Geheimablage (etwa über die
    Oberfläche, ohne eigenen DATA_DIR), läge `data/geheim/geheim.enc` mit SEINEM Schlüssel für alle folgenden Tests
    desselben Prozesses da, und jedes spätere Lesen scheiterte an „Schlüssel fehlt“. Welcher Test danach im selben
    Prozess läuft, entscheidet die Verteilung auf die Arbeiter."""
    monkeypatch.setenv("SCHLUESSEL_DIR", str(tmp_path_factory.mktemp("schluessel")))
    shutil.rmtree(_TEST_DATA / "geheim", ignore_errors=True)
    yield
    shutil.rmtree(_TEST_DATA / "geheim", ignore_errors=True)


@pytest.fixture(autouse=True)
def _kein_dns_fuer_den_rechnernamen(monkeypatch):
    """socket.getfqdn() fragt das DNS und wartet auf manchen Rechnern 35 s — jeder smtplib-Client im
    Test (ohne local_hostname) und jeder aiosmtpd-Server (ohne Servername) hinge daran. Der
    Programmcode ruft es nirgends auf (tests/test_smtp_servername.py prüft das)."""
    import socket
    monkeypatch.setattr(socket, "getfqdn", lambda name="": "localhost")


@pytest.fixture(autouse=True)
def _windows_wege_aus(monkeypatch):
    """update_tausch.WINDOWS steht unter Windows auf True: data\\-Rechte per install.ps1 und
    Wrapper-Neustart per schtasks würden in jedem Ablauf-Test ECHT laufen. Aus — Tests, die genau
    das prüfen, schalten es gezielt ein (test_aktualisierung._windows)."""
    import update_tausch
    monkeypatch.setattr(update_tausch, "WINDOWS", False)


import dns_pruefung  # noqa: E402

# Die echte Prüfung — Tests der DNS-Prüfung holen sie sich zurück (test_tls_ohne_selbstsigniert).
DNS_ECHT = dns_pruefung.pruefen


@pytest.fixture(autouse=True)
def _direktweg_gedaechtnis_frisch(monkeypatch, tmp_path):
    """direktweg merkt sich, wer bei einem Teilausfall schon an Postfix übergeben wurde (Speicher
    und data/). Ohne Zurücksetzen übersprünge ein späterer Test mit derselben Nachricht den Postfix;
    die Datei liegt je Test im tmp_path, nie im echten Datenverzeichnis."""
    import direktweg
    monkeypatch.setattr(direktweg, "_uebergeben", {})
    monkeypatch.setattr(direktweg, "_versuche", {})
    monkeypatch.setattr(direktweg, "_uebergeben_pfad", lambda: tmp_path / direktweg.UEBERGEBEN_DATEI)


@pytest.fixture(autouse=True)
def _tls_stand_frisch(monkeypatch):
    """tls_stand merkt sich modulweit, womit die Oberfläche gestartet ist. Ein Test, der
    merken_beim_start ruft, ließe das sonst stehen — und der nächste sähe „ohne TLS gestartet,
    Zertifikat da“, also einen Neustart von selbst (tls_umschalten). Jeder Test beginnt mit None
    (= nicht gemerkt, keine Aussage)."""
    import tls_stand
    monkeypatch.setattr(tls_stand, "_geladen", None)


@pytest.fixture(autouse=True)
def _dns_ok(monkeypatch):
    """Schritt 2 gilt nur mit aufgelöstem Hostnamen als erledigt (dns_pruefung). Die Testnamen
    (relay.firma.at …) gibt es in keinem DNS; ohne diese Vorgabe hinge jeder Seitentest am Netz des
    Testrechners. Tests der Prüfung selbst setzen DNS_ECHT wieder ein."""
    monkeypatch.setattr(dns_pruefung, "pruefen", lambda name, **kw: {
        "ok": bool(name), "name": name or "", "adressen": ["192.0.2.10"], "eigene": ["192.0.2.10"],
        "hinweis": f"{name} löst auf diesen Server auf (192.0.2.10)." if name else ""})


def teil_auswaehlen(items: list, teil: str) -> tuple[list, list]:
    """„i/n“ (i ab 1): jeder n-te Test ab dem i-ten. Liefert (behalten, abgewählt).
    Die n Teile zusammen sind genau die Menge aller Tests — jeder in genau einem."""
    i, n = (int(x) for x in teil.split("/"))
    if not 1 <= i <= n:
        raise pytest.UsageError(f"--teil={teil}: erwartet i/n mit 1 <= i <= n")
    return ([t for k, t in enumerate(items) if k % n == i - 1],
            [t for k, t in enumerate(items) if k % n != i - 1])


def pytest_addoption(parser):
    parser.addoption("--teil", default="", metavar="I/N",
                     help="nur den I-ten von N gleich großen Teilen der gesammelten Tests laufen lassen "
                          "(CI: die Tests unter Windows auf mehrere Jobs verteilen)")


def pytest_collection_modifyitems(config, items):
    teil = config.getoption("--teil")
    if teil:
        behalten, abgewaehlt = teil_auswaehlen(items, teil)
        config.hook.pytest_deselected(items=abgewaehlt)
        items[:] = behalten


@pytest.fixture(autouse=True)
def _kein_speicherband_durch_den_rechner(monkeypatch):
    """Das Band „Speicher wird knapp“ hängt am freien Platz des Rechners, auf dem der Test läuft — ein
    fast voller Runner verschöbe sonst jede Layout-Messung. Aus; tests/test_speicher.py schaltet es gezielt ein."""
    try:
        from webui import deps
    except Exception:                                         # noqa: BLE001
        return
    monkeypatch.setitem(deps.templates.env.globals, "speicher_warnung", lambda: None)


def _testclient_wie_ein_browser():
    """Browser nennen ihre Herkunft; TestClient tut es nicht. Tests der Prüfung selbst: test_herkunftspruefung.py."""
    from fastapi.testclient import TestClient
    echt = TestClient.__init__

    def init(self, *a, **kw):
        echt(self, *a, **kw)
        self.headers.setdefault("origin", str(self.base_url).rstrip("/"))
    TestClient.__init__ = init


_testclient_wie_ein_browser()
