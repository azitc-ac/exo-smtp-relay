"""Wohin die automatische Sicherung geht: Ordner, OneDrive, Dropbox, Azure.

Jedes Ziel kann dasselbe: `pruefen`, `hochladen` (und belegen, dass die Datei vollständig dort liegt), `liste`, `holen`, `loeschen`.

ANMELDUNG. OneDrive und Dropbox laufen über je eine öffentliche App ohne Geheimnis (PKCE). Der Prüfwert bleibt auf diesem Server, der
Code aus dem Browser nützt ohne ihn niemandem. Dauerzugang und Erneuern laufen direkt zwischen diesem Server und dem Anbieter.
Die App sieht nur ihren eigenen Ordner, nie die übrigen Dateien.

Ein `Zielfehler` trägt einen Satz für den Administrator. `neu_verbinden` heißt: Der Zugang gilt nicht mehr, ein neuer Versuch hilft nicht.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import time
import urllib.parse
import uuid
from pathlib import Path

import httpx

log = logging.getLogger("sicherung_ziele")
APP_ORDNER = "EXO Signature Sicherung"
STUECK = 10 * 1024 * 1024                    # OneDrive verlangt Vielfache von 320 KiB, Dropbox von 4 MiB bei gleichzeitigen Teilen
VERSUCHE = 5
# Feste Seite, die den Code zum Kopieren zeigt. Er kommt hinter „#“ an und erreicht damit keinen Server. Microsofts eigene
# Seite dafür (…/oauth2/nativeclient) leitet nach drei Sekunden weiter, der Code ist dann weg.
_RUECKSPRUNG = "https://exogateway.zarenko.net/verbunden"
_GRAPH = "https://graph.microsoft.com/v1.0"
_DBX_API, _DBX_INHALT = "https://api.dropboxapi.com/2", "https://content.dropboxapi.com/2"

ANBIETER = {
    "onedrive": {"name": "OneDrive", "client_id": "548f8ecb-3325-477f-8a6f-b4d52dceb1e7",
                 "anmelden": "https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize",
                 "token": "https://login.microsoftonline.com/organizations/oauth2/v2.0/token",
                 "zusatz": {"redirect_uri": _RUECKSPRUNG, "response_mode": "fragment", "scope": "offline_access Files.ReadWrite.AppFolder", "prompt": "select_account"}},
    "dropbox": {"name": "Dropbox", "client_id": "nwzpl7kd8d6a6hw", "anmelden": "https://www.dropbox.com/oauth2/authorize",
                "token": "https://api.dropboxapi.com/oauth2/token", "zusatz": {"token_access_type": "offline"}},
}


def tls_pruefung():
    """Womit das Zertifikat der Gegenstelle geprüft wird. Eine Anwendung mit eigenem Vertrauensspeicher ersetzt die Funktion."""
    return True


class Zielfehler(RuntimeError):
    def __init__(self, text: str, neu_verbinden: bool = False):
        super().__init__(text)
        self.neu_verbinden = neu_verbinden


def sha256_datei(pfad: Path) -> str:
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


# ── Anmeldung ohne Geheimnis ─────────────────────────────────────────────────

def anmeldung_beginnen(art: str) -> tuple[str, str]:
    """(Adresse für den Browser, Prüfwert). Der Prüfwert bleibt hier und wird beim Einlösen gebraucht."""
    a = ANBIETER[art]
    pruefwert = secrets.token_urlsafe(64)[:86]
    ableitung = base64.urlsafe_b64encode(hashlib.sha256(pruefwert.encode()).digest()).rstrip(b"=").decode()
    return a["anmelden"] + "?" + urllib.parse.urlencode({
        "client_id": a["client_id"], "response_type": "code", "code_challenge_method": "S256", "code_challenge": ableitung, **a["zusatz"]}), pruefwert


def code_aus(eingabe: str) -> str:
    """Der Code selbst oder die ganze Adresse, auf der die Anmeldung endet."""
    t = (eingabe or "").strip()
    if "://" not in t:
        return t
    adresse = urllib.parse.urlparse(t)
    angaben = urllib.parse.parse_qs(adresse.query or adresse.fragment)
    if angaben.get("error"):
        raise Zielfehler("Die Anmeldung wurde abgebrochen oder abgelehnt. Es wurde nichts verbunden.")
    return (angaben.get("code") or [""])[0]


def _grund(r: httpx.Response) -> str:
    """Fehlerkennung und erster Satz des Anbieters fürs Protokoll. Code und Zugang stehen dort nicht."""
    try:
        d = r.json()
        return f"{d.get('error')}: {str(d.get('error_description') or '').splitlines()[0] if d.get('error_description') else ''}"[:300]
    except (ValueError, AttributeError):
        return "ohne Angabe"


def _token(art: str, angaben: dict) -> dict:
    a = ANBIETER[art]
    try:
        r = httpx.post(a["token"], data={"client_id": a["client_id"], **angaben}, timeout=60, verify=tls_pruefung())
    except httpx.HTTPError as exc:
        raise Zielfehler(f"{a['name']} ist nicht erreichbar.") from exc
    if r.status_code >= 500 or r.status_code == 429:
        raise Zielfehler(f"{a['name']} nimmt gerade keine Anmeldung an (HTTP {r.status_code}).")
    if r.status_code != 200:
        log.warning("%s lehnt die Anmeldung ab (HTTP %d): %s", a["name"], r.status_code, _grund(r))
        raise Zielfehler(f"{a['name']} hat den Zugang abgelehnt. Verbinde das Ziel neu.", neu_verbinden=True)
    return r.json()


def anmeldung_abschliessen(art: str, eingabe: str, pruefwert: str) -> str:
    """Code einlösen → Dauerzugang."""
    code = code_aus(eingabe)
    if not code or not pruefwert:
        raise Zielfehler("Der Code fehlt. Beginne die Anmeldung noch einmal und füge ein, was danach im Browser steht.")
    mehr = {"redirect_uri": _RUECKSPRUNG} if art == "onedrive" else {}
    dauer = _token(art, {"grant_type": "authorization_code", "code": code, "code_verifier": pruefwert, **mehr}).get("refresh_token") or ""
    if not dauer:
        raise Zielfehler("Der Anbieter hat keinen dauerhaften Zugang erteilt. Verbinde das Ziel neu.", neu_verbinden=True)
    return dauer


# ── Ordner ───────────────────────────────────────────────────────────────────

class Ordner:
    """Ein Verzeichnis auf diesem Server, sinnvoll nur als eingehängte Netzfreigabe oder zweite Platte."""
    art = "ordner"

    def __init__(self, pfad: str, geraet: str, daten: Path):
        self.basis, self.daten = Path(pfad or "/nicht-eingetragen"), daten
        self.ordner = self.basis / geraet

    def pruefen(self) -> None:
        if not self.basis.is_absolute() or not self.basis.is_dir():
            raise Zielfehler(f"Den Ordner {self.basis} gibt es nicht. Ist die Freigabe eingehängt?")
        if self.basis.stat().st_dev == self.daten.stat().st_dev:
            raise Zielfehler(f"Der Ordner {self.basis} liegt auf derselben Platte wie die Daten. Fällt sie aus, ist auch die Sicherung weg.")
        try:
            self.ordner.mkdir(mode=0o700, exist_ok=True)
        except OSError as exc:
            raise Zielfehler(f"In den Ordner {self.basis} darf nicht geschrieben werden.") from exc

    def hochladen(self, datei: Path, name: str) -> None:
        self.pruefen()
        ziel, tmp = self.ordner / name, self.ordner / (name + ".teil")
        try:
            shutil.copyfile(datei, tmp)
            tmp.chmod(0o600)
            with open(tmp, "r+b") as f:                              # Windows: fsync nur über ein Schreib-Handle
                os.fsync(f.fileno())
            if sha256_datei(tmp) != sha256_datei(datei):
                raise Zielfehler("Die Sicherung kam im Ordner nicht unversehrt an.")
            tmp.replace(ziel)
        except OSError as exc:
            raise Zielfehler(f"Die Sicherung ließ sich nicht in den Ordner schreiben: {exc.strerror or exc}") from exc
        finally:
            tmp.unlink(missing_ok=True)

    def liste(self) -> dict[str, int]:
        self.pruefen()
        return {f.name: f.stat().st_size for f in self.ordner.iterdir() if f.is_file() and not f.name.endswith(".teil")}

    def holen(self, name: str, ziel: Path) -> None:
        self.pruefen()
        shutil.copyfile(self.ordner / Path(name).name, ziel)

    def loeschen(self, name: str) -> None:
        (self.ordner / Path(name).name).unlink(missing_ok=True)


# ── Gemeinsames der beiden Anbieter ──────────────────────────────────────────

class _Online:
    """`zugang` ist der Dauerzugang; ändert ihn der Anbieter beim Erneuern, bekommt `merken` den neuen."""
    art = ""

    def __init__(self, zugang: str, geraet: str, merken=lambda neu: None):
        self.dauer, self.geraet, self.merken = zugang, geraet, merken
        self._kurz, self._bis = "", 0.0

    @property
    def name(self) -> str:
        return ANBIETER[self.art]["name"]

    def _kopf(self) -> dict:
        if not self._kurz or time.time() > self._bis:
            if not self.dauer:
                raise Zielfehler(f"{self.name} ist nicht verbunden.", neu_verbinden=True)
            a = _token(self.art, {"grant_type": "refresh_token", "refresh_token": self.dauer})
            self._kurz, self._bis = a["access_token"], time.time() + int(a.get("expires_in") or 3600) - 300
            if a.get("refresh_token") and a["refresh_token"] != self.dauer:
                self.dauer = a["refresh_token"]
                self.merken(self.dauer)
        return {"Authorization": "Bearer " + self._kurz}

    def _ruf(self, methode: str, url: str, *, anmelden: bool = True, erlaubt: tuple[int, ...] = (), kopf: dict | None = None, **mehr) -> httpx.Response:
        """Ein Aufruf mit Wiederholung bei Netzfehler, 429 und 5xx. `kopf` wird je Versuch neu mit der Anmeldung verbunden."""
        for versuch in range(VERSUCHE):
            warten = 2.0 ** versuch
            try:
                r = httpx.request(methode, url, headers={**(self._kopf() if anmelden else {}), **(kopf or {})}, timeout=300, verify=tls_pruefung(), **mehr)
            except httpx.HTTPError as exc:
                if versuch == VERSUCHE - 1:
                    raise Zielfehler(f"{self.name} ist nicht erreichbar.") from exc
            else:
                if r.status_code < 300 or r.status_code in erlaubt:
                    return r
                if r.status_code == 401 and anmelden and versuch == 0:
                    self._kurz, warten = "", 0.0
                elif r.status_code not in (429, 500, 502, 503, 504) or versuch == VERSUCHE - 1:
                    raise self._fehler(r)
                elif (nach := r.headers.get("Retry-After", "")).isdigit():
                    warten = min(float(nach), 120.0)
            time.sleep(warten)
        raise Zielfehler(f"{self.name} antwortet nicht.")

    def _fehler(self, r: httpx.Response) -> Zielfehler:
        text = r.text[:2000]
        if r.status_code == 507 or "insufficient_space" in text or "quotaLimitReached" in text:
            return Zielfehler(f"Bei {self.name} ist kein Platz mehr. Schaffe Platz oder kürze die Aufbewahrung.")
        if r.status_code == 401:
            return Zielfehler(f"{self.name} hat den Zugang abgelehnt. Verbinde das Ziel neu.", neu_verbinden=True)
        return Zielfehler(f"{self.name} meldet einen Fehler (HTTP {r.status_code}).")

    def _stuecke(self, datei: Path):
        with open(datei, "rb") as f:
            ab = 0
            while block := f.read(STUECK):
                yield ab, block
                ab += len(block)


class Dropbox(_Online):
    art = "dropbox"

    def _api(self, was: str, angaben: dict | None, erlaubt: tuple[int, ...] = ()) -> httpx.Response:
        return self._ruf("POST", f"{_DBX_API}/{was}", kopf={"Content-Type": "application/json"}, content=json.dumps(angaben), erlaubt=erlaubt)

    def _inhalt(self, was: str, angaben: dict, daten: bytes = b"") -> httpx.Response:
        return self._ruf("POST", f"{_DBX_INHALT}/{was}", content=daten,
                         kopf={"Content-Type": "application/octet-stream", "Dropbox-API-Arg": json.dumps(angaben)})

    @staticmethod
    def pruefsumme(datei: Path) -> str:
        """`content_hash` von Dropbox: SHA-256 über die SHA-256 der Blöcke zu 4 MiB."""
        gesamt = hashlib.sha256()
        with open(datei, "rb") as f:
            while block := f.read(4 * 1024 * 1024):
                gesamt.update(hashlib.sha256(block).digest())
        return gesamt.hexdigest()

    def pruefen(self) -> None:
        self._api("users/get_space_usage", None)

    def freier_platz(self) -> int | None:
        a = self._api("users/get_space_usage", None).json()
        zugeteilt = (a.get("allocation") or {}).get("allocated")
        return None if zugeteilt is None else max(0, zugeteilt - int(a.get("used") or 0))

    def hochladen(self, datei: Path, name: str) -> None:
        groesse = datei.stat().st_size
        frei = self.freier_platz()
        if frei is not None and frei < groesse:
            raise Zielfehler(f"In deiner Dropbox sind nur {frei // 2**20} MB frei, die Sicherung braucht {groesse // 2**20 + 1} MB.")
        sitzung = self._inhalt("files/upload_session/start", {"close": False}).json()["session_id"]
        ab = 0
        for ab, block in self._stuecke(datei):
            self._inhalt("files/upload_session/append_v2", {"cursor": {"session_id": sitzung, "offset": ab}, "close": False}, block)
            ab += len(block)
        a = self._inhalt("files/upload_session/finish", {"cursor": {"session_id": sitzung, "offset": ab},
                                                         "commit": {"path": f"/{self.geraet}/{name}", "mode": "overwrite", "mute": True}}).json()
        if a.get("content_hash") != self.pruefsumme(datei):
            raise Zielfehler("Die Sicherung kam bei Dropbox nicht unversehrt an.")

    def liste(self) -> dict[str, int]:
        r = self._api("files/list_folder", {"path": f"/{self.geraet}"}, erlaubt=(409,))
        if r.status_code == 409:                                      # den Ordner gibt es erst nach der ersten Sicherung
            return {}
        aus, a = {}, r.json()
        while True:
            aus |= {e["name"]: int(e.get("size") or 0) for e in a.get("entries") or [] if e.get(".tag") == "file"}
            if not a.get("has_more"):
                return aus
            a = self._api("files/list_folder/continue", {"cursor": a["cursor"]}).json()

    def holen(self, name: str, ziel: Path) -> None:
        with httpx.stream("POST", f"{_DBX_INHALT}/files/download", timeout=300, verify=tls_pruefung(),
                          headers={**self._kopf(), "Dropbox-API-Arg": json.dumps({"path": f"/{self.geraet}/{name}"})}) as r:
            _abspeichern(self, r, ziel)

    def loeschen(self, name: str) -> None:
        self._api("files/delete_v2", {"path": f"/{self.geraet}/{name}"}, erlaubt=(409,))


class OneDrive(_Online):
    art = "onedrive"

    def _pfad(self, name: str = "") -> str:
        teile = "/".join(urllib.parse.quote(t, safe="") for t in (self.geraet, name) if t)
        return f"{_GRAPH}/me/drive/special/approot:/{teile}:"

    def pruefen(self) -> None:
        self._ruf("GET", f"{_GRAPH}/me/drive/special/approot")

    def hochladen(self, datei: Path, name: str) -> None:
        groesse = datei.stat().st_size
        a = self._ruf("POST", self._pfad(name) + "/createUploadSession", json={"item": {"@microsoft.graph.conflictBehavior": "replace"}}).json()
        ergebnis: dict = {}
        for ab, block in self._stuecke(datei):
            # Die Adresse trägt den Zugang selbst, mit Anmeldung lehnt Microsoft ab.
            r = self._ruf("PUT", a["uploadUrl"], anmelden=False, content=block,
                          kopf={"Content-Range": f"bytes {ab}-{ab + len(block) - 1}/{groesse}"})
            if r.status_code in (200, 201):
                ergebnis = r.json()
        if ergebnis.get("size") != groesse:
            raise Zielfehler("Die Sicherung kam bei OneDrive nicht vollständig an.")
        # OneDrive nennt je nach Konto andere Prüfsummen. Zurückholen und vergleichen gilt immer.
        zurueck = datei.with_name(datei.name + ".zurueck")
        try:
            self.holen(name, zurueck)
            if sha256_datei(zurueck) != sha256_datei(datei):
                raise Zielfehler("Die Sicherung kam bei OneDrive nicht unversehrt an.")
        finally:
            zurueck.unlink(missing_ok=True)

    def liste(self) -> dict[str, int]:
        url, aus = self._pfad() + "/children?$select=name,size,file&$top=200", {}
        while url:
            r = self._ruf("GET", url, erlaubt=(404,))
            if r.status_code == 404:
                return aus
            a = r.json()
            aus |= {e["name"]: int(e.get("size") or 0) for e in a.get("value") or [] if "file" in e}
            url = a.get("@odata.nextLink")
        return aus

    def holen(self, name: str, ziel: Path) -> None:
        with httpx.stream("GET", self._pfad(name) + "/content", headers=self._kopf(), timeout=300, verify=tls_pruefung(), follow_redirects=True) as r:
            _abspeichern(self, r, ziel)

    def loeschen(self, name: str) -> None:
        self._ruf("DELETE", self._pfad(name).rstrip(":"), erlaubt=(404,))


def _abspeichern(z: _Online, r: httpx.Response, ziel: Path) -> None:
    if r.status_code != 200:
        r.read()
        raise z._fehler(r)
    with open(ziel, "wb") as f:
        if hasattr(os, "fchmod"):                                   # Windows kennt kein fchmod und keine Rechte 600
            os.fchmod(f.fileno(), 0o600)
        for block in r.iter_bytes(1 << 20):
            f.write(block)


# ── Azure Blob Storage: nur anlegen, nie lesen, auflisten, überschreiben oder löschen ──────────────

# Aus: Ziel nicht wählbar, Einrichtung nicht erreichbar, eine eingerichtete Sicherung scheitert sichtbar (sicherung.ziel_von).
AZURE_FREI = False

AZURE_HOECHSTENS = 5000 * 1024 * 1024        # Put Blob in einem Aufruf (ab x-ms-version 2019-12-12)
_AZURE_VERSION = "2021-08-06"
_AZURE_SCOPE = "https://storage.azure.com/.default"
_LOGIN = "https://login.microsoftonline.com"


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def app_zusicherung(tenant: str, app_id: str, zertifikat_pem: str, jetzt: int | None = None) -> str:
    """Signierte Zusicherung (client_assertion) einer App mit Zertifikat, für den Abruf eines Zugangs ohne Geheimnis.
    RS256, `x5t#S256` = SHA-256 über das DER-Zertifikat, aud = Token-Endpunkt v2.0, iss = sub = Client-ID, jti, nbf, iat,
    exp 10 Minuten nach nbf (Microsoft Learn, Entra „certificate credentials“; dieselbe Form wie
    dns_provider.azure.client_assertion). Steht hier selbst, damit dieses Modul ohne dns_provider auskommt."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    pem = zertifikat_pem.encode() if isinstance(zertifikat_pem, str) else zertifikat_pem
    schluessel = serialization.load_pem_private_key(pem, password=None)
    zert = x509.load_pem_x509_certificate(pem)
    jetzt = int(time.time()) if jetzt is None else jetzt
    kopf = {"alg": "RS256", "typ": "JWT", "x5t#S256": _b64url(zert.fingerprint(hashes.SHA256()))}
    inhalt = {"aud": f"{_LOGIN}/{tenant}/oauth2/v2.0/token", "iss": app_id, "sub": app_id, "jti": str(uuid.uuid4()),
              "nbf": jetzt, "iat": jetzt, "exp": jetzt + 600}
    teil = _b64url(json.dumps(kopf, separators=(",", ":")).encode()) + "." + _b64url(json.dumps(inhalt, separators=(",", ":")).encode())
    return teil + "." + _b64url(schluessel.sign(teil.encode(), padding.PKCS1v15(), hashes.SHA256()))


