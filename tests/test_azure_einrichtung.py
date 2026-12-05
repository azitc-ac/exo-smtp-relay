"""Azure DNS selbst einrichten (Katalog 1.1.0): app/dns_provider/azure_einrichtung.py und die
Anmeldung ``zertifikat`` in azure.py.

Ersetzt sind nur die Fremdsysteme (ARM, Resource Graph, Microsoft Graph, Token-Endpunkt) per
httpx.MockTransport, nach den Beschreibungen in der Microsoft-Doku. Schlüssel, Zertifikat,
JWT und Signatur laufen echt und werden mit dem öffentlichen Schlüssel nachgeprüft.
"""
import ast
import base64
import hashlib
import json
import sys
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from dns_provider import azure_einrichtung as ae
from dns_provider.azure import AzureProvider, client_assertion, pem_laden

WURZEL = Path(__file__).resolve().parent.parent
TENANT = "00000000-0000-0000-0000-00000000aaaa"
APP_ID = "11111111-1111-1111-1111-111111111111"
OBJ_ID = "22222222-2222-2222-2222-222222222222"
SP_ID = "33333333-3333-3333-3333-333333333333"
SUB = "44444444-4444-4444-4444-444444444444"
ZONE_ID = f"/subscriptions/{SUB}/resourceGroups/rg-dns/providers/Microsoft.Network/dnszones/example.com"


@pytest.fixture(scope="module")
def schluessel():
    return ae.zertifikat_erzeugen("relay-dns (relay.example.com)")


@pytest.fixture(scope="module")
def schluessel2():
    return ae.zertifikat_erzeugen("relay-dns (relay.example.com)")


def _b64d(teil: str) -> bytes:
    return base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4))


def _jwt_pruefen(token: str, cert_der: bytes) -> tuple[dict, dict]:
    """Kopf und Inhalt — erst nachdem die Signatur mit dem öffentlichen Schlüssel prüft."""
    assert "=" not in token
    k, i, s = token.split(".")
    kopf = json.loads(_b64d(k))
    pub = x509.load_der_x509_certificate(cert_der).public_key()
    pad = (padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32) if kopf["alg"] == "PS256"
           else padding.PKCS1v15())
    pub.verify(_b64d(s), f"{k}.{i}".encode(), pad, hashes.SHA256())     # wirft InvalidSignature
    return kopf, json.loads(_b64d(i))


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ── Schlüssel und Assertion ──────────────────────────────────────────────────

def test_zertifikat_erzeugen(schluessel):
    key_pem, cert_pem, cert_der = schluessel
    z = x509.load_der_x509_certificate(cert_der)
    assert z.subject.rfc4514_string() == "CN=relay-dns (relay.example.com)"
    assert z.public_key().key_size == 2048
    assert "PRIVATE KEY" in key_pem and "CERTIFICATE" in cert_pem
    dauer = z.not_valid_after_utc - z.not_valid_before_utc
    assert 365 <= dauer.days <= 366


def test_assertion_kopf_claims_und_signatur(schluessel):
    key_pem, cert_pem, cert_der = schluessel
    k, _ = pem_laden(key_pem + cert_pem)
    tok = client_assertion(TENANT, APP_ID, k, cert_der, jetzt=1_800_000_000)
    kopf, inhalt = _jwt_pruefen(tok, cert_der)
    assert kopf == {"alg": "RS256", "typ": "JWT",
                    "x5t#S256": base64.urlsafe_b64encode(hashlib.sha256(cert_der).digest()).rstrip(b"=").decode()}
    assert inhalt["aud"] == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
    assert inhalt["iss"] == inhalt["sub"] == APP_ID
    assert inhalt["nbf"] == inhalt["iat"] == 1_800_000_000 and inhalt["exp"] - inhalt["nbf"] == 600
    assert len(inhalt["jti"]) == 36
    assert inhalt["jti"] != _jwt_pruefen(client_assertion(TENANT, APP_ID, k, cert_der), cert_der)[1]["jti"]


def test_signatur_mit_fremdem_schluessel_faellt_auf(schluessel, schluessel2):
    """Gegenstück zur Prüfung oben: ein mit einem anderen Schlüssel signiertes Token besteht nicht."""
    k2, _ = pem_laden(schluessel2[0] + schluessel2[1])
    tok = client_assertion(TENANT, APP_ID, k2, schluessel[2])
    with pytest.raises(InvalidSignature):
        _jwt_pruefen(tok, schluessel[2])


