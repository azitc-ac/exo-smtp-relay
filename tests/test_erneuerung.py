"""Anzeige und Zeitplaner sagen dasselbe über die Erneuerung. „Wird automatisch erneuert“ darf
nicht schon deshalb dastehen, weil der Schalter an ist — bei DNS-01 von Hand warnt der Zeitplaner
nur, und der Betreiber verließe sich auf eine Erneuerung, die nie kommt.

Für JEDE Kombination aus Methode, DNS-Provider, Schalter, Aussteller, Namen, certbot und
certbot-Verwaltung gilt: Der Zeitplaner versucht genau dann eine Erneuerung, wenn die Anzeige
„automatisch“ verspricht. Dazu feste Erwartungen für typische Fälle, damit der
Vergleich nicht nur zwei gleich falsche Seiten bestätigt.
"""
import itertools
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from test_oberflaeche import _anmelden, client  # noqa: E402,F401  (Fixture)

NAME = "relay.firma.at"


def _st(le=True, namen=(NAME,)):
    return {"vorhanden": True, "lets_encrypt": le, "hostnames": list(namen), "not_after": "2027-03-03T00:00:00",
            "tage_rest": 5, "aussteller": "Let's Encrypt" if le else "Firma-CA"}


@pytest.fixture
def welt(einstellungen, monkeypatch):
    import le_certbot
    import scheduler
    import tls_acme_dns
    import tls_cert
    w = {"versuche": [], "st": _st(), "certbot": True, "verwaltet": True}
    monkeypatch.setattr(tls_cert, "info", lambda: w["st"])
    monkeypatch.setattr(le_certbot, "verfuegbar", lambda: w["certbot"])
    monkeypatch.setattr(le_certbot, "verwaltet", lambda: w["verwaltet"])
    monkeypatch.setattr(le_certbot, "erneuern", lambda *a, **k: w["versuche"].append("certbot") or ("unchanged", ""))
    monkeypatch.setattr(le_certbot, "ausstellen", lambda *a, **k: w["versuche"].append("ausstellen") or (False, "x"))

    async def automatisch(*a, **k):
        w["versuche"].append("dns01")
        raise RuntimeError("Fake: keine Verbindung")
    monkeypatch.setattr(tls_acme_dns, "automatisch", automatisch)
    einstellungen.update({"LE_RENEW_DAYS": 14, "LE_DOMAIN": NAME, "LE_LAUF": {}})
    w["einstellungen"] = einstellungen

    def lauf():
        monkeypatch.setattr(scheduler, "_le_versuch_tag", "")
        w["versuche"].clear()
        return scheduler._tls_pruefen()
    w["lauf"] = lauf
    return w


KOMBINATIONEN = list(itertools.product(("http01", "dns01"), ("", "ionos"), (True, False), (True, False),
                                       (True, False), (True, False), (True, False)))


def test_anzeige_und_zeitplaner_stimmen_in_jeder_kombination_ueberein(welt):
    import erneuerung
    automatisch_gesehen = set()
    for methode, provider, schalter, le, namen_voll, certbot, verwaltet in KOMBINATIONEN:
        welt["einstellungen"].update({"LE_METHODE": methode, "DNS01_PROVIDER": provider,
                                      "LE_AUTO_RENEW": schalter, "LE_LAUF": {}})
        welt["st"] = _st(le, (NAME,) if namen_voll else ("anderer.firma.at",))
        welt["certbot"], welt["verwaltet"] = certbot, verwaltet
        fall = (methode, provider, schalter, le, namen_voll, certbot, verwaltet)
        z = erneuerung.zustand()
        art, text = erneuerung.anzeige(z)
        ergebnis = welt["lauf"]()
        assert bool(welt["versuche"]) == z["automatisch"], (fall, z, ergebnis, welt["versuche"])
        assert ("automatisch erneuert" in text) == z["automatisch"] == (art == "success"), (fall, text)
        assert ("NICHT automatisch" in text) == (not z["automatisch"]), (fall, text)
        assert (ergebnis == "aus") == (z["grund"] == erneuerung.AUS), (fall, ergebnis, z)
        automatisch_gesehen.add(z["automatisch"])
    assert automatisch_gesehen == {True, False}


@pytest.mark.parametrize("methode, provider, certbot, verwaltet, automatisch, grund", [
    ("dns01", "ionos", False, False, True, ""),                        # Windows mit IONOS
    ("dns01", "", True, True, False, "DNS-01 von Hand"),               # nicht grün, solange Handarbeit nötig ist
    ("http01", "", False, False, False, "HTTP-01 ohne certbot (Windows)"),
    ("http01", "", True, True, True, ""),
    ("http01", "", True, False, False, "das Zertifikat wurde nicht über HTTP-01 ausgestellt"),
])
def test_feste_faelle(welt, methode, provider, certbot, verwaltet, automatisch, grund):
    import erneuerung
    welt["einstellungen"].update({"LE_METHODE": methode, "DNS01_PROVIDER": provider, "LE_AUTO_RENEW": True})
    welt["certbot"], welt["verwaltet"] = certbot, verwaltet
    z = erneuerung.zustand()
    assert (z["automatisch"], z["grund"]) == (automatisch, grund), z
    art, text = erneuerung.anzeige(z)
    if automatisch:
        assert text == "Zertifikat aktiv, gültig bis 03.03.2027. Wird 14 Tage vor Ablauf automatisch erneuert; hier ist nichts zu tun."
    else:
        assert text.startswith(f"Zertifikat aktiv, gültig bis 03.03.2027. Erneuerung NICHT automatisch: {grund}. ")
        assert "bis 17.02.2027 von Hand erneuern." in text, text      # Frist = Ablauf − 14 Tage


