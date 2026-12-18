"""OAuth-Kern des Rückwegs: XOAUTH2-Zeichenfolge, Flows gegen einen Fake-Token-Endpunkt, Fehlertexte, Refresh-Rotation,
Geheimhaltung des Refresh-Tokens."""
import base64
import json
import logging
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))


def _jwt(**felder):
    teil = base64.urlsafe_b64encode(json.dumps(felder).encode()).rstrip(b"=").decode()
    return f"kopf.{teil}.sig"


@pytest.fixture
def oauth(monkeypatch, tmp_path):
    import config
    import geheimspeicher
    import oauth_rueckweg
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    alt = geheimspeicher.backend_setzen(geheimspeicher.SchluesseldateiBackend())
    oauth_rueckweg._cache.clear()
    oauth_rueckweg._sitzungen.clear()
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


def test_pkce_ablauf_speichert_nur_in_der_geheimablage(oauth, monkeypatch, tmp_path):
    import geheimspeicher
    state, url = oauth.pkce_start("app-1", "contoso.onmicrosoft.com", "https://relay.example.com/oauth/rueckleitung")
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["scope"] == [oauth.SCOPE_DELEGIERT]
    assert q["redirect_uri"] == ["https://relay.example.com/oauth/rueckleitung"] and q["state"] == [state]
    aufrufe = _fake(monkeypatch, oauth, [{"access_token": _jwt(upn="admin@example.com"), "expires_in": 3600,
                                          "refresh_token": "REFRESH-GEHEIM-1"}])
    t = oauth.pkce_abschliessen(state, "CODE")
    assert t.benutzer == "admin@example.com" and t.gueltig()
    daten = aufrufe[0][1]
    assert daten["code"] == "CODE" and daten["code_verifier"] and daten["grant_type"] == "authorization_code"
    assert geheimspeicher.lesen(oauth.REFRESH_NAME) == "REFRESH-GEHEIM-1"
    for datei in tmp_path.rglob("*"):
        if datei.is_file():
            assert b"REFRESH-GEHEIM-1" not in datei.read_bytes(), datei.name


def test_pkce_unbekannter_state_ist_ein_klarer_fehler(oauth):
    with pytest.raises(oauth.OAuthFehler, match="abgelaufen"):
        oauth.pkce_abschliessen("fremd", "CODE")


def test_refresh_rotiert_und_zugang_wird_zwischengespeichert(oauth, monkeypatch):
    import geheimspeicher
    geheimspeicher.schreiben(oauth.REFRESH_NAME, "R1")
    aufrufe = _fake(monkeypatch, oauth, [{"access_token": _jwt(upn="u@example.com"), "expires_in": 3600,
                                          "refresh_token": "R2"}])
    t1 = oauth.token_delegiert("app-1", "organizations")
    t2 = oauth.token_delegiert("app-1", "organizations")
    assert t1 is t2 and len(aufrufe) == 1, "zweiter Aufruf kommt aus dem Zwischenspeicher"
    assert aufrufe[0][1]["grant_type"] == "refresh_token" and aufrufe[0][1]["refresh_token"] == "R1"
    assert geheimspeicher.lesen(oauth.REFRESH_NAME) == "R2", "Refresh-Token wird bei jedem Tausch ersetzt"


def test_abgelaufener_zugang_holt_neu(oauth, monkeypatch):
    import geheimspeicher
    geheimspeicher.schreiben(oauth.REFRESH_NAME, "R1")
    aufrufe = _fake(monkeypatch, oauth, [
        {"access_token": _jwt(upn="u@example.com"), "expires_in": 60, "refresh_token": "R2"},
        {"access_token": _jwt(upn="u@example.com"), "expires_in": 3600, "refresh_token": "R3"}])
    oauth.token_delegiert("app-1", "organizations")
    oauth.token_delegiert("app-1", "organizations")          # expires_in 60 → schon „fast abgelaufen“
    assert len(aufrufe) == 2 and aufrufe[1][1]["refresh_token"] == "R2"


def test_ohne_gespeicherte_anmeldung_klare_aufgabe(oauth):
    with pytest.raises(oauth.OAuthFehler, match="noch keine Anmeldung"):
        oauth.token_delegiert("app-1", "organizations")


def test_widerrufenes_refresh_token_sagt_neu_anmelden(oauth, monkeypatch):
    import geheimspeicher
    geheimspeicher.schreiben(oauth.REFRESH_NAME, "R1")
    _fake(monkeypatch, oauth, [{"error": "invalid_grant", "error_description": "AADSTS70000: expired"}])
    with pytest.raises(oauth.OAuthFehler, match="neu anmelden"):
        oauth.token_delegiert("app-1", "organizations")


def test_devicecode_wartet_dann_ok(oauth, monkeypatch):
    import geheimspeicher
    _fake(monkeypatch, oauth, [
        {"device_code": "DC", "user_code": "ABCD-1234", "verification_uri": "https://microsoft.com/devicelogin",
         "interval": 5, "expires_in": 900},
        {"error": "authorization_pending"},
        {"access_token": _jwt(upn="u@example.com"), "expires_in": 3600, "refresh_token": "RD"}])
    start = oauth.device_start("app-1", "organizations")
    assert start["user_code"] == "ABCD-1234" and start["device_code"] == "DC"
    assert oauth.device_abfragen("app-1", "organizations", "DC")[0] == "wartet"
    assert oauth.device_abfragen("app-1", "organizations", "DC") == ("ok", "Angemeldet.")
    assert geheimspeicher.lesen(oauth.REFRESH_NAME) == "RD"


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


def test_geheimnis_im_protokoll_nie(oauth, monkeypatch, caplog):
    import geheimspeicher
    geheimspeicher.schreiben(oauth.REFRESH_NAME, "R-GEHEIM")
    _fake(monkeypatch, oauth, [{"access_token": _jwt(upn="u@example.com"), "expires_in": 3600,
                                "refresh_token": "R-GEHEIM-NEU"}])
    with caplog.at_level(logging.DEBUG):
        oauth.token_delegiert("app-1", "organizations")
    assert "R-GEHEIM" not in caplog.text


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
