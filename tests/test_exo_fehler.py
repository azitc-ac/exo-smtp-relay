"""Fehler aus Exchange Online (PowerShell): ein vorübergehender Netzfehler wird einmal wiederholt;
bleibt es beim Fehler, steht ein verständlicher Satz an der Meldung und die Rohausgabe nur
aufklappbar darunter."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from test_oberflaeche import client  # noqa: E402,F401  (Fixture)
from test_tls_anzeige import _browser  # noqa: E402

# Typische Ausgabe von PowerShell bei abgerissener Verbindung zu Exchange Online.
NETZFEHLER = """[RELAY-SETUP] Verbinde mit Exchange Online (app-only) fuer firma.onmicrosoft.com

Error while copying content to a stream.
At C:\\Program Files\\WindowsPowerShell\\Modules\\ExchangeOnlineManagement\\3.10.1\\netFramework\\ExchangeOnlineManagement.psm1:591 char:21
+                     throw $_.Exception.InnerException;
+                     ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : OperationStopped: (:) [], HttpRequestException
    + FullyQualifiedErrorId : Error while copying content to a stream."""


@pytest.fixture
def laeufe(monkeypatch):
    import exo_setup
    antworten, aufrufe = [], []
    monkeypatch.setattr(exo_setup, "WARTEN_VOR_WIEDERHOLUNG", 0)

    def einmal(args, timeout=300):
        aufrufe.append(args)
        return dict(antworten.pop(0))
    monkeypatch.setattr(exo_setup, "_run_einmal", einmal)
    return antworten, aufrufe


def test_netzfehler_wird_einmal_wiederholt(laeufe):
    import exo_setup
    antworten, aufrufe = laeufe
    antworten += [{"ok": False, "output": NETZFEHLER, "rc": 1}, {"ok": True, "output": "[OK] fertig", "rc": 0}]
    r = exo_setup._run(["-File", "x.ps1"])
    assert r["ok"] and r.get("wiederholt") and len(aufrufe) == 2, r


def test_bleibender_netzfehler_verstaendlich_mit_rohausgabe(laeufe):
    import exo_setup
    antworten, aufrufe = laeufe
    antworten += [{"ok": False, "output": NETZFEHLER, "rc": 1}] * 2
    r = exo_setup._run(["-File", "x.ps1"])
    assert not r["ok"] and len(aufrufe) == 2
    assert "vorübergehender Netzfehler" in r["meldung"] and "erneut versuchen" in r["meldung"], r
    assert "HttpRequestException" not in r["meldung"] and r["output"] == NETZFEHLER


def test_anderer_fehler_nicht_wiederholt_aber_erklaert(laeufe):
    import exo_setup
    antworten, aufrufe = laeufe
    antworten += [{"ok": False, "output": "[RELAY-SETUP] x\nThe term 'New-InboundConnector' is not recognized "
                                          "as the name of a cmdlet, function, script file", "rc": 1}]
    r = exo_setup._run(["-File", "x.ps1"])
    assert len(aufrufe) == 1 and "Exchange-Administrator" in r["meldung"], r
    antworten += [{"ok": False, "output": "[RELAY-SETUP] x\nIrgendwas Neues ging schief\nAt C:\\x.ps1:3", "rc": 1}]
    r = exo_setup._run(["-File", "x.ps1"])
    assert "Irgendwas Neues ging schief" in r["meldung"] and "At C:" not in r["meldung"], r


def test_geschwister_nutzen_die_meldung(laeufe, monkeypatch):
    """Anmeldung testen und Connector prüfen zeigen denselben Satz statt der Rohausgabe."""
    import exo_setup
    antworten, _ = laeufe
    monkeypatch.setattr(exo_setup, "_voraussetzungen", lambda: (True, ""))
    monkeypatch.setattr(exo_setup, "_verbindung_kopf", lambda: "")
    for fn in (exo_setup.verbindung_testen, exo_setup.connector_pruefen):
        antworten += [{"ok": False, "output": NETZFEHLER, "rc": 1}] * 2
        r = fn()
        assert "vorübergehender Netzfehler" in r["text"] and "HttpRequestException" not in r["text"], (fn, r)


@pytest.mark.parametrize("pfad", ["/einstellungen#connector", "/einrichtung"])
def test_browser_rohausgabe_nur_aufklappbar(client, monkeypatch, pfad):  # noqa: F811
    import exo_setup
    import settings_store
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.at", "AZURE_APP_CREATED": True,
                           "CLIENT_ID": "x", "TENANT_DOMAIN": "firma.onmicrosoft.com"})
    monkeypatch.setattr(exo_setup, "connector_einrichten", lambda h, ips=None, ip_entfernen=False: {
        "ok": False, "output": NETZFEHLER, "meldung": exo_setup.fehler_erklaeren(NETZFEHLER)})

    def schritte(seite):
        seite.evaluate("() => connectorEinrichten(document.querySelector('[onclick^=\"connectorEinrichten\"]'))")
        seite.wait_for_function("() => document.getElementById('conn-result').textContent.length > 0")
        return seite.evaluate("""() => { const box = document.getElementById('conn-output-box');
            return {meldung: document.getElementById('conn-result').textContent,
                    sichtbar: box.offsetParent !== null, offen: box.open,
                    roh: document.getElementById('conn-output').textContent,
                    rohSichtbar: document.getElementById('conn-output').checkVisibility()}; }""")
    m = _browser(monkeypatch, pfad, schritte)
    assert "vorübergehender Netzfehler" in m["meldung"], m
    assert m["sichtbar"] and not m["offen"] and not m["rohSichtbar"], m
    assert "HttpRequestException" in m["roh"], m
