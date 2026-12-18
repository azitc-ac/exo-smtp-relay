"""OAuth-Kern des Rückwegs: XOAUTH2-Zeichenfolge, App-Token, Fehlertexte, Aufräumen eines früheren Benutzer-Tokens."""
import base64
import json
import logging
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))


@pytest.fixture
def oauth(monkeypatch, tmp_path):
    import config
    import geheimspeicher
    import oauth_rueckweg
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    alt = geheimspeicher.backend_setzen(geheimspeicher.SchluesseldateiBackend())
    oauth_rueckweg._cache.clear()
    yield oauth_rueckweg
    geheimspeicher.backend_setzen(alt)


def _fake(monkeypatch, oauth, antworten):
    """Ersetzt die HTTP-Nahtstelle: `antworten` ist eine Liste; jeder Aufruf nimmt die nächste. Merkt sich die Aufrufe."""
    aufrufe = []

    def post(url, daten):
        aufrufe.append((url, dict(daten)))
        return antworten.pop(0)
    monkeypatch.setattr(oauth, "_post", post)
    return aufrufe


def test_xoauth2_zeichenfolge(oauth):
    assert oauth.xoauth2("a@example.com", "TOK") == "user=a@example.com\x01auth=Bearer TOK\x01\x01"


@pytest.mark.parametrize("antwort,erwartet", [
    ({"error": "invalid_client", "error_description": "AADSTS7000218: client_assertion"}, "Öffentliche Clientflows"),
    ({"error": "invalid_request", "error_description": "AADSTS50011: redirect uri"}, "Umleitungs-URI"),
    ({"error": "invalid_grant", "error_description": "AADSTS65001: consent"}, "Zustimmung"),
    ({"error": "unauthorized_client", "error_description": "AADSTS700016: not found"}, "App-ID"),
])
def test_fehlertexte_der_token_antwort(oauth, antwort, erwartet):
    assert erwartet in oauth.aadsts_text(antwort)


@pytest.mark.parametrize("code,text,erwartet", [
    (535, "5.7.139 Authentication unsuccessful, SmtpClientAuthentication is disabled", "Set-CASMailbox"),
    (535, "5.7.3 Authentication unsuccessful", "bis zu einer Stunde"),
    (550, "5.7.60 SendAsDenied", "Senden als"),
])
def test_smtp_fehlertexte(oauth, code, text, erwartet):
    assert erwartet in oauth.smtp_text(code, text)


def test_es_gibt_keine_anmeldung_als_benutzer_mehr(oauth):
    for name in ("pkce_start", "pkce_abschliessen", "device_start", "device_abfragen", "token_delegiert", "vergessen"):
        assert not hasattr(oauth, name), name


def test_ein_frueheres_benutzer_token_wird_beim_start_entfernt(oauth, caplog):
    import geheimspeicher
    geheimspeicher.schreiben(oauth.REFRESH_NAME, "R-ALT")
    with caplog.at_level(logging.WARNING):
        assert oauth.benutzeranmeldung_aufgeben() is True
    assert geheimspeicher.lesen(oauth.REFRESH_NAME) in (None, "")
    assert "R-ALT" not in caplog.text and "App-Anmeldung" in caplog.text
    assert oauth.benutzeranmeldung_aufgeben() is False, "nichts mehr da"


def test_app_token_nutzt_scope_default_und_zertifikat(oauth, monkeypatch):
    import types
    gesehen = {}

    class FakeApp:
        def __init__(self, client_id, authority, client_credential):
            gesehen.update(client_id=client_id, authority=authority, cred=client_credential)

        def acquire_token_for_client(self, scopes):
            gesehen["scopes"] = scopes
            return {"access_token": "APP", "expires_in": 3600}
    monkeypatch.setitem(sys.modules, "msal", types.SimpleNamespace(ConfidentialClientApplication=FakeApp))
    t = oauth.token_app("app-1", "t-1", {"private_key": "PEM", "thumbprint": "ABCD"})
    assert t.zugang == "APP" and gesehen["scopes"] == [oauth.SCOPE_APP]
    assert gesehen["cred"] == {"private_key": "PEM", "thumbprint": "ABCD"}
    oauth._cache.clear()
    oauth.token_app("app-1", "t-1", "das-secret")
    assert gesehen["cred"] == "das-secret", "ein Secret geht als Text an msal"
