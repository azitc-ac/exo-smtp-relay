"""Azure als Sicherungsziel: nur anlegen, Prüfsumme beim Anlegen, nichts lesen, auflisten oder löschen.

Azure ist nachgebaut (kein Konto, kein Abo). Die Attrappe verhält sich wie ein Container, auf dem die App nur
`…/blobs/add/action` hat: Anlegen geht, Überschreiben, Lesen, Auflisten und Löschen enden mit 403.
"""
import base64
import datetime as dt
import hashlib
import json
import urllib.parse

import httpx
import pytest

import sicherung as s
import sicherung_ziele as z

KENNWORT = "ein langes Kennwort"
KONTO, CONTAINER = "exosigtest01", "sicherungen"


@pytest.fixture(autouse=True)
def _azure_frei(monkeypatch):
    """Diese Tests prüfen das Ziel selbst; ausgeblendet ist es über sicherung_ziele.AZURE_FREI (test_sicherung_azure_aus)."""
    monkeypatch.setattr(z, "AZURE_FREI", True)


@pytest.fixture(scope="module")
def zertifikat():
    from dns_provider import azure_einrichtung as ae
    key_pem, cert_pem, _ = ae.zertifikat_erzeugen("Test - Sicherung", 365)
    return key_pem + cert_pem


def _angaben(zertifikat):
    return {"konto": KONTO, "container": CONTAINER, "tenant": "00000000-0000-0000-0000-00000000aaaa",
            "app_id": "11111111-2222-3333-4444-555555555555", "zertifikat": zertifikat, "tage": 90}


class AzureAttrappe:
    """Token-Endpunkt und Blob-Dienst. `nur_anlegen=False`: die App hätte volle Rechte (Fehlkonfiguration)."""

    def __init__(self, nur_anlegen=True, verfaelschen=False, anmeldung=200):
        self.blobs: dict[str, bytes] = {}
        self.aufrufe: list[tuple[str, str, dict]] = []
        self.nur_anlegen, self.verfaelschen, self.anmeldung = nur_anlegen, verfaelschen, anmeldung
        self.zusicherungen: list[str] = []

    def __call__(self, methode, url, *, headers=None, content=None, data=None, **_):
        headers = dict(headers or {})
        self.aufrufe.append((methode, url, headers))
        teile = urllib.parse.urlparse(url)
        if teile.hostname == "login.microsoftonline.com":
            self.zusicherungen.append(data["client_assertion"])
            if self.anmeldung != 200:
                return httpx.Response(self.anmeldung, json={"error": "invalid_client", "error_description": "AADSTS700027: abgelehnt"})
            return httpx.Response(200, json={"access_token": "kurz", "expires_in": 3600})
        assert teile.hostname == f"{KONTO}.blob.core.windows.net"
        assert headers.get("Authorization") == "Bearer kurz" and headers.get("x-ms-version")
        pfad = urllib.parse.unquote(teile.path)
        if methode == "PUT":
            inhalt = content.read() if hasattr(content, "read") else bytes(content)
            if self.verfaelschen:
                inhalt = inhalt[:-1] + b"X"
            if pfad in self.blobs and self.nur_anlegen:
                return httpx.Response(403, headers={"x-ms-error-code": "AuthorizationPermissionMismatch"})
            if base64.b64encode(hashlib.md5(inhalt).digest()).decode() != headers["Content-MD5"]:
                return httpx.Response(400, headers={"x-ms-error-code": "Md5Mismatch"})
            assert headers["x-ms-blob-type"] == "BlockBlob"
            self.blobs[pfad] = inhalt
            return httpx.Response(201)
        if self.nur_anlegen:
            return httpx.Response(403, headers={"x-ms-error-code": "AuthorizationPermissionMismatch"})
        if methode == "DELETE":
            self.blobs.pop(pfad, None)
            return httpx.Response(202)
        return httpx.Response(200, content=self.blobs.get(pfad, b"<EnumerationResults/>"))


@pytest.fixture
def azure(monkeypatch):
    netz = AzureAttrappe()

    def einsetzen(n):
        monkeypatch.setattr(z.httpx, "post", lambda url, **kw: n("POST", url, **kw))
        monkeypatch.setattr(z.httpx, "put", lambda url, **kw: n("PUT", url, **kw))
        monkeypatch.setattr(z.httpx, "request", lambda m, url, **kw: n(m, url, **kw))
        monkeypatch.setattr(z.time, "sleep", lambda _s: None)
        return n
    einsetzen(netz)
    netz.einsetzen = einsetzen
    return netz