class Azure:
    """Ein Container in einem Speicherkonto. Die App des Servers hat dort nur das Recht, neue Dateien anzulegen
    (`…/blobs/add/action`). Aufräumen übernimmt die Löschregel des Speicherkontos, Prüfen die Prüfsumme beim Anlegen:
    Azure lehnt mit 400 ab, wenn `Content-MD5` nicht zum Inhalt passt. Zurücklesen geht absichtlich nicht.

    `angaben`: konto, container, tenant, app_id, zertifikat (Schlüssel und Zertifikat als PEM), tage (Löschregel)."""
    art = "azure"
    name = "Azure"
    auflistbar = False

    def __init__(self, angaben: dict, geraet: str):
        self.a, self.geraet = dict(angaben or {}), geraet
        self._kurz, self._bis = "", 0.0

    def _container(self) -> str:
        konto, container = self.a.get("konto") or "", self.a.get("container") or ""
        if not re.fullmatch(r"[a-z0-9]{3,24}", konto) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])?", container):
            raise Zielfehler("Azure ist nicht eingerichtet.", neu_verbinden=True)
        return f"https://{konto}.blob.core.windows.net/{container}"

    def _adresse(self, name: str) -> str:
        return self._container() + "/" + "/".join(urllib.parse.quote(t, safe="") for t in (self.geraet, name))

    def _kopf(self) -> dict:
        if not self._kurz or time.time() > self._bis:
            if not all(self.a.get(k) for k in ("tenant", "app_id", "zertifikat")):
                raise Zielfehler("Azure ist nicht eingerichtet.", neu_verbinden=True)
            try:
                r = httpx.post(f"{_LOGIN}/{self.a['tenant']}/oauth2/v2.0/token", timeout=60, verify=tls_pruefung(), data={
                    "client_id": self.a["app_id"], "grant_type": "client_credentials", "scope": _AZURE_SCOPE,
                    "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                    "client_assertion": app_zusicherung(self.a["tenant"], self.a["app_id"], self.a["zertifikat"])})
            except httpx.HTTPError as exc:
                raise Zielfehler("Die Anmeldung bei Microsoft ist nicht erreichbar.") from exc
            if r.status_code != 200:
                log.warning("Azure lehnt die Anmeldung der App ab (HTTP %d): %s", r.status_code, _grund(r))
                raise Zielfehler("Microsoft hat die Anmeldung der Sicherungs-App abgelehnt. Ist ihr Zertifikat abgelaufen? "
                                 "Richte Azure neu ein.", neu_verbinden=r.status_code in (400, 401))
            a = r.json()
            self._kurz, self._bis = a["access_token"], time.time() + int(a.get("expires_in") or 3600) - 300
        return {"Authorization": "Bearer " + self._kurz, "x-ms-version": _AZURE_VERSION}

    def _fehler(self, r: httpx.Response) -> Zielfehler:
        code = r.headers.get("x-ms-error-code", "")
        if r.status_code == 403:
            return Zielfehler(f"Azure verweigert das Anlegen der Sicherung ({code or 'HTTP 403'}). "
                              "Prüfe die Rolle der App und den Netzwerkzugriff des Speicherkontos.")
        if r.status_code == 404:
            return Zielfehler("Den Container in Azure gibt es nicht mehr. Richte Azure neu ein.", neu_verbinden=True)
        if r.status_code == 409:
            return Zielfehler("In Azure liegt schon eine Sicherung mit diesem Namen. Sie wird nicht überschrieben.")
        if r.status_code == 400 and code == "Md5Mismatch":
            return Zielfehler("Die Sicherung kam bei Azure nicht unversehrt an.")
        return Zielfehler(f"Azure meldet einen Fehler (HTTP {r.status_code}{', ' + code if code else ''}).")

    def _anlegen(self, name: str, inhalt, laenge: int, md5: str) -> httpx.Response:
        """Put Blob mit Wiederholung bei Netzfehler, 429 und 5xx. `inhalt`: Bytes oder eine offene Datei."""
        for versuch in range(VERSUCHE):
            try:
                if hasattr(inhalt, "seek"):
                    inhalt.seek(0)
                r = httpx.put(self._adresse(name), content=inhalt, timeout=600, verify=tls_pruefung(), headers={
                    **self._kopf(), "x-ms-blob-type": "BlockBlob", "Content-MD5": md5, "Content-Length": str(laenge),
                    "Content-Type": "application/octet-stream"})
            except httpx.HTTPError as exc:
                if versuch == VERSUCHE - 1:
                    raise Zielfehler("Azure ist nicht erreichbar.") from exc
            else:
                if r.status_code not in (429, 500, 502, 503, 504) or versuch == VERSUCHE - 1:
                    return r
            time.sleep(2.0 ** versuch)
        raise Zielfehler("Azure antwortet nicht.")

    def pruefen(self) -> None:
        self._container()
        self._kopf()

    def hochladen(self, datei: Path, name: str) -> None:
        groesse = datei.stat().st_size
        if groesse > AZURE_HOECHSTENS:
            raise Zielfehler(f"Die Sicherung ist mit {groesse // 2**20} MB größer, als Azure in einem Stück annimmt "
                             f"({AZURE_HOECHSTENS // 2**20} MB).")
        h = hashlib.md5(usedforsecurity=False)
        with open(datei, "rb") as f:
            while block := f.read(1 << 20):
                h.update(block)
        with open(datei, "rb") as f:
            r = self._anlegen(name, f, groesse, base64.b64encode(h.digest()).decode())
        if r.status_code != 201:
            raise self._fehler(r)

    def liste(self) -> dict[str, int]:
        raise Zielfehler("Azure lässt das Auflisten absichtlich nicht zu.")

    def holen(self, name: str, ziel: Path) -> None:
        raise Zielfehler("Azure lässt das Lesen absichtlich nicht zu. Lade die Sicherung im Azure-Portal herunter und spiele sie "
                         "unter „Backup wiederherstellen“ ein.")

    def loeschen(self, name: str) -> None:
        raise Zielfehler("Azure lässt das Löschen absichtlich nicht zu, das übernimmt die Löschregel des Speicherkontos.")

    def rechte_pruefen(self) -> dict[str, bool]:
        """Belegt das Recht „nur anlegen“: Anlegen muss gehen, Überschreiben, Lesen, Auflisten und Löschen müssen scheitern.
        → {schritt: wie erwartet}. Die Probedatei räumt die Löschregel weg."""
        name = f"rechteprobe-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}.txt"
        inhalt = f"Rechteprobe {self.geraet}\n".encode()
        md5 = base64.b64encode(hashlib.md5(inhalt, usedforsecurity=False).digest()).decode()
        erg = {"anlegen": self._anlegen(name, inhalt, len(inhalt), md5).status_code == 201}
        erg["ueberschreiben"] = self._anlegen(name, inhalt, len(inhalt), md5).status_code in (403, 409)
        abweisung = {401, 403, 404}                                       # 404: Ohne Leserecht verrät Azure nicht, dass es die Datei gibt
        for schritt, methode, url in (("lesen", "GET", self._adresse(name)), ("loeschen", "DELETE", self._adresse(name)),
                                      ("auflisten", "GET", self._container() + "?restype=container&comp=list")):
            try:
                r = httpx.request(methode, url, headers=self._kopf(), timeout=60, verify=tls_pruefung())
                erg[schritt] = r.status_code in abweisung
            except httpx.HTTPError:
                erg[schritt] = False
        return erg
