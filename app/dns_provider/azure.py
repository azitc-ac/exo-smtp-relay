# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Alexander Zarenko / Alexander Zarenko IT Consulting (AZITC)
# Teil des gemeinsamen DNS-Provider-Katalogs — siehe __init__.py und KATALOG_VERSION.
"""Azure DNS über Azure Resource Manager (REST, api-version 2018-05-01).

Gegen ein echtes Azure erprobt am 03.12.2026 (Anmeldung app): Ausstellung über App-Registrierung mit Rolle nur
auf die Zone, Zertifikat ausgestellt, automatische Erneuerung an. Anmeldung ``managed`` (verwaltete Identität)
ist nicht erprobt. Die Aufrufe folgen dem Posh-ACME-Plugin Azure.ps1:

* Token: App-Registrierung mit Geheimnis (client_credentials gegen
  login.microsoftonline.com, Scope ``https://management.azure.com/.default``),
  App-Registrierung mit Zertifikat (Anmeldung ``zertifikat``: client_credentials
  mit ``client_assertion``, einem JWT, das mit dem eigenen privaten Schlüssel
  signiert ist) oder verwaltete Identität (IMDS ``169.254.169.254`` — nur auf
  einer Azure-VM). Den Schlüssel der Anmeldung ``zertifikat`` erzeugt und
  hinterlegt die Einrichtung (azure_einrichtung.py); er ist nicht von Hand
  einzutragen. Die Anmeldung ``zertifikat`` ist noch nicht gegen ein echtes
  Azure erprobt.
* Zonen: ``GET /subscriptions/{sub}[/resourceGroups/{rg}]/providers/Microsoft.Network/dnszones``.
* TXT: EIN Record-Set je Name mit mehreren Werten
  (``…/dnszones/{zone}/TXT/{relativer Name}``, ``properties.TXTRecords``).
  Anlegen = Set lesen, unseren Wert anhängen, mit ``If-Match: <etag>`` (bzw.
  ``If-None-Match: *`` bei neuem Set) schreiben. Entfernen = nur unseren Wert
  herausnehmen; ist danach nichts mehr übrig, das Set löschen.

Nötige Rolle: „DNS Zone Contributor“ auf der Zone bzw. Ressourcengruppe.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
import uuid
from urllib.parse import quote

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .basis import AnmeldungFehler, DnsProvider, DnsProviderFehler, Feld

ARM = "https://management.azure.com"
LOGIN = "https://login.microsoftonline.com"
IMDS = "http://169.254.169.254/metadata/identity/oauth2/token"
API_VERSION = "2018-05-01"
TTL = 60
ASSERTION_TYP = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
ANMELDUNGEN = ("app", "managed", "zertifikat")


# ── JWT mit dem eigenen Schlüssel (Anmeldung zertifikat, Besitznachweis) ─────
# Ohne JWT-Bibliothek: Kopf und Inhalt sind JSON, base64url ohne „=“, die Signatur
# kommt aus cryptography. Microsoft verlangt ausdrücklich, dass kein „=“ im Token steht.

def b64url(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode("ascii")


def jwt_signieren(kopf: dict, inhalt: dict, schluessel: rsa.RSAPrivateKey) -> str:
    """JWT bilden und signieren. ``kopf["alg"]`` bestimmt das Verfahren: PS256
    (RSA-PSS, MGF1-SHA-256, Salz 32 Byte, wie RFC 7518 3.5) oder RS256 (PKCS#1 v1.5)."""
    teil = (b64url(json.dumps(kopf, separators=(",", ":")).encode()) + "."
            + b64url(json.dumps(inhalt, separators=(",", ":")).encode()))
    if kopf.get("alg") == "PS256":
        pad = padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32)
    elif kopf.get("alg") == "RS256":
        pad = padding.PKCS1v15()
    else:
        raise ValueError(f"JWT: Verfahren {kopf.get('alg')!r} nicht vorgesehen")
    return teil + "." + b64url(schluessel.sign(teil.encode("ascii"), pad, hashes.SHA256()))