@pytest.fixture
def app(tmp_path, zertifikat):
    daten = tmp_path / "daten"
    daten.mkdir()
    zustand = {"ziel": "azure", "azure": _angaben(zertifikat), "geraet": "gw", "uhrzeit": "02:30", "kennwort": KENNWORT}

    def erstellen():
        p = daten / "klar.zip"
        p.write_bytes(b"geheimer Inhalt " * 1000)
        return p
    return s.Anwendung("Test", daten, daten, erstellen, lambda: json.loads(json.dumps(zustand)),
                       lambda neu: (zustand.clear(), zustand.update(neu)))


def test_sichern_legt_an_und_listet_loescht_liest_nie(app, azure):
    jetzt = dt.datetime.now(dt.timezone.utc)
    s.sichern(app, jetzt)
    s.sichern(app, jetzt + dt.timedelta(days=1))              # zweiter Lauf: anderer Name, nichts wird überschrieben
    with pytest.raises(z.Zielfehler, match="verweigert"):
        s.sichern(app, jetzt + dt.timedelta(days=1))          # derselbe Name: Azure überschreibt nicht
    methoden = {m for m, url, _ in azure.aufrufe if "blob.core" in url}
    assert methoden == {"PUT"}, methoden
    namen = list(azure.blobs)
    assert len(namen) == 2 and all(n.startswith(f"/{CONTAINER}/gw/sicherung-gw-") for n in namen), namen
    st = s.stand(app)
    assert st["letzte"]["anzahl"] is None and st["fehler"]
    assert st["azure"] == {"konto": KONTO, "container": CONTAINER, "tage": 90, "bis": None}
    assert "BEGIN" not in json.dumps(st)                        # weder Schlüssel noch Zertifikat


def test_unterwegs_veraendert_gilt_nicht(app, azure):
    azure.verfaelschen = True
    with pytest.raises(z.Zielfehler, match="nicht unversehrt"):
        s.sichern(app)
    assert not azure.blobs


def test_zu_gross_laedt_gar_nicht_erst(app, azure, monkeypatch):
    monkeypatch.setattr(z, "AZURE_HOECHSTENS", 100)
    with pytest.raises(z.Zielfehler, match="größer"):
        s.sichern(app)
    assert not [1 for m, url, _ in azure.aufrufe if "blob.core" in url]


def test_probe_vom_ziel_erklaert_den_weg_ueber_das_portal(app, azure):
    with pytest.raises(s.SicherungFehler, match="Azure-Portal"):
        s.probe(app, KENNWORT, lambda p: [])


def test_ziel_kann_absichtlich_nicht_lesen_listen_loeschen(azure, zertifikat, tmp_path):
    ziel = z.Azure(_angaben(zertifikat), "gw")
    for arbeit in (ziel.liste, lambda: ziel.holen("x", tmp_path / "x"), lambda: ziel.loeschen("x")):
        with pytest.raises(z.Zielfehler, match="absichtlich"):
            arbeit()
    assert not [1 for m, url, _ in azure.aufrufe if "blob.core" in url]


def test_rechte_nur_anlegen_wird_belegt(azure, zertifikat):
    import azure_sicherung
    erg = z.Azure(_angaben(zertifikat), "rechteprobe").rechte_pruefen()
    assert erg == {"anlegen": True, "ueberschreiben": True, "lesen": True, "loeschen": True, "auflisten": True}
    assert azure_sicherung.rechte_text(erg)[0] is True


def test_zu_viele_rechte_fallen_auf(azure, zertifikat):
    import azure_sicherung
    azure.nur_anlegen = False
    erg = z.Azure(_angaben(zertifikat), "rechteprobe").rechte_pruefen()
    assert erg["anlegen"] and not erg["ueberschreiben"] and not erg["lesen"] and not erg["loeschen"] and not erg["auflisten"]
    ok, text = azure_sicherung.rechte_text(erg)
    assert not ok and "überschreiben" in text and "lesen" in text and "löschen" in text


