"""Azure DNS selbst einrichten — Anmeldung, Routen, Oberfläche und Erneuerung im Relay
(app/azure_dns_app.py, app/webui/routen/azure_dns.py, _letsencrypt.html).

Ersetzt sind nur die Fremdsysteme (Token-Endpunkt, ARM, Resource Graph, Microsoft Graph) per
httpx.MockTransport. Schlüssel, Zertifikate und Besitznachweise laufen echt und werden mit dem
öffentlichen Schlüssel nachgeprüft.
"""
import base64
import datetime as dt
import json
import logging
import re
import urllib.parse

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from test_oberflaeche import _anmelden, client  # noqa: F401  (Fixture)

TID = "00000000-0000-0000-0000-00000000aaaa"
APP_ID = "11111111-1111-1111-1111-111111111111"
OBJ_ID = "22222222-2222-2222-2222-222222222222"
SP_ID = "33333333-3333-3333-3333-333333333333"
SUB = "44444444-4444-4444-4444-444444444444"
ALT_KEY_ID = "55555555-5555-5555-5555-555555555555"
NEU_KEY_ID = "66666666-6666-6666-6666-666666666666"
ZONE_ID = f"/subscriptions/{SUB}/resourceGroups/rg-dns/providers/Microsoft.Network/dnszones/example.com"
ANDERE_ID = f"/subscriptions/{SUB}/resourceGroups/rg-dns/providers/Microsoft.Network/dnszones/contoso.com"
GRAPH_TOKEN = "GRAPH-TOKEN-geheim"
REFRESH = "REFRESH-TOKEN-geheim"


def _b64(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()


ARM_TOKEN = f"{_b64({'alg': 'none'})}.{_b64({'tid': TID, 'aud': 'https://management.azure.com'})}.sig"


def _b64d(teil: str) -> bytes:
    return base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4))


def _jwt_pruefen(token: str, cert_der: bytes) -> dict:
    k, i, s = token.split(".")
    pub = x509.load_der_x509_certificate(cert_der).public_key()
    pub.verify(_b64d(s), f"{k}.{i}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return json.loads(_b64d(i))


class Microsoft:
    """Nachgebaute Antworten von Entra, ARM und Graph; merkt sich jede Anfrage."""

    def __init__(self):
        self.anfragen: list[httpx.Request] = []
        self.rolle_status = 201
        self.remove_status = 204
        self.app_vorhanden = False      # Namenssuche findet OBJ_ID
        self.app_name = ""              # displayName der App OBJ_ID (GET/PATCH /applications/{id})

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.anfragen.append(req)
        pfad, host = req.url.path, req.url.host
        if host == "login.microsoftonline.com":
            form = dict(httpx.QueryParams(req.content.decode()))
            if form["grant_type"] == "authorization_code":
                return httpx.Response(200, json={"access_token": ARM_TOKEN, "refresh_token": REFRESH,
                                                 "scope": form["scope"]})
            if form["grant_type"] == "refresh_token":
                return httpx.Response(200, json={"access_token": GRAPH_TOKEN})
            return httpx.Response(200, json={"access_token": "APP-TOKEN"})    # client_credentials
        if host == "management.azure.com" and pfad.endswith("/Microsoft.ResourceGraph/resources"):
            return httpx.Response(200, json={"data": [
                {"id": ANDERE_ID, "name": "contoso.com", "resourceGroup": "rg-dns", "subscriptionId": SUB},
                {"id": ZONE_ID, "name": "example.com", "resourceGroup": "rg-dns", "subscriptionId": SUB}]})
        if host == "management.azure.com" and "/roleAssignments/" in pfad:
            if self.rolle_status == 403:
                return httpx.Response(403, json={"error": {"code": "AuthorizationFailed", "message":
                                                           "The client does not have authorization to perform "
                                                           "action Microsoft.Authorization/roleAssignments/write"}})
            return httpx.Response(201, json={"id": pfad})
        if host == "graph.microsoft.com":
            if pfad == "/v1.0/applications" and req.method == "GET":
                return httpx.Response(200, json={"value": [{"id": OBJ_ID, "appId": APP_ID}]
                                                 if self.app_vorhanden else []})
            if pfad == f"/v1.0/applications/{OBJ_ID}" and req.method == "GET":
                return httpx.Response(200, json={"id": OBJ_ID, "appId": APP_ID, "displayName": self.app_name})
            if pfad == f"/v1.0/applications/{OBJ_ID}" and req.method == "PATCH":
                self.app_name = json.loads(req.content).get("displayName", self.app_name)
                return httpx.Response(204)
            if pfad == "/v1.0/applications" and req.method == "POST":
                return httpx.Response(201, json={"id": OBJ_ID, "appId": APP_ID,
                                                 "keyCredentials": [{"keyId": ALT_KEY_ID}]})
            if pfad == "/v1.0/servicePrincipals" and req.method == "GET":
                return httpx.Response(200, json={"value": []})
            if pfad == "/v1.0/servicePrincipals":
                return httpx.Response(201, json={"id": SP_ID})
            if pfad.endswith("/addKey"):
                return httpx.Response(200, json={"keyId": NEU_KEY_ID, "type": "AsymmetricX509Cert"})
            if pfad.endswith("/removeKey"):
                if self.remove_status == 401:
                    return httpx.Response(401, json={"error": {"code": "InvalidAuthenticationToken",
                                                               "message": "Access Token missing or malformed."}})
                return httpx.Response(self.remove_status)
        return httpx.Response(404, json={"error": {"code": "NichtNachgebaut", "message": str(req.url)}})

    def token_formulare(self) -> list[tuple[str, dict]]:
        return [(r.url.path, dict(httpx.QueryParams(r.content.decode())))
                for r in self.anfragen if r.url.host == "login.microsoftonline.com"]


@pytest.fixture
def ms(client, monkeypatch):  # noqa: F811
    """Microsoft-Attrappe hinter jedem httpx-Client des Moduls; Test der DNS-Verbindung gelingt."""
    import azure_dns_app
    import settings_store
    m = Microsoft()
    monkeypatch.setattr(azure_dns_app, "_verbindung",
                        lambda c=None: c or httpx.Client(transport=httpx.MockTransport(m)))
    monkeypatch.setattr(azure_dns_app, "_dns_test", lambda zone: (True, f"Verbunden — 1 Zone(n): {zone}"))
    monkeypatch.setattr(azure_dns_app, "_sitzungen", {})
    monkeypatch.setattr(azure_dns_app, "_vorgaenge", {})
    settings_store.update({"PUBLIC_HOSTNAME": "relay.example.com"})
    return m


def _state(auth_url: str) -> str:
    return urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)["state"][0]