def test_provider_meldet_sich_mit_zertifikat_an(schluessel):
    key_pem, cert_pem, cert_der = schluessel
    gesehen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "login.microsoftonline.com":
            gesehen["pfad"] = req.url.path
            gesehen["form"] = dict(httpx.QueryParams(req.content.decode()))
            return httpx.Response(200, json={"access_token": "ARM-TOKEN"})
        assert req.headers["Authorization"] == "Bearer ARM-TOKEN"
        return httpx.Response(200, json={"value": [{"id": ZONE_ID, "name": "example.com"}]})

    AzureProvider.transport = httpx.MockTransport(handler)
    try:
        p = AzureProvider({"subscription": SUB, "auth": "zertifikat", "tenant": TENANT, "client_id": APP_ID,
                           "zertifikat": key_pem + cert_pem})
        assert p.zonen() == ["example.com"]
    finally:
        AzureProvider.transport = None
    f = gesehen["form"]
    assert gesehen["pfad"] == f"/{TENANT}/oauth2/v2.0/token"
    assert f["grant_type"] == "client_credentials" and f["client_id"] == APP_ID
    assert f["scope"] == "https://management.azure.com/.default"
    assert f["client_assertion_type"] == "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
    assert "client_secret" not in f
    _jwt_pruefen(f["client_assertion"], cert_der)
    # Der Schlüssel ist geheim: nie in einer Meldung.
    assert (key_pem + cert_pem).strip() in p.geheimnisse()


def test_provider_zertifikat_pflichtangaben_und_altes_verhalten(schluessel):
    from dns_provider import DnsProviderFehler
    with pytest.raises(DnsProviderFehler, match="Schlüssel und Zertifikat"):
        AzureProvider({"subscription": SUB, "auth": "zertifikat", "tenant": TENANT, "client_id": APP_ID})
    with pytest.raises(DnsProviderFehler, match="unlesbar"):
        p = AzureProvider({"subscription": SUB, "auth": "zertifikat", "tenant": TENANT, "client_id": APP_ID,
                           "zertifikat": "kein pem"})
        p.transport = httpx.MockTransport(lambda r: httpx.Response(500))
        p.zonen()
    # app und managed wie bisher; Felder in der bisherigen Reihenfolge, das neue hinten.
    with pytest.raises(DnsProviderFehler, match="Client-Geheimnis"):
        AzureProvider({"subscription": SUB, "auth": "app", "tenant": TENANT, "client_id": APP_ID})
    AzureProvider({"subscription": SUB, "auth": "managed"})
    assert [f.schluessel for f in AzureProvider.FELDER] == [
        "subscription", "resource_group", "zone", "auth", "tenant", "client_id", "client_secret", "zertifikat"]
    feld = AzureProvider.FELDER[-1]
    assert feld.geheim and not feld.pflicht and "Einrichtung" in feld.hinweis
    assert AzureProvider.FELDER[3].auswahl == ("app", "managed", "zertifikat")


# ── Besitznachweis (proof) ───────────────────────────────────────────────────

def test_proof_aud_iss_und_laufzeit(schluessel):
    key_pem, _, cert_der = schluessel
    kopf, inhalt = _jwt_pruefen(ae.proof_token(APP_ID, key_pem, cert_der, jetzt=1_800_000_000), cert_der)
    assert inhalt["aud"] == "00000002-0000-0000-c000-000000000000"
    assert inhalt["iss"] == APP_ID        # Client-ID, am echten Tenant gemessen
    assert inhalt["nbf"] == 1_800_000_000 and inhalt["exp"] - inhalt["nbf"] == 600
    assert kopf["alg"] == "RS256"
    assert kopf["x5t#S256"] == base64.urlsafe_b64encode(hashlib.sha256(cert_der).digest()).rstrip(b"=").decode()


# ── Rolle nur auf die Zone ───────────────────────────────────────────────────

def _rolle(antworten: list[httpx.Response], gewartet: list | None = None):
    anfragen = []

    def handler(req):
        anfragen.append(req)
        return antworten[min(len(anfragen), len(antworten)) - 1]

    erg = ae.rolle_zuweisen("ARM", ZONE_ID, SP_ID, client=_client(handler),
                            warten=(gewartet.append if gewartet is not None else lambda s: None))
    return erg, anfragen