def test_importiert_und_schalter_aus(welt):
    import erneuerung
    welt["einstellungen"].update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos", "LE_AUTO_RENEW": True})
    welt["st"] = _st(le=False)
    assert erneuerung.anzeige(erneuerung.zustand())[1].endswith(
        "Erneuerung NICHT automatisch: importiertes Zertifikat. Vor dem 03.03.2027 ein neues Zertifikat importieren.")
    welt["st"] = _st()
    welt["einstellungen"].update({"LE_AUTO_RENEW": False})
    assert "„Automatisch erneuern“ ist aus. Einschalten oder bis 17.02.2027 von Hand erneuern." \
        in erneuerung.anzeige(erneuerung.zustand())[1]


def test_letzter_versuch_fehlgeschlagen_macht_gelb(welt):
    import erneuerung
    welt["einstellungen"].update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos", "LE_AUTO_RENEW": True})
    assert welt["lauf"]() == "error"                                   # Fake-Provider scheitert
    z = erneuerung.zustand()
    art, text = erneuerung.anzeige(z)
    assert z["automatisch"] and art == "warn", (z, text)
    # Ohne Kürzel und ohne gedoppeltes „Erneuerung fehlgeschlagen“.
    assert "Letzte automatische Erneuerung fehlgeschlagen: " \
           "Fake: keine Verbindung. Wird täglich erneut versucht." in text, text
    assert text.count("fehlgeschlagen") == 1 and "ionos" not in text, text


def test_seiten_zeigen_die_entscheidung(client, monkeypatch):  # noqa: F811
    """Einstellungen → TLS und Einrichtung Schritt 2 zeigen den Text aus erneuerung.zustand."""
    import settings_store
    import tls_cert
    monkeypatch.setattr(tls_cert, "info", lambda: {**_st(), "selbstsigniert": False, "oeffentlich": True,
                                                    "aussteller_name": "Let's Encrypt"})
    settings_store.update({"PUBLIC_HOSTNAME": NAME, "LE_METHODE": "dns01", "DNS01_PROVIDER": "", "LE_AUTO_RENEW": True})
    _anmelden(client)
    soll = "Erneuerung NICHT automatisch: DNS-01 von Hand. DNS-Provider eintragen oder bis 17.02.2027 von Hand erneuern."
    for pfad in ("/einstellungen", "/einrichtung"):
        html = client.get(pfad).text
        assert soll in html, pfad
        assert "wird automatisch erneuert" not in html.lower(), pfad


def test_haken_kommt_mit_dem_provider_zurueck_und_gesperrt_wird_nicht_gespeichert():
    """Provider „keiner“ sperrt und leert den Haken; mit einem Provider (z. B. IONOS) muss er
    bedienbar werden UND den gespeicherten Wert zurückbekommen — sonst schriebe „Speichern“ „aus“."""
    quelle = (Path(__file__).resolve().parent.parent / "app/webui/templates/_letsencrypt.html").read_text(encoding="utf-8")
    assert "if (erneuerbar && haken.disabled) haken.checked = haken.dataset.gespeichert === '1';" in quelle
    assert "if (el && el.type === 'checkbox' && el.disabled) return;" in quelle
    assert 'data-gespeichert="{{ \'1\' if s.LE_AUTO_RENEW is not false else \'\' }}"' in quelle


# ── Ohne Zertifikat: ein Zustand, kein leeres Datum ─────────────────────────

import erneuerung  # noqa: E402
import pytest as _pytest


@_pytest.mark.parametrize("st", [{"vorhanden": False}, {"vorhanden": True, "fehler": "Datei nicht lesbar"}])
def test_ohne_zertifikat_steht_kein_aktiv_und_kein_leeres_datum(st):
    art, text = erneuerung.anzeige(erneuerung.zustand(st))
    assert art == "warn" and "Nichts zu erneuern" in text, text
    assert "aktiv" not in text and "gültig bis" not in text, text


def test_gegenprobe_mit_zertifikat_bleibt_der_alte_text():
    st = {"vorhanden": True, "not_after": "2027-03-01T00:00:00+00:00", "selbstsigniert": True}
    art, text = erneuerung.anzeige(erneuerung.zustand(st))
    assert "Zertifikat aktiv, gültig bis 01.03.2027." in text and "NICHT automatisch" in text, text
