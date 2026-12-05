"""smtp_acl (Relay-Fassung): Netze der Geräte als Vorfilter, im Zweifel verweigern.

Jede Prüfung hier muss rot werden, wenn das Verhalten
auf „alles durch“ zurückgebaut wird."""
import asyncio
import types

import pytest

import settings_store
import smtp_acl


@pytest.fixture
def werte(monkeypatch):
    w = {"SMTP_QUELL_NETZE": [], "SMTP_QUELL_NETZE_VORBELEGT": False, "SMTP_RELAY_LERN_NETZE": []}
    monkeypatch.setattr(settings_store, "get", lambda k, *a, **kw: w.get(k))
    monkeypatch.setattr(settings_store, "update", lambda d: w.update(d))
    import testmail
    monkeypatch.setattr(testmail, "eigene_quellen", lambda: {"10.0.0.5"})
    return w


def test_leere_liste_niemand(werte):
    assert smtp_acl.erlaubt("192.168.1.20") is False


def test_im_netz_erlaubt_ausserhalb_nicht(werte):
    werte["SMTP_QUELL_NETZE"] = ["192.168.1.0/24"]
    assert smtp_acl.erlaubt("192.168.1.20") is True
    assert smtp_acl.erlaubt("192.168.2.20") is False
    assert smtp_acl.erlaubt("203.0.113.9") is False


def test_unlesbare_adresse_im_zweifel_nein(werte):
    werte["SMTP_QUELL_NETZE"] = ["0.0.0.0/0"]
    assert smtp_acl.erlaubt("") is False and smtp_acl.erlaubt("kaputt") is False


def test_rueckschleife_und_eigene_adressen_immer(werte):
    assert smtp_acl.erlaubt("127.0.0.1") and smtp_acl.erlaubt("::1") and smtp_acl.erlaubt("10.0.0.5")


def test_normalisieren():
    assert smtp_acl.normalisieren("192.168.1.7/24, 10.0.0.1") == ["192.168.1.0/24", "10.0.0.1/32"]
    with pytest.raises(ValueError, match="10.99"):
        smtp_acl.normalisieren(["10.99"])


def test_vorbelegen_uebernimmt_bestand_einmalig(werte, monkeypatch):
    import relay_hosts
    from contextlib import contextmanager

    class _C:
        def execute(self, sql):
            return [("192.168.1.20",), ("2001:db8::7",)]

    @contextmanager
    def _conn():
        yield _C()
    monkeypatch.setattr(relay_hosts, "_conn", _conn)
    werte["SMTP_RELAY_LERN_NETZE"] = ["10.1.0.0/16", "172.16.16.10-172.16.16.13"]
    neu = smtp_acl.vorbelegen()
    assert neu == ["192.168.1.20/32", "2001:db8::7/128", "10.1.0.0/16",
                   "172.16.16.10/31", "172.16.16.12/31"]
    assert werte["SMTP_QUELL_NETZE_VORBELEGT"] is True
    werte["SMTP_QUELL_NETZE"] = []                     # Betreiber leert bewusst
    assert smtp_acl.vorbelegen() == [] and werte["SMTP_QUELL_NETZE"] == []


def test_vorbelegen_bei_datenbankfehler_nicht_als_erledigt_merken(werte, monkeypatch):
    import relay_hosts

    def _kaputt():
        raise OSError("Datenbank gesperrt")
    monkeypatch.setattr(relay_hosts, "_conn", _kaputt)
    assert smtp_acl.vorbelegen() == []
    assert werte["SMTP_QUELL_NETZE_VORBELEGT"] is False


def _rcpt(ip):
    from handler import RelayHandler
    session = types.SimpleNamespace(peer=(ip, 1234))
    envelope = types.SimpleNamespace(mail_from="a@firma.at", rcpt_tos=[], rcpt_options=[])
    return asyncio.run(RelayHandler().handle_RCPT(None, session, envelope, "b@example.org", [])), envelope


def test_handler_weist_fremdes_netz_vor_der_geraeteliste_ab(werte, monkeypatch):
    import relay_hosts
    import smtp_relay
    gemerkt = []
    monkeypatch.setattr(relay_hosts, "merke_abweisung", lambda *a, **k: gemerkt.append(a))
    monkeypatch.setattr(smtp_relay, "ist_relay_quelle", lambda ip: True)   # stünde sogar drin
    werte["SMTP_RELAY_ENABLED"] = True
    antwort, env = _rcpt("203.0.113.9")
    assert antwort.startswith("554") and "Netz" in antwort and env.rcpt_tos == []
    assert gemerkt == [], "Netz-Abweisungen gehören nicht in die Liste der Geräte"
    werte["SMTP_QUELL_NETZE"] = ["203.0.113.0/24"]
    antwort, env = _rcpt("203.0.113.9")
    assert antwort == "250 OK" and env.rcpt_tos == ["b@example.org"]


def test_einstellung_hat_feld_in_der_oberflaeche():
    import pathlib
    html = (pathlib.Path(__file__).resolve().parents[1] / "app" / "webui" / "templates"
            / "einstellungen.html").read_text(encoding="utf-8")
    assert 'id="quell-netze"' in html and "SMTP_QUELL_NETZE" in html


def _client(monkeypatch, werte, geraete):
    from fastapi.testclient import TestClient
    import relay_hosts
    from webui.app import app
    from webui.deps import _require_admin
    monkeypatch.setattr(relay_hosts, "host", lambda ip: geraete.get(ip))
    monkeypatch.setattr(relay_hosts, "speichern", lambda ip, **f: geraete.setdefault(ip, {"ip": ip}))
    monkeypatch.setattr(relay_hosts, "vergiss_abweisung", lambda ip: True)
    app.dependency_overrides[_require_admin] = lambda: "admin"
    return TestClient(app, base_url="https://testserver"), app, _require_admin


def test_neues_geraet_und_lernbereich_ergaenzen_die_netze(werte, monkeypatch):
    """Sonst liefe ein frisch freigegebenes Gerät am Vorfilter auf (frische Installation: leer)."""
    c, app, dep = _client(monkeypatch, werte, {})
    try:
        r = c.post("/api/relay/geraet", json={"ip": "192.168.5.7"}).json()
        assert r["netze_ergaenzt"] == ["192.168.5.7/32"] and smtp_acl.erlaubt("192.168.5.7")
        r = c.post("/api/relay/lernmodus", json={"start": True, "bereiche": ["10.20.0.0/16"]}).json()
        assert r["netze_ergaenzt"] == ["10.20.0.0/16"] and smtp_acl.erlaubt("10.20.3.4")
    finally:
        app.dependency_overrides.pop(dep, None)


def test_kommentar_eines_bestehenden_geraets_aendert_die_netze_nicht(werte, monkeypatch):
    c, app, dep = _client(monkeypatch, werte, {"192.168.5.7": {"ip": "192.168.5.7"}})
    try:
        r = c.post("/api/relay/geraet", json={"ip": "192.168.5.7", "kommentar": "Drucker"}).json()
        assert r["netze_ergaenzt"] == [] and werte["SMTP_QUELL_NETZE"] == []
    finally:
        app.dependency_overrides.pop(dep, None)