def test_rolle_pfad_scope_und_rumpf():
    erg, anfragen = _rolle([httpx.Response(201, json={"id": "ra-1"})])
    assert erg == {"neu": True, "id": "ra-1"}
    req = anfragen[0]
    assert req.method == "PUT"
    vorne, name = req.url.path.rsplit("/", 1)
    assert vorne == ZONE_ID + "/providers/Microsoft.Authorization/roleAssignments"
    assert len(name) == 36 and req.url.params["api-version"] == "2022-04-01"
    p = json.loads(req.content)["properties"]
    assert p == {"roleDefinitionId": f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/"
                                     "befefa01-2a29-4197-83a8-272ff33ce314",
                 "principalId": SP_ID, "principalType": "ServicePrincipal"}


def test_rolle_nie_auf_subscription_oder_ressourcengruppe():
    for falsch in (f"/subscriptions/{SUB}", f"/subscriptions/{SUB}/resourceGroups/rg-dns"):
        with pytest.raises(ae.EinrichtungFehler, match="keine DNS-Zone"):
            ae.rolle_zuweisen("ARM", falsch, SP_ID, client=_client(lambda r: httpx.Response(201, json={})))


def test_rolle_409_ist_ok():
    erg, _ = _rolle([httpx.Response(409, json={"error": {"code": "RoleAssignmentExists", "message": "x"}})])
    assert erg["neu"] is False


def test_rolle_403_sagt_welche_rolle_fehlt():
    with pytest.raises(ae.RechteFehlen) as e:
        _rolle([httpx.Response(403, json={"error": {"code": "AuthorizationFailed",
                                                    "message": "The client 'x' does not have authorization"}})])
    text = str(e.value)
    assert "example.com" in text and "„Besitzer“" in text and "„Administrator für Benutzerzugriff“" in text
    assert "AuthorizationFailed" not in text and "does not have" not in text       # keine Rohausgabe
    assert "AuthorizationFailed" in e.value.details


def test_rolle_wiederholt_bei_principal_not_found():
    pnf = httpx.Response(400, json={"error": {"code": "PrincipalNotFound", "message": "x"}})
    gewartet = []
    erg, anfragen = _rolle([pnf, pnf, httpx.Response(201, json={"id": "ra-2"})], gewartet)
    assert erg["neu"] and len(anfragen) == 3 and len(gewartet) == 2
    assert len({r.url.path for r in anfragen}) == 1          # derselbe Name, kein Doppel
    gewartet = []
    with pytest.raises(ae.EinrichtungFehler, match="noch nicht"):
        _rolle([pnf], gewartet)
    assert len(gewartet) == 3


# ── Abonnements und Zonen ────────────────────────────────────────────────────

def test_abonnements_mit_folgeseite():
    def handler(req):
        assert req.headers["Authorization"] == "Bearer ARM"
        if "seite2" in str(req.url):
            return httpx.Response(200, json={"value": [{"subscriptionId": "s2", "displayName": "Zwei"}]})
        assert req.url.params["api-version"] == "2022-12-01"
        return httpx.Response(200, json={"value": [{"subscriptionId": "s1", "displayName": "Eins"}],
                                         "nextLink": "https://management.azure.com/subscriptions?seite2=1"})
    assert ae.abonnements("ARM", client=_client(handler)) == [{"id": "s1", "name": "Eins"},
                                                               {"id": "s2", "name": "Zwei"}]


def _zone(name, rg="rg-dns"):
    return {"id": f"/subscriptions/{SUB}/resourceGroups/{rg}/providers/Microsoft.Network/dnszones/{name}",
            "name": name, "resourceGroup": rg, "subscriptionId": SUB}


def test_zonen_ueber_resource_graph_mit_seiten():
    bodies = []

    def handler(req):
        assert req.method == "POST" and req.url.path == "/providers/Microsoft.ResourceGraph/resources"
        assert req.url.params["api-version"] == "2021-03-01"
        b = json.loads(req.content)
        bodies.append(b)
        if b["options"].get("$skipToken") == "T2":
            return httpx.Response(200, json={"data": [_zone("mail.example.com")]})
        return httpx.Response(200, json={"data": [_zone("example.com"), _zone("firma.at")], "$skipToken": "T2"})

    zonen = ae.dns_zonen("ARM", client=_client(handler))
    assert [z["name"] for z in zonen] == ["example.com", "firma.at", "mail.example.com"]
    assert zonen[0] == _zone("example.com")
    assert len(bodies) == 2 and "$skipToken" not in bodies[0]["options"]
    assert "microsoft.network/dnszones" in bodies[0]["query"]


