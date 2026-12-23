"""Azure DNS einrichten, wenn die Zone in einem anderen Tenant liegt als das Konto des Admins.

Geprüft gegen einen nachgebauten Microsoft-Dienst mit zwei Tenants.
"""
import base64
import json
import urllib.parse

import httpx
import pytest

from test_oberflaeche import _anmelden as _einloggen, client  # noqa: F401  (Fixture)

HEIMAT = "aaaaaaaa-0000-0000-0000-000000000001"
FREMD = "bbbbbbbb-0000-0000-0000-000000000002"
DOMAENE = "zonen.example"
ZONE = {"id": "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/dnszones/firma.example",
        "name": "firma.example", "resourceGroup": "rg", "subscriptionId": "s"}
ANDERE = {**ZONE, "id": ZONE["id"].replace("firma.example", "beispiel.example"), "name": "beispiel.example"}


def _jwt(tid: str) -> str:
    def b(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{b({'alg': 'none'})}.{b({'tid': tid})}.x"


class Microsoft:
    """„organizations“ führt immer in den Heimat-Tenant; die Zone sieht nur ein Zugang im anderen."""

    def __init__(self):
        self.pfade, self.tenants_status, self.fehler, self.heimat_zonen = [], 200, "", []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.pfade.append(req.url.path)
        if req.url.host == "login.microsoftonline.com":
            if self.fehler:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": self.fehler})
            ziel = req.url.path.split("/")[1]
            tid = HEIMAT if ziel in ("organizations", HEIMAT) else FREMD
            return httpx.Response(200, json={"access_token": _jwt(tid), "refresh_token": "r"})
        if req.url.path == "/tenants":
            if self.tenants_status != 200:
                return httpx.Response(self.tenants_status, json={"error": {"code": "x"}})
            if "seite" not in req.url.params:
                return httpx.Response(200, json={
                    "value": [{"tenantId": HEIMAT, "displayName": "Heimat", "defaultDomain": "heimat.example"}],
                    "nextLink": "https://management.azure.com/tenants?api-version=2022-12-01&seite=2"})
            return httpx.Response(200, json={"value": [{"tenantId": FREMD, "displayName": "Zonen GmbH",
                                                        "defaultDomain": DOMAENE}, {"displayName": "ohne Kennung"}]})
        if req.url.path.endswith("/Microsoft.ResourceGraph/resources"):
            fremd = req.headers["Authorization"].endswith(_jwt(FREMD))
            return httpx.Response(200, json={"data": [ANDERE, ZONE] if fremd else self.heimat_zonen})
        return httpx.Response(404, json={})


@pytest.fixture
def ms(monkeypatch):
    import azure_dns_app
    m = Microsoft()
    monkeypatch.setattr(azure_dns_app, "_verbindung", lambda c=None: c or httpx.Client(transport=httpx.MockTransport(m)))
    monkeypatch.setattr(azure_dns_app, "hostname", lambda: "gw.firma.example")
    monkeypatch.setattr(azure_dns_app, "_sitzungen", {})
    monkeypatch.setattr(azure_dns_app, "_vorgaenge", {})
    return m


def _anmelden(tenant: str = "") -> tuple[dict, int]:
    import azure_dns_app
    url = azure_dns_app.anmeldung_starten(tenant=tenant)
    state = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]
    return azure_dns_app.rueckadresse_einloesen(f"http://localhost/?code=C&state={state}")


def test_ohne_angabe_heimat_tenant_und_die_uebrigen_zur_auswahl(ms):
    import azure_dns_app
    antwort, status = _anmelden()
    assert status == 404 and not antwort["ok"] and HEIMAT in antwort["meldung"] and "anderen Tenant" in antwort["meldung"]
    assert antwort["andere_tenants"] == [{"id": FREMD, "name": "Zonen GmbH", "domaene": DOMAENE}]
    assert azure_dns_app._vorgaenge == {}, "der Zugang der vergeblichen Anmeldung bleibt nicht liegen"


@pytest.mark.parametrize("angabe", [FREMD, FREMD.upper(), DOMAENE, f"  {DOMAENE} "])
def test_mit_tenant_der_zone(ms, angabe):
    import azure_dns_app
    antwort, status = _anmelden(angabe)
    assert status == 200 and antwort["ok"] and antwort["tenant"] == FREMD and antwort["vorschlag"] == ZONE["id"]
    # Anmelden UND Einlösen im angegebenen Tenant; der Graph-Zugang danach im Tenant aus der Antwort.
    ziel = angabe.strip().lower()
    assert [p.split("/")[1] for p in ms.pfade if "/oauth2/" in p] == [ziel, FREMD]
    assert "/tenants" not in ms.pfade and antwort["andere_tenants"] == []
    assert azure_dns_app._vorgaenge[antwort["vorgang"]]["tenant"] == FREMD      # dort entsteht die App


