"""Rückweg auf Port 587 mit Basic Authentication: Warnung vor der Abschaltung durch Microsoft und ein
verständlicher Text bei abgelehnter Anmeldung (535)."""
import smtplib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_oauth_rueckweg import _seiten, speicher  # noqa: F401,E402

KONTO = {"EXO_SUBMIT_MODE": "submit", "SUBMIT_USER": "relay@example.com", "SUBMIT_PASSWORD": "geheim-wert"}


class _Falsch:
    """Server, der die Anmeldung mit 535 ablehnt."""
    def __init__(self, *a, **k): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def ehlo(self): return (250, b"ok")
    def starttls(self, **k): return (220, b"ok")
    def login(self, u, p): raise smtplib.SMTPAuthenticationError(535, b"5.7.139 Authentication unsuccessful, basic authentication is disabled")


def test_hinweis_in_der_karte_und_im_dashboard_bei_basic(speicher):
    s = speicher(KONTO)
    seite, dashboard = _seiten(s)
    assert 'id="basic-hinweis" class="alert warn"' in seite
    assert "Ende Dezember 2026" in seite and "Smarthost (Port 25)" in seite
    assert dashboard["rueckweg"]["basic"] is True


def test_kein_basic_kein_dashboard_flag(speicher):
    s = speicher({"EXO_SUBMIT_MODE": "smarthost", "EXO_SMARTHOST": "contoso.mail.protection.outlook.com"})
    _, dashboard = _seiten(s)
    assert dashboard["rueckweg"]["basic"] is False


def test_dashboard_vorlage_zeigt_den_hinweis_bei_basic():
    quelle = (Path(__file__).resolve().parent.parent / "app/webui/templates/dashboard.html").read_text(encoding="utf-8")
    assert "r.rueckweg.basic" in quelle and "587 mit Basic Authentication" in quelle


def test_abgelehnte_anmeldung_beim_test_sagt_klartext(speicher, monkeypatch):
    import smarthost
    speicher(KONTO)
    monkeypatch.setattr(smarthost, "verbinden", lambda *a, **k: _Falsch())
    r = smarthost.verbindungstest()
    assert r["ok"] is False
    assert "abgelehnt (535)" in r["text"] and "Smarthost (Port 25)" in r["text"]
    assert "geheim-wert" not in r["text"], "das Kennwort darf nie im Text stehen"


def test_abgelehnte_anmeldung_beim_versand_sagt_klartext(speicher, monkeypatch):
    import smarthost
    speicher(KONTO)
    monkeypatch.setattr(smarthost, "verbinden", lambda *a, **k: _Falsch())
    with pytest.raises(RuntimeError) as e:
        smarthost._send_submit("a@example.com", ["b@example.com"], b"x")
    assert "abgelehnt (535)" in str(e.value) and "Smarthost (Port 25)" in str(e.value)