def _angemeldet(ms) -> str:
    import azure_dns_app
    url = azure_dns_app.anmeldung_starten("http://localhost")
    return azure_dns_app.anmeldung_einloesen("CODE-1", _state(url))["vorgang"]


# ── Anmeldung ────────────────────────────────────────────────────────────────

def test_authorize_fragt_beide_ressourcen_an(ms):
    import azure_dns_app
    url = azure_dns_app.anmeldung_starten("http://localhost")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert url.startswith("https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize?")
    assert q["client_id"] == ["14d82eec-204b-4c2f-b7e8-296a70dab67e"]
    assert q["redirect_uri"] == ["http://localhost"] and q["code_challenge_method"] == ["S256"]
    assert q["scope"][0].split() == ["https://management.azure.com/user_impersonation",
                                     "https://graph.microsoft.com/Application.ReadWrite.All",
                                     "offline_access", "openid", "profile"]


def test_code_einloesen_nur_mit_arm_scope_graph_per_refresh_im_tenant_aus_tid(ms):
    import azure_dns_app
    vorgang = _angemeldet(ms)
    (pfad1, f1), (pfad2, f2) = ms.token_formulare()
    # Einlösen: NUR die ARM-Ressource (mehrere Ressourcen → AADSTS28000).
    assert pfad1 == "/organizations/oauth2/v2.0/token"
    assert f1["grant_type"] == "authorization_code" and f1["code"] == "CODE-1" and f1["code_verifier"]
    assert f1["scope"].split() == ["https://management.azure.com/user_impersonation", "offline_access"]
    assert "graph.microsoft.com" not in f1["scope"]
    # Graph: Refresh-Token derselben Client-ID im Tenant aus dem tid-Claim.
    assert pfad2 == f"/{TID}/oauth2/v2.0/token"
    assert f2["grant_type"] == "refresh_token" and f2["refresh_token"] == REFRESH
    assert f2["client_id"] == f1["client_id"] == "14d82eec-204b-4c2f-b7e8-296a70dab67e"
    assert f2["scope"].split() == ["https://graph.microsoft.com/Application.ReadWrite.All", "offline_access"]
    v = azure_dns_app._vorgaenge[vorgang]
    assert v["arm"] == ARM_TOKEN and v["graph"] == GRAPH_TOKEN and v["tenant"] == TID
    assert "refresh" not in json.dumps(v).lower(), "Refresh-Token wird nach dem einen Abruf verworfen"


def test_einloesen_ohne_sitzung_meldet_abgelaufen(ms):
    import azure_dns_app
    with pytest.raises(azure_dns_app.AnmeldungAbgelaufen):
        azure_dns_app.anmeldung_einloesen("CODE", "gibt-es-nicht")
    assert not ms.anfragen


# ── Einrichten ───────────────────────────────────────────────────────────────

