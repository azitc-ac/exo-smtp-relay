"""Absender-Rechte bei „587 mit OAuth“: Testanmeldung je Adresse, fehlende Rechte mit kopierbarem Befehl, nichts wird gesetzt."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_backup import client, relay  # noqa: F401,E402
from test_oauth_rueckweg import speicher  # noqa: F401,E402
from test_oauth_versand import _Kanal  # noqa: E402


class _MitSender(_Kanal):
    verweigert: set = set()
    gemeldet: list = []

    def mail(self, sender, options=()):
        _MitSender.gemeldet.append(sender)
        if sender in _MitSender.verweigert:
            return 550, b"5.7.60 SendAsDenied; a@example.com not allowed to send as " + sender.encode()
        return 250, b"ok"

    def rset(self): return (250, b"ok")


@pytest.fixture
def kanal(monkeypatch):
    import smarthost
    _MitSender.verweigert = set()
    _MitSender.gemeldet = []
    monkeypatch.setattr(smarthost, "verbinden", lambda *a, **k: _MitSender())
    return _MitSender


def _app_flow(speicher, monkeypatch, tmp_path, erlaubt_user):
    import auth_cert
    import oauth_rueckweg
    s = speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "clientcredentials", "CLIENT_ID": "app-1", "TENANT_ID": "t-1",
                  "APP_SP_ID": "sp-objekt-1"})
    pfx = tmp_path / "auth.pfx"
    pfx.write_bytes(b"x")
    monkeypatch.setattr(auth_cert, "PFX_PATH", pfx)
    monkeypatch.setattr(auth_cert, "_laden", lambda: (type("K", (), {"private_bytes": lambda self, *a, **k: b"PEM"})(),
                                                      type("C", (), {"fingerprint": lambda self, h: b"\x01"})()))
    monkeypatch.setattr(oauth_rueckweg, "token_app", lambda *a: oauth_rueckweg.Token("TOK", 1e12))
    _Kanal.erlaubt = tuple(f"user={u}\x01auth=Bearer TOK\x01\x01" for u in erlaubt_user)
    return s


def test_app_anmeldung_je_absender_ok_und_fehlend_mit_befehl(speicher, monkeypatch, kanal, tmp_path):
    import oauth_absender
    _app_flow(speicher, monkeypatch, tmp_path, ["ok@example.com"])
    erg = oauth_absender.pruefen(["ok@example.com", "fehlt@example.com"])
    assert [e["ok"] for e in erg["ergebnisse"]] == [True, False] and erg["fehlend"] == 1
    fehl = erg["ergebnisse"][1]
    assert fehl["befehl"] == "Add-MailboxPermission -Identity 'fehlt@example.com' -User 'sp-objekt-1' -AccessRights FullAccess"
    assert "Postfach" in fehl["text"] or "Benutzer" in fehl["text"] or "Token" in fehl["text"]
    assert erg["dienstprinzipal"].startswith("New-ServicePrincipal -AppId 'app-1' -ObjectId 'sp-objekt-1'")


def test_benutzer_anmeldung_prueft_senden_als_ueber_mail_from(speicher, monkeypatch, kanal):
    import oauth_absender
    import oauth_rueckweg
    speicher({"EXO_SUBMIT_MODE": "oauth", "OAUTH_FLOW": "authcode", "OAUTH_CLIENT_ID": "app-1",
              "OAUTH_USER": "admin@example.com"})
    monkeypatch.setattr(oauth_rueckweg, "token_delegiert",
                        lambda c, t: oauth_rueckweg.Token("TOK", 1e12, "admin@example.com"))
    _Kanal.erlaubt = ("user=admin@example.com\x01auth=Bearer TOK\x01\x01",)
    kanal.verweigert = {"gesperrt@example.com"}
    erg = oauth_absender.pruefen(["frei@example.com", "gesperrt@example.com"])
    assert kanal.gemeldet == ["frei@example.com", "gesperrt@example.com"], "MAIL FROM je Absender, ohne Nachricht"
    assert erg["ergebnisse"][0]["ok"] and not erg["ergebnisse"][1]["ok"]
    assert erg["ergebnisse"][1]["befehl"] == ("Add-RecipientPermission -Identity 'gesperrt@example.com' "
                                              "-Trustee 'admin@example.com' -AccessRights SendAs")
    assert "Senden als" in erg["ergebnisse"][1]["text"] and erg["dienstprinzipal"] == ""


def test_adresse_mit_anfuehrungszeichen_kommt_nie_in_einen_befehl(speicher):
    import oauth_absender
    speicher({"EXO_SUBMIT_MODE": "oauth"})
    for boese in ("x'; Remove-Mailbox -Identity 'y@example.com", "a b@example.com", "a@example.com'$(1)", ""):
        assert oauth_absender.befehl("clientcredentials", boese) == ""
        assert oauth_absender.pruefen_einen(boese)["text"] == "Das ist keine gültige Absenderadresse."


def test_zu_pruefende_mischt_protokoll_und_eintraege_ohne_doppelte(speicher, monkeypatch):
    import mail_audit
    import oauth_absender
    speicher({})
    monkeypatch.setattr(mail_audit, "absender_seit", lambda tage=30: ["a@example.com", "", "B@example.com"])
    assert oauth_absender.zu_pruefende(["b@example.com", "c@example.com"]) == ["a@example.com", "B@example.com", "c@example.com"]


def test_absender_seit_liest_nur_das_protokoll_der_letzten_tage(relay):
    import mail_audit
    mail_audit.init_db()
    mail_audit.log_event(sender="neu@example.com", recipients=["x@example.com"], subject="s", message_id="<1@x>",
                         action="relay", quelle="10.0.0.1")
    mail_audit.log_event(sender="", recipients=["x@example.com"], subject="s", message_id="<2@x>",
                         action="relay", quelle="10.0.0.1")
    seit = mail_audit.absender_seit(30)
    assert "neu@example.com" in seit and "" not in seit and len(seit) == len(set(seit))


def test_route_ohne_bekannte_absender_sagt_was_zu_tun_ist(client, monkeypatch):
    import mail_audit
    monkeypatch.setattr(mail_audit, "absender_seit", lambda tage=30: [])
    r = client.post("/api/oauth/absender", json={"zusaetzlich": []})
    assert r.status_code == 400 and "Adressen unten eintragen" in r.json()["error"]


def test_route_speichert_die_zusaetzlichen_und_liefert_die_liste(client, monkeypatch):
    import mail_audit
    import oauth_absender
    import settings_store
    monkeypatch.setattr(mail_audit, "absender_seit", lambda tage=30: ["alt@example.com"])
    monkeypatch.setattr(oauth_absender, "pruefen", lambda adressen, flow=None: {"ergebnisse": [
        {"absender": a, "ok": True, "text": "", "befehl": ""} for a in adressen], "fehlend": 0, "flow": "authcode",
        "dienstprinzipal": ""})
    r = client.post("/api/oauth/absender", json={"zusaetzlich": ["neu@example.com"]}).json()
    assert r["ok"] and [e["absender"] for e in r["ergebnisse"]] == ["alt@example.com", "neu@example.com"]
    assert settings_store.get("OAUTH_ABSENDER") == ["neu@example.com"]


def test_browser_zeigt_fehlende_rechte_mit_befehl_am_ort(client, monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    import mail_audit
    import oauth_absender
    monkeypatch.setattr(mail_audit, "absender_seit", lambda tage=30: ["fehlt@example.com"])
    monkeypatch.setattr(oauth_absender, "pruefen", lambda adressen, flow=None: {"ergebnisse": [
        {"absender": "fehlt@example.com", "ok": False, "text": "Dem Konto fehlt das Recht „Senden als“.",
         "befehl": "Add-RecipientPermission -Identity 'fehlt@example.com' -Trustee 'a@example.com' -AccessRights SendAs"}],
        "fehlend": 1, "flow": "authcode", "dienstprinzipal": ""})

    def weiter(route):
        req = route.request
        pfad = req.url.replace("https://testserver", "")
        r = client.post(pfad, content=req.post_data, headers={"content-type": "application/json"}) \
            if req.method == "POST" else client.get(pfad)
        route.fulfill(status=r.status_code, body=r.content, headers={"content-type": r.headers.get("content-type", "text/html")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"Chromium fehlt: {exc}")
        seite = b.new_page(viewport={"width": 1200, "height": 1000})
        seite.route("https://testserver/**", weiter)
        seite.goto("https://testserver/einstellungen")
        seite.click("[data-reiter='exo']")
        seite.check("#modus-oauth")
        seite.select_option("#OAUTH_FLOW", "authcode")
        seite.click("#oauth-absender-btn")
        seite.wait_for_selector("#oauth-absender-liste table")
        liste = seite.inner_text("#oauth-absender-liste")
        meldung = seite.inner_text("#oauth-result")
        b.close()
    assert "fehlt@example.com" in liste and "Senden als" in liste and "Add-RecipientPermission" in liste
    assert "1 von 1 Adressen mit fehlendem Recht" in meldung