def test_abgelehnte_anmeldung_heisst_neu_einrichten(azure, zertifikat):
    azure.anmeldung = 401
    with pytest.raises(z.Zielfehler) as e:
        z.Azure(_angaben(zertifikat), "gw").pruefen()
    assert e.value.neu_verbinden


def test_zusicherung_ist_mit_dem_zertifikat_signiert(zertifikat):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    a = _angaben(zertifikat)
    tok = z.app_zusicherung(a["tenant"], a["app_id"], zertifikat, jetzt=1_800_000_000)
    kopf_b, inhalt_b, sig_b = tok.split(".")
    dek = lambda t: base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))  # noqa: E731
    kopf, inhalt = json.loads(dek(kopf_b)), json.loads(dek(inhalt_b))
    zert = x509.load_pem_x509_certificate(zertifikat.encode())
    zert.public_key().verify(dek(sig_b), f"{kopf_b}.{inhalt_b}".encode(), padding.PKCS1v15(), hashes.SHA256())
    assert kopf["x5t#S256"] == base64.urlsafe_b64encode(hashlib.sha256(zert.public_bytes(serialization.Encoding.DER)).digest()).rstrip(b"=").decode()
    assert kopf["alg"] == "RS256" and "x5t" not in kopf
    assert inhalt["aud"] == f"https://login.microsoftonline.com/{a['tenant']}/oauth2/v2.0/token"
    assert inhalt["iss"] == inhalt["sub"] == a["app_id"] and inhalt["exp"] - inhalt["nbf"] <= 600 and inhalt["jti"] and inhalt["iat"]


@pytest.mark.parametrize("feld,wert", [("konto", "Mit-Grossbuchstaben"), ("konto", "ab"), ("container", "../x"), ("container", "")])
def test_ungueltige_angaben_gehen_nie_ins_netz(azure, zertifikat, feld, wert):
    a = {**_angaben(zertifikat), feld: wert}
    with pytest.raises(z.Zielfehler):
        z.Azure(a, "gw").pruefen()
    assert not azure.aufrufe


# ── Einrichtung gegen nachgebautes Azure Resource Manager ──

def _arm_attrappe(protokoll):
    def antwort(req: httpx.Request):
        url, rumpf = str(req.url), json.loads(req.content or b"{}")
        protokoll.append((req.method, url, rumpf))
        if "/applications" in url and req.method == "GET":
            return httpx.Response(200, json={"value": []})
        if url.endswith("/applications") and req.method == "POST":
            return httpx.Response(201, json={"id": "obj1", "appId": "app1", "keyCredentials": [{"keyId": "k1"}]})
        if "/servicePrincipals" in url:
            return httpx.Response(200 if req.method == "GET" else 201, json={"value": [], "id": "sp1"})
        if "storageAccounts/" in url and req.method == "GET" and "blobServices" not in url:
            return httpx.Response(200, json={"properties": {"provisioningState": "Succeeded"}})
        if "resourceGroups/" in url and req.method == "GET":
            return httpx.Response(200, json={"location": "westeurope"})
        return httpx.Response(200, json={"id": "x"})
    return antwort