ERWARTET = {"LE_METHODE", "DNS01_PROVIDER", "DNS01_AZURE_SUBSCRIPTION", "DNS01_AZURE_RESOURCE_GROUP",
            "DNS01_AZURE_ZONE", "DNS01_AZURE_TENANT", "DNS01_AZURE_CLIENT_ID", "DNS01_AZURE_AUTH",
            "DNS01_AZURE_ZERTIFIKAT", "DNS01_AZURE_CLIENT_SECRET",
            "AZURE_DNS_APP_OBJEKT_ID", "AZURE_DNS_APP_KEY_ID", "AZURE_DNS_APP_KEY_ALT", "AZURE_DNS_APP_LAUF"}


def test_einrichten_speichert_genau_die_erwarteten_felder(ms, monkeypatch):
    import azure_dns_app
    import settings_store
    from dns_provider.azure import pem_laden
    # LE_METHODE ausdrücklich anders: unter Windows ist dns01 schon voreingestellt.
    settings_store.update({"DNS01_AZURE_CLIENT_SECRET": "altes-geheimnis", "DNS01_AZURE_AUTH": "app",
                           "LE_METHODE": "http01"})
    vorgang = _angemeldet(ms)
    z = azure_dns_app.zonen(vorgang)
    assert z["vorschlag"] == ZONE_ID, "Vorschlag = die Zone, in der relay.example.com liegt"
    geschrieben = set()
    echt = settings_store.update
    monkeypatch.setattr(settings_store, "update", lambda patch: (geschrieben.update(patch), echt(patch))[1])
    vorher = settings_store.get_all()
    erg = azure_dns_app.einrichten(vorgang, ZONE_ID, warten=lambda s: None)
    nachher = settings_store.get_all()
    assert geschrieben == ERWARTET, (geschrieben - ERWARTET, ERWARTET - geschrieben)
    geaendert = {k for k in set(vorher) | set(nachher) if vorher.get(k) != nachher.get(k)}
    assert geaendert == ERWARTET - {"AZURE_DNS_APP_KEY_ALT"}, "KEY_ALT wird geleert, war schon leer"
    assert erg["ok"] and erg["app_id"] == APP_ID and erg["anzeigename"] == "EXO SMTP Relay (relay.example.com) - AzureDNS"
    assert nachher["LE_METHODE"] == "dns01" and nachher["DNS01_PROVIDER"] == "azure"
    assert (nachher["DNS01_AZURE_SUBSCRIPTION"], nachher["DNS01_AZURE_RESOURCE_GROUP"], nachher["DNS01_AZURE_ZONE"],
            nachher["DNS01_AZURE_TENANT"], nachher["DNS01_AZURE_CLIENT_ID"], nachher["DNS01_AZURE_AUTH"]) == \
        (SUB, "rg-dns", "example.com", TID, APP_ID, "zertifikat")
    assert nachher["DNS01_AZURE_CLIENT_SECRET"] == ""
    assert (nachher["AZURE_DNS_APP_OBJEKT_ID"], nachher["AZURE_DNS_APP_KEY_ID"]) == (OBJ_ID, ALT_KEY_ID)
    pem = nachher["DNS01_AZURE_ZERTIFIKAT"]
    key, der = pem_laden(pem)                     # Schlüssel + Zertifikat in EINEM PEM
    assert "DNS01_AZURE_ZERTIFIKAT" in settings_store.SECRET_KEYS, "wie client_secret: geschützt, nur maskiert"
    # Die App bekam genau dieses Zertifikat, und die Rolle nur auf die gewählte Zone.
    post = next(r for r in ms.anfragen if r.method == "POST" and r.url.path == "/v1.0/applications")
    kc = json.loads(post.content)["keyCredentials"][0]
    assert base64.b64decode(kc["key"]) == der and "passwordCredentials" not in json.loads(post.content)
    put = next(r for r in ms.anfragen if r.method == "PUT")
    assert put.url.path.startswith(ZONE_ID + "/providers/Microsoft.Authorization/roleAssignments/")
    rumpf = json.loads(put.content)["properties"]
    assert rumpf["roleDefinitionId"].endswith("/befefa01-2a29-4197-83a8-272ff33ce314")
    assert rumpf["principalId"] == SP_ID
    assert put.headers["Authorization"] == f"Bearer {ARM_TOKEN}"
    assert post.headers["Authorization"] == f"Bearer {GRAPH_TOKEN}"
    assert vorgang not in azure_dns_app._vorgaenge, "nach Erfolg sind die Tokens weg"


def test_einrichten_nur_mit_zone_aus_der_liste(ms):
    import azure_dns_app
    from dns_provider.azure_einrichtung import EinrichtungFehler
    vorgang = _angemeldet(ms)
    azure_dns_app.zonen(vorgang)
    fremd = f"/subscriptions/{SUB}/resourceGroups/rg-dns/providers/Microsoft.Network/dnszones/fremd.example.com"
    with pytest.raises(EinrichtungFehler, match="nicht in der Liste"):
        azure_dns_app.einrichten(vorgang, fremd, warten=lambda s: None)
    assert not any(r.url.host == "graph.microsoft.com" for r in ms.anfragen)