def test_zone_vorschlag_nimmt_die_laengste():
    zonen = [_zone("example.com"), _zone("mail.example.com"), _zone("ample.com"), _zone("firma.at")]
    assert ae.zone_vorschlagen(zonen, "relay.mail.example.com")["name"] == "mail.example.com"
    assert ae.zone_vorschlagen(zonen, "relay.example.com.")["name"] == "example.com"
    assert ae.zone_vorschlagen(zonen, "*.mail.example.com")["name"] == "mail.example.com"
    assert ae.zone_vorschlagen(zonen, "mail.example.com")["name"] == "mail.example.com"
    assert ae.zone_vorschlagen(zonen, "relay.contoso.com") is None
    assert ae.zone_vorschlagen(zonen, "relay.xexample.com") is None


# ── App anlegen ──────────────────────────────────────────────────────────────

class FakeGraph:
    def __init__(self, app_da=False, sp_da=False):
        self.app_da, self.sp_da = app_da, sp_da
        self.anfragen: list[httpx.Request] = []

    def __call__(self, req):
        self.anfragen.append(req)
        assert req.headers["Authorization"] == "Bearer GRAPH"
        pfad, m = req.url.path, req.method
        if m == "GET" and pfad == "/v1.0/applications":
            assert req.url.params["$filter"] == "displayName eq 'relay-dns (relay.example.com)'"
            return httpx.Response(200, json={"value": [{"id": OBJ_ID, "appId": APP_ID}] if self.app_da else []})
        if m == "POST" and pfad == "/v1.0/applications":
            b = json.loads(req.content)
            return httpx.Response(201, json={"id": OBJ_ID, "appId": APP_ID,
                                             "keyCredentials": [{**b["keyCredentials"][0], "keyId": "k-neu"}]})
        if m == "PATCH" and pfad == f"/v1.0/applications/{OBJ_ID}":
            return httpx.Response(204)
        if m == "GET" and pfad == f"/v1.0/applications/{OBJ_ID}":
            return httpx.Response(200, json={"keyCredentials": [{"keyId": "k-patch"}]})
        if m == "GET" and pfad == "/v1.0/servicePrincipals":
            assert req.url.params["$filter"] == f"appId eq '{APP_ID}'"
            return httpx.Response(200, json={"value": [{"id": SP_ID}] if self.sp_da else []})
        if m == "POST" and pfad == "/v1.0/servicePrincipals":
            assert json.loads(req.content) == {"appId": APP_ID}
            return httpx.Response(201, json={"id": SP_ID})
        raise AssertionError(f"unerwartet: {m} {pfad}")

    def wege(self):
        return [(r.method, r.url.path) for r in self.anfragen]


def test_app_neu_mit_zertifikat_und_dienstprinzipal(schluessel):
    g = FakeGraph()
    erg = ae.app_anlegen("GRAPH", "relay-dns (relay.example.com)", schluessel[2], client=_client(g))
    assert erg == {"app_id": APP_ID, "objekt_id": OBJ_ID, "sp_id": SP_ID, "key_id": "k-neu"}
    assert g.wege() == [("GET", "/v1.0/applications"), ("POST", "/v1.0/applications"),
                        ("GET", "/v1.0/servicePrincipals"), ("POST", "/v1.0/servicePrincipals")]
    b = json.loads(g.anfragen[1].content)
    assert b["displayName"] == "relay-dns (relay.example.com)" and b["signInAudience"] == "AzureADMyOrg"
    kc = b["keyCredentials"][0]
    assert kc["type"] == "AsymmetricX509Cert" and kc["usage"] == "Verify"
    assert base64.b64decode(kc["key"]) == schluessel[2]
    assert "passwordCredentials" not in b                     # kein Geheimnis
    assert "PRIVATE" not in g.anfragen[1].content.decode()    # nur der öffentliche Teil geht hinaus


def test_app_wird_wiederverwendet(schluessel):
    g = FakeGraph(app_da=True, sp_da=True)
    erg = ae.app_anlegen("GRAPH", "relay-dns (relay.example.com)", schluessel[2], client=_client(g))
    assert erg == {"app_id": APP_ID, "objekt_id": OBJ_ID, "sp_id": SP_ID, "key_id": "k-patch"}
    assert ("POST", "/v1.0/applications") not in g.wege() and ("POST", "/v1.0/servicePrincipals") not in g.wege()
    patch = next(r for r in g.anfragen if r.method == "PATCH")
    assert base64.b64decode(json.loads(patch.content)["keyCredentials"][0]["key"]) == schluessel[2]