def test_einrichtung_vergibt_nur_ein_recht_nur_auf_den_container(monkeypatch):
    import azure_dns_app
    import azure_sicherung as a
    protokoll = []
    monkeypatch.setattr(azure_dns_app, "basisname", lambda: "Testgateway")
    monkeypatch.setattr(a, "rechte_belegen", lambda angaben, **kw: {"anlegen": True})
    azure_dns_app._vorgaenge["v1"] = {"arm": "arm", "graph": "graph", "tenant": "t1", "angelegt": 9e18,
                                      "abos": {"abo1": {}}}
    try:
        erg = a.anlegen("v1", "abo1", "rg-sicherung", "westeurope", KONTO, 120, {},
                        client=httpx.Client(transport=httpx.MockTransport(_arm_attrappe(protokoll))), warten=lambda _s: None)
    finally:
        azure_dns_app._vorgaenge.pop("v1", None)
    puts = {url.split("?")[0].split("management.azure.com")[-1]: rumpf for m, url, rumpf in protokoll if m == "PUT"}
    konto = f"/subscriptions/abo1/resourceGroups/rg-sicherung/providers/Microsoft.Storage/storageAccounts/{KONTO}"
    p = puts[konto]["properties"]
    assert p["supportsHttpsTrafficOnly"] and p["minimumTlsVersion"] == "TLS1_2"
    assert p["allowBlobPublicAccess"] is False and p["allowSharedKeyAccess"] is False
    assert puts[konto + "/blobServices/default"]["properties"]["deleteRetentionPolicy"] == {"enabled": True, "days": 14}
    regel = puts[konto + "/managementPolicies/default"]["properties"]["policy"]["rules"][0]["definition"]
    assert regel["actions"]["baseBlob"]["delete"]["daysAfterCreationGreaterThan"] == 120
    rolle = [r for k, r in puts.items() if "/roleDefinitions/" in k]
    assert len(rolle) == 1
    assert rolle[0]["properties"]["permissions"] == [{"actions": [], "notActions": [], "notDataActions": [],
                                                      "dataActions": ["Microsoft.Storage/storageAccounts/blobServices/containers/blobs/add/action"]}]
    zuweisung = [k for k in puts if "/roleAssignments/" in k]
    assert len(zuweisung) == 1 and zuweisung[0].startswith(konto + "/blobServices/default/containers/sicherungen/providers/")
    z = puts[zuweisung[0]]["properties"]
    assert z["principalId"] == "sp1" and z["principalType"] == "ServicePrincipal"
    assert z["roleDefinitionId"] == [k for k in puts if "/roleDefinitions/" in k][0]
    assert erg["konto"] == KONTO and erg["app_id"] == "app1" and "BEGIN" in erg["zertifikat"] and erg["tage"] == 120


def test_fremde_gleichnamige_app_wird_nicht_uebernommen(monkeypatch):
    import azure_dns_app
    import azure_sicherung as a
    protokoll = []
    basis = _arm_attrappe(protokoll)

    def antwort(req):
        if "/applications" in str(req.url) and req.method == "GET":
            return httpx.Response(200, json={"value": [{"id": "o9", "appId": "fremd"}]})
        return basis(req)
    monkeypatch.setattr(azure_dns_app, "basisname", lambda: "Testgateway")
    monkeypatch.setattr(a, "rechte_belegen", lambda angaben, **kw: {"anlegen": True})
    azure_dns_app._vorgaenge["v2"] = {"arm": "arm", "graph": "graph", "tenant": "t1", "angelegt": 9e18, "abos": {"abo1": {}}}
    try:
        with pytest.raises(a.Fehler, match="nicht zu dieser Installation"):
            a.anlegen("v2", "abo1", "rg", "westeurope", KONTO, 90, {"tenant": "t1", "app_id": "eigen"},
                      client=httpx.Client(transport=httpx.MockTransport(antwort)), warten=lambda _s: None)
    finally:
        azure_dns_app._vorgaenge.pop("v2", None)
    assert not [1 for m, url, _ in protokoll if m in ("PATCH", "POST") and "/applications" in url]


def test_erneuern_haengt_an_und_entfernt_am_tag_darauf(monkeypatch, zertifikat):
    import azure_sicherung as a
    from dns_provider import azure_einrichtung as ae
    from cryptography import x509
    rufe = []
    monkeypatch.setattr(a, "anzeigename", lambda: "Test - Sicherung")
    monkeypatch.setattr(ae, "schluessel_erneuern", lambda *x, **k: rufe.append("neu") or {"keyId": "k2"})
    monkeypatch.setattr(ae, "schluessel_entfernen", lambda *x, **k: rufe.append(("weg", x[5])))
    angaben = {**_angaben(zertifikat), "objekt_id": "o1", "key_id": "k1", "key_alt": {}}
    ablauf = x509.load_pem_x509_certificate(zertifikat.encode()).not_valid_after_utc.date()
    assert a.erneuern(angaben, ablauf - dt.timedelta(days=60)) is None and rufe == []
    tag = ablauf - dt.timedelta(days=20)
    neu = a.erneuern(angaben, tag)
    assert rufe == ["neu"] and neu["key_id"] == "k2" and neu["key_alt"] == {"key_id": "k1", "seit": tag.isoformat()}
    assert neu["zertifikat"] != zertifikat
    assert a.erneuern(neu, tag) is None                       # am selben Tag nicht entfernen
    danach = a.erneuern(neu, tag + dt.timedelta(days=1))
    assert rufe[-1] == ("weg", "k1") and danach["key_alt"] == {}