def test_test_wird_bis_zur_frist_wiederholt(ms, monkeypatch):
    import azure_dns_app
    antworten = iter([(False, "Azure DNS: Anmeldung abgelehnt (HTTP 401)"), (False, "noch nicht"),
                      (True, "Verbunden")])
    monkeypatch.setattr(azure_dns_app, "_dns_test", lambda zone: next(antworten))
    gewartet = []
    ok, text, versuche = azure_dns_app.testen_mit_wiederholung("example.com", frist=120,
                                                               warten=gewartet.append)
    assert (ok, text, versuche) == (True, "Verbunden", 3) and gewartet == [10, 10]


def _routen_ablauf(client, ms):  # noqa: F811
    _anmelden(client)
    d = client.get("/api/tls/azure/anmelden").json()
    assert d["ok"] and d["paste"] and d["redirect_uri"] == "http://localhost"
    r = client.post("/api/tls/azure/einloesen",
                    json={"url": f"http://localhost/?code=CODE-1&state={_state(d['auth_url'])}"})
    assert r.status_code == 200, r.text
    z = r.json()
    assert z["vorschlag"] == ZONE_ID and [x["name"] for x in z["zonen"]] == ["contoso.com", "example.com"]
    return z


def _einrichten_bis_ende(client, vorgang):  # noqa: F811
    """POST startet den Lauf im Hintergrund; danach den Stand abfragen, bis er nicht mehr läuft."""
    import time
    r = client.post("/api/tls/azure/einrichten", json={"vorgang": vorgang, "zone_id": ZONE_ID})
    assert r.status_code == 200 and r.json() == {"ok": True, "zustand": "laeuft"}, r.text
    for _ in range(200):
        s = client.get(f"/api/tls/azure/einrichten/stand?vorgang={vorgang}")
        if s.json().get("zustand") != "laeuft":
            return r, s
        time.sleep(0.05)
    raise AssertionError("Einrichtung läuft nach 10 s noch")


def test_pem_und_tokens_nie_im_html_nie_in_antworten_nie_im_protokoll(client, ms, caplog, monkeypatch):  # noqa: F811
    import azure_dns_app
    import settings_store
    monkeypatch.setattr(azure_dns_app, "TEST_ABSTAND_S", 0)
    caplog.set_level(logging.DEBUG)
    z = _routen_ablauf(client, ms)
    start, r = _einrichten_bis_ende(client, z["vorgang"])
    assert r.status_code == 200 and r.json()["ok"] and r.json()["zustand"] == "fertig", r.text
    pem = settings_store.get("DNS01_AZURE_ZERTIFIKAT")
    kern = [z for z in pem.splitlines() if z and not z.startswith("-----")]
    assert len(kern) > 20
    texte = {"Antwort einloesen": json.dumps(z), "Antwort einrichten": start.text + r.text, "Protokoll": caplog.text,
             "Einstellungen": client.get("/einstellungen").text, "Einrichtung": client.get("/einrichtung").text,
             "Status": client.get("/api/tls/erneuerung").text}
    for wo, text in texte.items():
        assert "PRIVATE KEY" not in text and "BEGIN CERTIFICATE" not in text, wo
        for zeile in kern:
            assert zeile not in text, f"{wo}: Teil des PEM"
        for geheim in (ARM_TOKEN, GRAPH_TOKEN, REFRESH, "CODE-1"):
            assert geheim not in text, f"{wo}: {geheim}"
    assert "Rolle nur auf der Zone example.com" in caplog.text or "Azure DNS durch" in caplog.text


def test_403_bei_der_rolle_ergibt_verstaendlichen_satz_rohausgabe_getrennt(client, ms):  # noqa: F811
    import settings_store
    ms.rolle_status = 403
    z = _routen_ablauf(client, ms)
    _, r = _einrichten_bis_ende(client, z["vorgang"])
    d = r.json()
    assert d["zustand"] == "fehler" and d["ok"] is False and d["rechte"] is True
    assert "Besitzer" in d["meldung"] and "Administrator für Benutzerzugriff" in d["meldung"]
    assert "example.com" in d["meldung"]
    assert "AuthorizationFailed" not in d["meldung"] and "{" not in d["meldung"], "kein JSON im Satz"
    assert "AuthorizationFailed" in d["output"], "Rohausgabe nur aufklappbar, aber vorhanden"
    assert settings_store.get("DNS01_AZURE_CLIENT_ID") == "", "vor dem Speichern abgebrochen"


def test_abgelaufene_anmeldung_beim_einrichten(client, ms):  # noqa: F811
    _anmelden(client)
    r = client.post("/api/tls/azure/einrichten", json={"vorgang": "weg", "zone_id": ZONE_ID})
    assert r.status_code == 400 and r.json()["abgelaufen"] and "erneut" in r.json()["meldung"]