def test_fremde_zonen_im_heimat_tenant_nennen_trotzdem_die_uebrigen_tenants(ms):
    ms.heimat_zonen = [ANDERE]
    antwort, status = _anmelden()
    assert status == 200 and antwort["vorschlag"] == "" and [t["id"] for t in antwort["andere_tenants"]] == [FREMD]


def test_tenantliste_nicht_lesbar_ist_kein_fehler(ms):
    ms.tenants_status = 403
    antwort, status = _anmelden()
    assert status == 404 and antwort["andere_tenants"] == [] and "anderen Tenant" in antwort["meldung"]


@pytest.mark.parametrize("angabe", ["../x", "firma", "a b.example", "x.example/oauth2", "x.example?y=1", "common",
                                    "organizations", "-a.example", "https://x.example", "x.example\nHost: y"])
def test_ungueltige_angabe_kommt_nicht_in_die_adresse(ms, angabe):
    import azure_dns_app
    with pytest.raises(azure_dns_app.TenantUngueltig):
        azure_dns_app.anmeldung_starten(tenant=angabe)
    assert azure_dns_app._sitzungen == {}


@pytest.mark.parametrize("code, wort", [("AADSTS65001", "Zustimmung"), ("AADSTS90094", "Administrator"),
                                        ("AADSTS65004", "abgelehnt"), ("AADSTS50020", "Gast"), ("AADSTS90072", "Gast"),
                                        ("AADSTS90002", "gibt es nicht"), ("AADSTS53003", "bedingten Zugriff")])
def test_fehler_der_ersten_zustimmung_verstaendlich(ms, code, wort):
    import azure_dns_app
    from dns_provider.azure_einrichtung import EinrichtungFehler
    ms.fehler = f"{code}: Original text.\r\nTrace ID: 1"
    with pytest.raises(EinrichtungFehler) as e:
        _anmelden(FREMD)
    assert wort in str(e.value) and code in e.value.details
    # Derselbe Fehler kommt auch schon mit der Rückadresse, wenn das Fenster ihn meldet.
    q = urllib.parse.urlencode({"error": "consent_required", "error_description": ms.fehler})
    antwort, status = azure_dns_app.rueckadresse_einloesen("http://localhost/?" + q)
    assert status == 400 and wort in antwort["meldung"] and code in antwort["output"]


def test_unbekannter_fehler_bleibt_im_wortlaut(ms):
    from dns_provider.azure_einrichtung import EinrichtungFehler
    ms.fehler = "AADSTS99999: Something new."
    with pytest.raises(EinrichtungFehler, match="AADSTS99999: Something new"):
        _anmelden(FREMD)


# ── Oberfläche und Routen des Relays ──────────────────────────────────────────

@pytest.fixture
def angemeldet(ms, client):  # noqa: F811
    _einloggen(client)
    return client


def test_seite_zeigt_das_tenant_feld_als_preview(angemeldet):
    from preview_marke import HINWEIS
    html = angemeldet.get("/einstellungen").text
    box = html[html.index('id="azure-tenant-box"'):]
    kopf, rumpf = box[:box.index("</details>")].split("</summary>")
    assert "preview-marke" in kopf and HINWEIS in rumpf and 'id="azure-tenant"' in rumpf


def test_anmeldung_im_angegebenen_tenant(angemeldet):
    r = angemeldet.get("/api/tls/azure/anmelden", params={"tenant": FREMD})
    assert r.status_code == 200 and f"/{FREMD}/" in r.json()["auth_url"]
    # Ohne Angabe im Heimat-Tenant; Unbrauchbares wird abgelehnt, bevor eine Adresse entsteht.
    r = angemeldet.get("/api/tls/azure/anmelden", params={"tenant": ""})
    assert r.status_code == 200 and "/organizations/" in r.json()["auth_url"]
    r = angemeldet.get("/api/tls/azure/anmelden", params={"tenant": "kein tenant/../x"})
    assert r.status_code == 400 and "auth_url" not in r.json()


@pytest.mark.parametrize("zonen, status", [([], 404), ([ANDERE], 200)])
def test_keine_passende_zone_verweist_auf_andere_tenants(angemeldet, ms, zonen, status):  # noqa: F811
    ms.heimat_zonen = zonen
    url = angemeldet.get("/api/tls/azure/anmelden").json()["auth_url"]
    state = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]
    r = angemeldet.post("/api/tls/azure/einloesen", json={"url": f"http://localhost/?code=C&state={state}"},
                        headers={"Origin": "http://testserver"})
    d = r.json()
    assert r.status_code == status and "andere_tenants" in d, d
    if status == 404:
        assert HEIMAT in d["error"] and "gib ihn unten an" in d["error"]