def pem_laden(pem: str) -> tuple[rsa.RSAPrivateKey, bytes]:
    """(privater Schlüssel, Zertifikat als DER) aus EINEM PEM-Text mit beiden Teilen.
    Wirft DnsProviderFehler ohne den Inhalt zu nennen."""
    roh = (pem or "").encode("ascii", "ignore")
    try:
        anfang = roh.index(b"-----BEGIN CERTIFICATE-----")
        zert = x509.load_pem_x509_certificate(roh[anfang:])
        schluessel = serialization.load_pem_private_key(roh, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise DnsProviderFehler("Azure DNS: Schlüssel und Zertifikat (PEM) unlesbar — "
                                "die Einrichtung erneut ausführen") from None
    if not isinstance(schluessel, rsa.RSAPrivateKey):
        raise DnsProviderFehler("Azure DNS: Schlüssel der Anmeldung zertifikat ist kein RSA-Schlüssel")
    return schluessel, zert.public_bytes(serialization.Encoding.DER)


def client_assertion(tenant: str, client_id: str, schluessel: rsa.RSAPrivateKey, cert_der: bytes,
                     jetzt: int | None = None, gueltig_s: int = 600) -> str:
    """Client-Assertion für client_credentials mit Zertifikat.

    Quelle: Microsoft Learn, „Microsoft identity platform certificate credentials“
    (learn.microsoft.com/entra/identity-platform/certificate-credentials, Stand 2025-01):
    Kopf alg RS256, typ JWT, ``x5t#S256`` = base64url des SHA-256 über das DER-Zertifikat;
    Claims aud = Token-Endpunkt des Tenants, iss = sub = Client-ID, jti, nbf, exp
    (5–10 min nach nbf), iat. RS256 am echten Tenant gemessen (05.12.2026); die Doku nennt
    PS256 als Empfehlung, RS256 nimmt Entra ebenso an."""
    jetzt = int(time.time()) if jetzt is None else int(jetzt)
    kopf = {"alg": "RS256", "typ": "JWT", "x5t#S256": b64url(hashlib.sha256(cert_der).digest())}
    inhalt = {"aud": f"{LOGIN}/{tenant}/oauth2/v2.0/token", "iss": client_id, "sub": client_id,
              "jti": str(uuid.uuid4()), "nbf": jetzt, "iat": jetzt, "exp": jetzt + gueltig_s}
    return jwt_signieren(kopf, inhalt, schluessel)


def token_formular(tenant: str, client_id: str, schluessel: rsa.RSAPrivateKey, cert_der: bytes,
                   scope: str) -> dict:
    """Formular für POST {LOGIN}/{tenant}/oauth2/v2.0/token mit Zertifikat."""
    return {"grant_type": "client_credentials", "client_id": client_id, "scope": scope,
            "client_assertion_type": ASSERTION_TYP,
            "client_assertion": client_assertion(tenant, client_id, schluessel, cert_der)}


class AzureProvider(DnsProvider):
    NAME = "azure"
    TITEL = "Azure DNS"
    VORBEREITET = False   # erprobt am 03.12.2026 gegen ein echtes Azure (Anmeldung app)
    FELDER = (
        Feld("subscription", "Subscription-ID"),
        Feld("resource_group", "Ressourcengruppe", pflicht=False,
             hinweis="leer = alle Zonen der Subscription"),
        Feld("zone", "Zone", pflicht=False, hinweis="leer = aus dem Namen ermitteln"),
        Feld("auth", "Anmeldung", auswahl=ANMELDUNGEN,
             hinweis="app = App-Registrierung mit Geheimnis, managed = verwaltete Identität (Azure-VM), "
                     "zertifikat = App-Registrierung mit Zertifikat (richtet die Einrichtung ein)"),
        Feld("tenant", "Tenant-ID", pflicht=False,
             hinweis="Tenant der Azure-Subscription mit der DNS-Zone; kann ein anderer sein als der "
                     "Microsoft-365-Tenant, an den die Post geht"),
        Feld("client_id", "Client-ID der App", pflicht=False,
             hinweis="bei managed optional: benutzerzugewiesene Identität"),
        Feld("client_secret", "Client-Geheimnis", geheim=True, pflicht=False),
        Feld("zertifikat", "Schlüssel und Zertifikat (PEM)", geheim=True, pflicht=False,
             hinweis="nur bei Anmeldung zertifikat; wird von der Einrichtung gesetzt"),
    )

    def __init__(self, werte: dict):
        werte = dict(werte)
        werte["auth"] = (str(werte.get("auth") or "app").strip().lower())
        super().__init__(werte)
        if self.werte["auth"] not in ANMELDUNGEN:
            raise DnsProviderFehler("Azure DNS: Anmeldung muss app, managed oder zertifikat sein")
        noetig = {"app": ("tenant", "client_id", "client_secret"),
                  "zertifikat": ("tenant", "client_id", "zertifikat")}.get(self.werte["auth"], ())
        fehlend = [f.titel for f in self.FELDER if f.schluessel in noetig and not self.werte[f.schluessel]]
        if fehlend:
            raise DnsProviderFehler(f"Azure DNS: Angabe fehlt — {', '.join(fehlend)}")
        self._token: str | None = None
        self._zonen_rg: dict[str, str] | None = None

    # ── Anmeldung ────────────────────────────────────────────────────────────

    def _kopf(self) -> dict:
        if self._token is None:
            with self._client() as c:
                if self.werte["auth"] == "managed":
                    params = {"api-version": "2018-02-01", "resource": f"{ARM}/"}
                    if self.werte["client_id"]:
                        params["client_id"] = self.werte["client_id"]
                    r = c.get(IMDS, params=params, headers={"Metadata": "true"})
                elif self.werte["auth"] == "zertifikat":
                    schluessel, cert_der = pem_laden(self.werte["zertifikat"])
                    r = c.post(f"{LOGIN}/{quote(self.werte['tenant'])}/oauth2/v2.0/token",
                               data=token_formular(self.werte["tenant"], self.werte["client_id"],
                                                   schluessel, cert_der, f"{ARM}/.default"))
                else:
                    r = c.post(f"{LOGIN}/{quote(self.werte['tenant'])}/oauth2/v2.0/token", data={
                        "grant_type": "client_credentials", "client_id": self.werte["client_id"],
                        "client_secret": self.werte["client_secret"], "scope": f"{ARM}/.default"})
            if r.status_code in (400, 401, 403):
                raise self._fehler(AnmeldungFehler, f"Azure DNS: Anmeldung abgelehnt (HTTP {r.status_code}) "
                                                    f"{(r.text or '')[:300]}")
            self._antwort_pruefen(r, "Anmeldung")
            try:
                self._token = r.json()["access_token"]
            except (ValueError, KeyError) as exc:
                raise DnsProviderFehler(f"Azure DNS: keine Token-Antwort ({type(exc).__name__})")
        return {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}

    def geheimnisse(self) -> list[str]:
        g = super().geheimnisse()
        if self._token:
            g.append(self._token)
        return g

    # ── Zonen ────────────────────────────────────────────────────────────────

    def _basis(self, rg: str | None = None) -> str:
        p = f"{ARM}/subscriptions/{quote(self.werte['subscription'])}"
        rg = rg if rg is not None else self.werte["resource_group"]
        if rg:
            p += f"/resourceGroups/{quote(rg)}"
        return p + "/providers/Microsoft.Network/dnszones"

    def _alle_zonen(self) -> dict[str, str]:
        if self._zonen_rg is None:
            zonen: dict[str, str] = {}
            url = f"{self._basis()}?api-version={API_VERSION}"
            with self._client() as c:
                while url:
                    r = c.get(url, headers=self._kopf())
                    self._antwort_pruefen(r, "Zonen abfragen")
                    daten = r.json()
                    for z in daten.get("value") or []:
                        # id: /subscriptions/…/resourceGroups/<rg>/providers/…
                        teile = str(z.get("id", "")).split("/")
                        rg = teile[teile.index("resourceGroups") + 1] if "resourceGroups" in teile else ""
                        zonen[str(z["name"]).strip(".").lower()] = rg
                    url = daten.get("nextLink") or ""
            self._zonen_rg = zonen
        return self._zonen_rg

    def _zonen(self) -> list[str]:
        return sorted(self._alle_zonen())

    def _set_url(self, name: str) -> str:
        zone = self.werte["zone"].strip(".").lower() or self.zone_fuer(name)
        rg = self.werte["resource_group"] or self._alle_zonen().get(zone, "")
        if not rg:
            raise DnsProviderFehler(f"Azure DNS: Ressourcengruppe der Zone {zone} unbekannt")
        if not name.endswith("." + zone) and name != zone:
            raise DnsProviderFehler(f"Azure DNS: {name} liegt nicht in der Zone {zone}")
        rel = name[: -len(zone) - 1] if name != zone else "@"
        return f"{self._basis(rg)}/{quote(zone)}/TXT/{quote(rel)}?api-version={API_VERSION}"

    # ── TXT ──────────────────────────────────────────────────────────────────

    def _lesen(self, url: str) -> tuple[list[list[str]], str | None]:
        with self._client() as c:
            r = c.get(url, headers=self._kopf())
        if r.status_code == 404:
            return [], None
        self._antwort_pruefen(r, "TXT-Set lesen")
        d = r.json()
        werte = [list(t.get("value") or []) for t in (d.get("properties") or {}).get("TXTRecords") or []]
        return werte, d.get("etag")

    def _txt_anlegen(self, name: str, wert: str) -> None:
        url = self._set_url(name)
        werte, etag = self._lesen(url)
        if any("".join(w) == wert for w in werte):
            return
        werte.append([wert])
        kopf = self._kopf() | ({"If-Match": etag} if etag else {"If-None-Match": "*"})
        with self._client() as c:
            r = c.put(url, headers=kopf, json={"properties": {"TTL": TTL, "TXTRecords":
                                                               [{"value": w} for w in werte]}})
        self._antwort_pruefen(r, "TXT-Set schreiben")

    def _txt_entfernen(self, name: str, wert: str) -> None:
        url = self._set_url(name)
        werte, etag = self._lesen(url)
        rest = [w for w in werte if "".join(w) != wert]
        if len(rest) == len(werte):
            return
        kopf = self._kopf() | ({"If-Match": etag} if etag else {})
        with self._client() as c:
            if rest:
                r = c.put(url, headers=kopf, json={"properties": {"TTL": TTL, "TXTRecords":
                                                                   [{"value": w} for w in rest]}})
            else:
                r = c.delete(url, headers=kopf)
        self._antwort_pruefen(r, "TXT-Set schreiben")