def test_einrichten_antwortet_sofort_und_laeuft_im_hintergrund(client, ms, monkeypatch):  # noqa: F811
    """Der POST wartet nicht auf App, Rolle und Test (bis zu drei Minuten) — ein so lange offener
    Aufruf risse auf Mobilgeräten ab. Den Ausgang holt die Seite über /einrichten/stand."""
    import threading
    import time
    import azure_dns_app
    frei = threading.Event()

    def langsam(vorgang, zone_id, **kw):
        assert frei.wait(5), "der POST hat auf das Einrichten gewartet"
        return {"ok": True, "app_id": APP_ID, "zone": "example.com", "test_text": "Verbunden",
                "anzeigename": "x - AzureDNS"}
    monkeypatch.setattr(azure_dns_app, "einrichten", langsam)
    z = _routen_ablauf(client, ms)
    stand = f"/api/tls/azure/einrichten/stand?vorgang={z['vorgang']}"
    r = client.post("/api/tls/azure/einrichten", json={"vorgang": z["vorgang"], "zone_id": ZONE_ID})
    assert r.json() == {"ok": True, "zustand": "laeuft"}, r.text
    assert client.get(stand).json()["zustand"] == "laeuft"
    frei.set()
    for _ in range(100):
        d = client.get(stand).json()
        if d["zustand"] != "laeuft":
            break
        time.sleep(0.05)
    assert d["zustand"] == "fertig" and d["app_id"] == APP_ID and "werte" in d and "status" in d


def test_stand_ohne_lauf_sagt_was_zu_tun_ist(client):  # noqa: F811
    _anmelden(client)
    r = client.get("/api/tls/azure/einrichten/stand?vorgang=unbekannt")
    assert r.status_code == 404 and r.json()["abgelaufen"] and "erneut" in r.json()["meldung"]



# ── Oberfläche ───────────────────────────────────────────────────────────────