def test_app_403_nennt_die_entra_rolle(schluessel):
    h = lambda r: httpx.Response(403, json={"error": {"code": "Authorization_RequestDenied", "message": "x"}})  # noqa: E731
    with pytest.raises(ae.RechteFehlen, match="Anwendungsentwickler"):
        ae.app_anlegen("GRAPH", "relay-dns", schluessel[2], client=_client(h))


# ── addKey / removeKey ───────────────────────────────────────────────────────

def _graph_app(antwort_pfade: dict):
    anfragen = []

    def handler(req):
        anfragen.append(req)
        if req.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "APP-GRAPH"})
        assert req.headers["Authorization"] == "Bearer APP-GRAPH"
        return antwort_pfade[req.url.path]
    return handler, anfragen


def test_addkey_pfad_rumpf_und_anmeldung_mit_altem_schluessel(schluessel, schluessel2):
    alt_key, _, alt_der = schluessel
    _, _, neu_der = schluessel2
    h, anfragen = _graph_app({f"/v1.0/applications/{OBJ_ID}/addKey":
                              httpx.Response(200, json={"keyId": "k-2", "type": "AsymmetricX509Cert"})})
    erg = ae.schluessel_erneuern(TENANT, APP_ID, OBJ_ID, alt_key, alt_der, neu_der, client=_client(h))
    assert erg["keyId"] == "k-2"
    token, add = anfragen
    form = httpx.QueryParams(token.content.decode())
    assert token.url.path == f"/{TENANT}/oauth2/v2.0/token"
    assert form["scope"] == "https://graph.microsoft.com/.default" and form["client_id"] == APP_ID
    _jwt_pruefen(form["client_assertion"], alt_der)            # mit dem ALTEN Schlüssel
    assert add.method == "POST"
    b = json.loads(add.content)
    assert b["keyCredential"] == {"type": "AsymmetricX509Cert", "usage": "Verify",
                                  "key": base64.b64encode(neu_der).decode()}
    assert b["passwordCredential"] is None
    _, inhalt = _jwt_pruefen(b["proof"], alt_der)
    assert inhalt["aud"] == "00000002-0000-0000-c000-000000000000" and inhalt["iss"] == APP_ID


def test_removekey_pfad_und_rumpf(schluessel2):
    key, _, der = schluessel2
    h, anfragen = _graph_app({f"/v1.0/applications/{OBJ_ID}/removeKey": httpx.Response(204)})
    ae.schluessel_entfernen(TENANT, APP_ID, OBJ_ID, key, der, "k-1", client=_client(h))
    rm = anfragen[1]
    assert rm.method == "POST" and rm.url.path == f"/v1.0/applications/{OBJ_ID}/removeKey"
    b = json.loads(rm.content)
    assert b["keyId"] == "k-1" and set(b) == {"keyId", "proof"}
    _jwt_pruefen(b["proof"], der)


def test_erneuern_mit_abgelaufenem_schluessel_sagt_was_zu_tun_ist(schluessel, schluessel2):
    h = lambda r: httpx.Response(401, json={"error": "invalid_client", "error_description": "AADSTS700027"})  # noqa: E731
    with pytest.raises(ae.EinrichtungFehler, match="Einrichtung erneut") as e:
        ae.schluessel_erneuern(TENANT, APP_ID, OBJ_ID, schluessel[0], schluessel[2], schluessel2[2],
                               client=_client(h))
    assert "AADSTS" not in str(e.value) and "AADSTS" in e.value.details


# ── Spiegelbarkeit ───────────────────────────────────────────────────────────

def test_einrichtung_importiert_nichts_produkteigenes():
    """Nur Standardbibliothek, httpx, cryptography und relative Importe aus dns_provider."""
    erlaubt = set(sys.stdlib_module_names) | {"httpx", "cryptography"}
    quelle = (WURZEL / "app/dns_provider/azure_einrichtung.py").read_text("utf-8")
    for knoten in ast.walk(ast.parse(quelle)):
        if isinstance(knoten, ast.Import):
            for a in knoten.names:
                assert a.name.split(".")[0] in erlaubt, a.name
        elif isinstance(knoten, ast.ImportFrom):
            if knoten.level:
                assert knoten.level == 1, knoten.module          # nur innerhalb von dns_provider
            else:
                assert knoten.module.split(".")[0] in erlaubt, knoten.module


def test_einrichtung_ist_gespiegelt():
    sys.path.insert(0, str(WURZEL / "tools"))
    import driftcheck
    assert "app/dns_provider/azure_einrichtung.py" in [rel for rel, _ in driftcheck.MIRRORED]