def _abgelaufen():
    """Schlüssel + Zertifikat, das seit gestern abgelaufen ist (zertifikat_erzeugen kann das nicht)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "relay-dns (relay.example.com)")])
    jetzt = dt.datetime.now(dt.timezone.utc)
    z = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(jetzt - dt.timedelta(days=10))
         .not_valid_after(jetzt - dt.timedelta(days=1)).sign(k, hashes.SHA256()))
    return (k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode(),
            z.public_bytes(serialization.Encoding.PEM).decode(), z.public_bytes(serialization.Encoding.DER))


def _eingerichtet(settings_store, tage=365, auth="zertifikat"):
    from dns_provider import azure_einrichtung as ae
    key, cert, der = (_abgelaufen() if tage < 0
                      else ae.zertifikat_erzeugen("relay-dns (relay.example.com)", tage))
    settings_store.update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "azure", "DNS01_AZURE_AUTH": auth,
                           "DNS01_AZURE_TENANT": TID, "DNS01_AZURE_CLIENT_ID": APP_ID,
                           "DNS01_AZURE_SUBSCRIPTION": SUB, "DNS01_AZURE_ZERTIFIKAT": key + cert,
                           "AZURE_DNS_APP_OBJEKT_ID": OBJ_ID, "AZURE_DNS_APP_KEY_ID": ALT_KEY_ID})
    return key, cert, der


def test_oberflaeche_zeigt_kein_pem_feld_sondern_die_statuszeile(client):  # noqa: F811
    import settings_store
    _anmelden(client)
    key, cert, der = _eingerichtet(settings_store)
    seite = client.get("/einstellungen").text
    block = seite.split('id="dns01-felder-azure"', 1)[1].split('class="dns01-felder"', 1)[0]
    assert 'id="DNS01_AZURE_ZERTIFIKAT"' not in seite, "nie als Eingabefeld"
    assert 'data-statt-feld="DNS01_AZURE_ZERTIFIKAT"' in block
    bis = x509.load_der_x509_certificate(der).not_valid_after_utc.strftime("%d.%m.%Y")
    assert f"Zertifikat der DNS-App gültig bis {bis}, wird automatisch erneuert" in block
    m = re.search(r"const LE_FELDER = (\[.*?\]);", seite)
    assert "DNS01_AZURE_ZERTIFIKAT" not in json.loads(m.group(1)), "„Speichern“ fasst das PEM nie an"
    assert "Azure DNS erneut einrichten" in block and 'id="dns01-azure-vorbereitung"' in block
    # client_secret gehört nur zur Anmeldung app: bei zertifikat ausgeblendet.
    zeile = block.split('id="DNS01_AZURE_CLIENT_SECRET"', 1)[0].rsplit('<div class="settings-row"', 1)[1]
    assert 'data-nur-bei-anmeldung="app"' in zeile and "display:none" in zeile
    settings_store.update({"DNS01_AZURE_AUTH": "app"})
    block = client.get("/einstellungen").text.split('id="dns01-felder-azure"', 1)[1]
    zeile = block.split('id="DNS01_AZURE_CLIENT_SECRET"', 1)[0].rsplit('<div class="settings-row"', 1)[1]
    assert "display:none" not in zeile
    status = block.split('data-statt-feld="DNS01_AZURE_ZERTIFIKAT"', 1)[1].split(">", 1)[0]
    assert "display:none" in status, "Statuszeile nur bei Anmeldung zertifikat"


def test_ohne_einrichtung_ist_einrichten_der_empfohlene_weg(client):  # noqa: F811
    import settings_store
    _anmelden(client)
    settings_store.update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "azure"})
    block = client.get("/einstellungen").text.split('id="dns01-felder-azure"', 1)[1].split('class="dns01-felder"', 1)[0]
    knopf = block.split('id="azure-einrichten-btn"', 1)[0].rsplit("<button", 1)[1]
    assert "primary" in knopf and "Empfohlen" in block
    assert block.index('id="azure-einrichten"') < block.index('id="dns01-azure-vorbereitung"'), \
        "erst der empfohlene Weg, dann die Alternative von Hand"


# ── Erneuerung im Tageslauf ──────────────────────────────────────────────────

def test_erneuerung_nicht_faellig_ohne_anfrage(ms):
    import azure_dns_app
    import settings_store
    _eingerichtet(settings_store, tage=60)
    assert azure_dns_app.erneuern(dt.date.today())["aktion"] == "nicht-faellig"
    assert not ms.anfragen


def test_erneuerung_ab_30_tagen_addkey_und_entfernen_erst_im_naechsten_lauf(ms):
    import azure_dns_app
    import settings_store
    from dns_provider.azure import pem_laden
    alt_key, alt_cert, alt_der = _eingerichtet(settings_store, tage=30)
    heute = dt.date.today()
    erg = azure_dns_app.erneuern(heute)
    assert erg["aktion"] == "erneuert" and erg["ok"]
    add = [r for r in ms.anfragen if r.url.path.endswith("/addKey")]
    assert len(add) == 1 and not any(r.url.path.endswith("/removeKey") for r in ms.anfragen)
    assert add[0].url.path == f"/v1.0/applications/{OBJ_ID}/addKey"
    rumpf = json.loads(add[0].content)
    proof = _jwt_pruefen(rumpf["proof"], alt_der)            # Nachweis mit dem ALTEN Schlüssel
    assert proof["iss"] == APP_ID and proof["aud"] == "00000002-0000-0000-c000-000000000000"
    neu_pem = settings_store.get("DNS01_AZURE_ZERTIFIKAT")
    _, neu_der = pem_laden(neu_pem)
    assert neu_der != alt_der and base64.b64decode(rumpf["keyCredential"]["key"]) == neu_der
    assert settings_store.get("AZURE_DNS_APP_KEY_ID") == NEU_KEY_ID
    assert settings_store.get("AZURE_DNS_APP_KEY_ALT")["key_id"] == ALT_KEY_ID
    # Derselbe Tag: nichts entfernen (Graph kennt den neuen Schlüssel noch nicht überall).
    ms.anfragen.clear()
    assert azure_dns_app.erneuern(heute)["aktion"] == "entfernen-morgen" and not ms.anfragen
    # Nächster Tageslauf: entfernen, Anmeldung und Nachweis mit dem NEUEN Schlüssel.
    erg = azure_dns_app.erneuern(heute + dt.timedelta(days=1))
    assert erg["aktion"] == "entfernt", erg
    rem = [r for r in ms.anfragen if r.url.path.endswith("/removeKey")]
    assert len(rem) == 1 and json.loads(rem[0].content)["keyId"] == ALT_KEY_ID
    _jwt_pruefen(json.loads(rem[0].content)["proof"], neu_der)
    anmeldung = ms.token_formulare()[-1][1]
    assert anmeldung["grant_type"] == "client_credentials"
    _jwt_pruefen(anmeldung["client_assertion"], neu_der)
    assert settings_store.get("AZURE_DNS_APP_KEY_ALT") == {}


def test_entfernen_mit_401_wird_am_naechsten_tag_wiederholt_und_ist_sichtbar(ms):
    import azure_dns_app
    import settings_store
    _eingerichtet(settings_store, tage=10)
    heute = dt.date.today()
    azure_dns_app.erneuern(heute)
    ms.remove_status = 401
    erg = azure_dns_app.erneuern(heute + dt.timedelta(days=1))
    assert erg["aktion"] == "entfernen-fehler" and erg["ok"] is False
    assert "HTTP 401" in erg["text"] and "morgen" in erg["text"]
    assert settings_store.get("AZURE_DNS_APP_KEY_ALT")["key_id"] == ALT_KEY_ID, "bleibt gemerkt"
    z = azure_dns_app.zustand()
    assert z["art"] == "warn" and "Letzter Versuch fehlgeschlagen" in z["text"]
    ms.remove_status = 204
    assert azure_dns_app.erneuern(heute + dt.timedelta(days=2))["aktion"] == "entfernt"
    assert azure_dns_app.zustand()["art"] == "success"


def test_fehlgeschlagene_erneuerung_macht_die_tls_anzeige_gelb(ms, monkeypatch):
    import azure_dns_app
    import erneuerung
    import settings_store
    _eingerichtet(settings_store, tage=5)
    settings_store.update({"LE_DOMAIN": "relay.example.com", "LE_AUTO_RENEW": True})
    st = {"vorhanden": True, "lets_encrypt": True, "not_after": "2027-03-03T00:00:00Z",
          "hostnames": ["relay.example.com"]}
    assert erneuerung.anzeige(erneuerung.zustand(st))[0] == "success"
    def kaputt(req):
        return httpx.Response(500, json={"error": {"code": "ServiceUnavailable", "message": "x"}})
    monkeypatch.setattr(azure_dns_app, "_verbindung", lambda c=None: httpx.Client(transport=httpx.MockTransport(kaputt)))
    erg = azure_dns_app.erneuern(dt.date.today())
    assert erg["aktion"] == "fehler" and "bisherige Zertifikat bleibt" in erg["text"]
    art, text = erneuerung.anzeige(erneuerung.zustand(st))
    assert art == "warn" and "Azure-DNS-App meldet" in text and "fehlgeschlagen" in text


def test_abgelaufenes_app_zertifikat_heisst_nicht_automatisch(ms):
    import azure_dns_app
    import erneuerung
    import settings_store
    _eingerichtet(settings_store, tage=-1)
    settings_store.update({"LE_DOMAIN": "relay.example.com", "LE_AUTO_RENEW": True})
    st = {"vorhanden": True, "lets_encrypt": True, "not_after": "2027-03-03T00:00:00Z",
          "hostnames": ["relay.example.com"]}
    z = erneuerung.zustand(st)
    assert z["automatisch"] is False and "Azure-DNS-App" in z["grund"]
    assert azure_dns_app.erneuern(dt.date.today())["aktion"] == "abgelaufen" and not ms.anfragen


def test_tageslauf_ruft_die_erneuerung_hoechstens_einmal_je_tag(monkeypatch):
    import auth_cert
    import aktualisierung
    import azure_dns_app
    import rechte
    import scheduler
    import settings_store
    aufrufe = []
    monkeypatch.setattr(azure_dns_app, "erneuern", lambda *a, **k: aufrufe.append(1) or {"aktion": "x"})
    monkeypatch.setattr(azure_dns_app, "_versuch_tag", "")
    monkeypatch.setattr(auth_cert, "erneuern", lambda *a, **k: {})
    monkeypatch.setattr(scheduler, "_tls_pruefen", lambda: "")
    monkeypatch.setattr(rechte, "nachmessen", lambda: None)
    monkeypatch.setattr(aktualisierung, "planmaessig_pruefen", lambda: None)
    monkeypatch.setattr(settings_store, "get", lambda k, *a: False if k == "EXO_ABFRAGE_AN" else None)
    scheduler._stuendlich()
    scheduler._stuendlich()
    assert aufrufe == [1]


# ── Name der DNS-App und Wiedererkennung ────────────────────────────────────

def _vorgang_mit_zonen(ms) -> str:
    import azure_dns_app
    vorgang = _angemeldet(ms)
    azure_dns_app.zonen(vorgang)
    return vorgang


def test_dns_app_heisst_wie_die_haupt_app(ms):
    """„<Name der Haupt-App> - AzureDNS“: der gespeicherte Name, sonst der, den sie bekäme."""
    import azure_dns_app
    import settings_store
    settings_store.update({"APP_NAME": ""})
    assert azure_dns_app.anzeigename() == "EXO SMTP Relay (relay.example.com) - AzureDNS"
    settings_store.update({"APP_NAME": "EXO SMTP Relay (alter-name.example.com)", "GATEWAY_NAME": "Anders"})
    assert azure_dns_app.anzeigename() == "EXO SMTP Relay (alter-name.example.com) - AzureDNS"


def test_erneutes_einrichten_benennt_die_eigene_app_um(ms):
    import azure_dns_app
    import settings_store
    settings_store.update({"AZURE_DNS_APP_OBJEKT_ID": OBJ_ID, "DNS01_AZURE_CLIENT_ID": APP_ID,
                           "DNS01_AZURE_TENANT": TID, "APP_NAME": ""})
    ms.app_name, ms.app_vorhanden = "relay-dns (relay.example.com)", True
    erg = azure_dns_app.einrichten(_vorgang_mit_zonen(ms), ZONE_ID, warten=lambda s: None)
    assert erg["app_id"] == APP_ID and ms.app_name == "EXO SMTP Relay (relay.example.com) - AzureDNS"
    assert not [r for r in ms.anfragen if r.method == "POST" and r.url.path == "/v1.0/applications"], \
        "keine zweite App"


def test_fremde_gleichnamige_app_wird_nicht_uebernommen(ms):
    from dns_provider.azure_einrichtung import EinrichtungFehler
    import azure_dns_app
    import settings_store
    settings_store.update({"AZURE_DNS_APP_OBJEKT_ID": "", "DNS01_AZURE_CLIENT_ID": ""})
    ms.app_vorhanden = True
    with pytest.raises(EinrichtungFehler, match="nicht zu dieser Installation"):
        azure_dns_app.einrichten(_vorgang_mit_zonen(ms), ZONE_ID, warten=lambda s: None)
    assert settings_store.get("DNS01_AZURE_CLIENT_ID") == ""
    assert not [r for r in ms.anfragen if r.url.path.endswith("/addKey")], "keine Zertifikate an fremder App"


# ── Im Browser ───────────────────────────────────────────────────────────────

def test_browser_einrichten_vom_knopf_bis_zur_statuszeile(client, ms, monkeypatch):  # noqa: F811
    """Knopf → Anmeldefenster → Adresse einfügen (geht von selbst weiter) → Zone vorgewählt →
    einrichten → Felder gesetzt, PEM-Feld nirgends, Geheimnis-Zeile weg, Statuszeile grün."""
    sync_api = pytest.importorskip("playwright.sync_api")
    from fastapi.testclient import TestClient
    import azure_dns_app
    import settings_store
    from webui.app import app
    from webui.deps import _check_auth, _require_admin
    monkeypatch.setattr(azure_dns_app, "TEST_ABSTAND_S", 0)
    settings_store.update({"LE_METHODE": "dns01", "DNS01_PROVIDER": "azure", "DNS01_AZURE_AUTH": "app",
                           "DNS01_AZURE_CLIENT_SECRET": "altes-geheimnis"})
    app.dependency_overrides[_check_auth] = lambda: "test"
    app.dependency_overrides[_require_admin] = lambda: "test"
    c = TestClient(app, base_url="http://testserver")

    def weiter(route):
        anfrage = route.request
        url = anfrage.url.replace("http://testserver", "")
        r = (c.post(url, content=anfrage.post_data_buffer, headers={"content-type": "application/json"})
             if anfrage.method == "POST" else c.get(url))
        route.fulfill(status=r.status_code, body=r.content,
                      headers={"content-type": r.headers.get("content-type", "text/html")})
    try:
        with sync_api.sync_playwright() as p:
            try:
                b = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium fehlt: {exc}")
            ctx = b.new_context()
            ctx.route("https://login.microsoftonline.com/**",
                      lambda route: route.fulfill(status=200, body="<p>Anmeldung</p>", content_type="text/html"))
            ctx.route("http://testserver/**", weiter)
            seite = ctx.new_page()
            konsole = []
            seite.on("pageerror", lambda e: konsole.append(f"Fehler: {e}"))
            seite.goto("http://testserver/einstellungen")
            assert seite.locator("#DNS01_AZURE_CLIENT_SECRET").is_visible()
            with ctx.expect_page() as fenster:
                seite.click("#azure-einrichten-btn")
            assert "login.microsoftonline.com" in fenster.value.url or fenster.value.url == "about:blank"
            seite.wait_for_selector("#azure-paste-url", state="visible")
            state = next(iter(azure_dns_app._sitzungen))
            seite.fill("#azure-paste-url", f"http://localhost/?code=CODE-1&state={state}")
            seite.wait_for_selector("#azure-zonen", state="visible", timeout=10000)
            assert seite.eval_on_selector("#azure-zone", "e => e.value") == ZONE_ID
            seite.click("#azure-einrichten-los")
            seite.wait_for_function("document.getElementById('azure-meldung').textContent.includes('Eingerichtet')",
                                    timeout=15000)
            assert seite.eval_on_selector("#DNS01_AZURE_AUTH", "e => e.value") == "zertifikat"
            assert seite.eval_on_selector("#DNS01_AZURE_CLIENT_ID", "e => e.value") == APP_ID
            assert seite.eval_on_selector("#DNS01_AZURE_ZONE", "e => e.value") == "example.com"
            assert not seite.locator("#DNS01_AZURE_CLIENT_SECRET").is_visible(), "nur bei Anmeldung app"
            status = seite.locator("#azure-app-status")
            assert status.is_visible() and "gültig bis" in status.inner_text()
            assert status.get_attribute("data-zustand") == "ok"
            assert seite.locator("#DNS01_AZURE_ZERTIFIKAT").count() == 0
            html = seite.content()
            assert "PRIVATE KEY" not in html and "BEGIN CERTIFICATE" not in html
            assert not konsole, konsole
            b.close()
    finally:
        app.dependency_overrides.clear()
