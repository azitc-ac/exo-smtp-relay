"""Zugang der eigenen App für „Port 587 mit OAuth“ bei der App-Anmeldung (ClientCredentials).

Die App für den Rückweg ist eine EIGENE App-Registrierung, getrennt von der Exchange-App der Einrichtung. Die
interaktiven Anmeldearten (Browser, Gerätecode) laufen als öffentlicher Client ohne Zertifikat und ohne Secret; nur die
App-Anmeldung braucht ein Zertifikat ODER ein Secret. Beides liegt ausschließlich in der Geheimablage
(`geheimspeicher`), nie in den Einstellungen, im Backup oder im Protokoll.

* Zertifikat: wird hier erzeugt (RSA 2048, selbstsigniert); der private Teil bleibt in der Geheimablage, der öffentliche Teil
  (.cer) wird in Entra bei der App hochgeladen.
* Secret: vom Betreiber in Entra erzeugt und hier einmal eingetragen; die Oberfläche zeigt es nie wieder.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging

import geheimspeicher
import settings_store

log = logging.getLogger("relay.oauth_app")

ZERTIFIKAT_NAME = "OAUTH_APP_ZERTIFIKAT"
SECRET_NAME = "OAUTH_APP_" + "SECRET"
CN = "EXO SMTP Relay OAuth"
GUELTIG_TAGE = 730


def verfahren() -> str:
    """„zertifikat“ (Vorgabe) oder „secret“."""
    v = (settings_store.get("OAUTH_APP_AUTH") or "zertifikat").strip()
    return v if v in ("zertifikat", "secret") else "zertifikat"


def _zertifikat_laden():
    """→ (Schlüssel-PEM, Zertifikat) oder None."""
    from cryptography import x509
    roh = geheimspeicher.lesen(ZERTIFIKAT_NAME)
    if not roh:
        return None
    daten = json.loads(roh)
    return daten["schluessel_pem"], x509.load_pem_x509_certificate(daten["zertifikat_pem"].encode())


def zertifikat_erzeugen(tage: int = GUELTIG_TAGE) -> dict:
    """Neues Zertifikat anlegen und ersetzen (das alte ist danach ungültig; das neue .cer muss in Entra hochgeladen werden)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, CN)])
    jetzt = _dt.datetime.now(_dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(jetzt - _dt.timedelta(minutes=5)).not_valid_after(jetzt + _dt.timedelta(days=tage))
            .sign(key, hashes.SHA256()))
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    geheimspeicher.schreiben(ZERTIFIKAT_NAME, json.dumps(
        {"schluessel_pem": pem, "zertifikat_pem": cert.public_bytes(serialization.Encoding.PEM).decode()}))
    log.info("Zertifikat der OAuth-App erzeugt (gültig bis %s)", cert.not_valid_after_utc.date())
    return zertifikat_info()


def zertifikat_info() -> dict:
    try:
        geladen = _zertifikat_laden()
    except Exception as exc:                                       # noqa: BLE001
        return {"vorhanden": False, "fehler": str(exc)}
    if not geladen:
        return {"vorhanden": False}
    from cryptography.hazmat.primitives import hashes
    _, cert = geladen
    return {"vorhanden": True, "thumbprint": cert.fingerprint(hashes.SHA1()).hex().upper(),
            "not_after": cert.not_valid_after_utc.isoformat()}


def zertifikat_cer() -> bytes | None:
    """Öffentlicher Teil als DER — zum Hochladen in Entra."""
    try:
        geladen = _zertifikat_laden()
    except geheimspeicher.GeheimFehler:
        return None
    if not geladen:
        return None
    from cryptography.hazmat.primitives import serialization
    return geladen[1].public_bytes(serialization.Encoding.DER)


def secret_setzen(wert: str) -> None:
    wert = (wert or "").strip()
    if not wert:
        raise ValueError("Das Secret ist leer.")
    geheimspeicher.schreiben(SECRET_NAME, wert)


def secret_vorhanden() -> bool:
    try:
        return bool(geheimspeicher.lesen(SECRET_NAME))
    except geheimspeicher.GeheimFehler:
        return False


def secret_loeschen() -> bool:
    return geheimspeicher.loeschen(SECRET_NAME)


def app_bereit() -> bool:
    """Ist die App-Anmeldung eingerichtet (ohne Netzaufruf): App-ID, Mandant und Zertifikat bzw. Secret."""
    if not ((settings_store.get("OAUTH_CLIENT_ID") or "").strip() and (settings_store.get("OAUTH_TENANT") or "").strip()):
        return False
    try:
        if verfahren() == "secret":
            return secret_vorhanden()
        return bool(_zertifikat_laden())
    except Exception:                                              # noqa: BLE001
        return False


def credential():
    """Das, was msal als `client_credential` braucht: Secret (Text) oder {"private_key", "thumbprint"}.
    Wirft `geheimspeicher.GeheimFehler`/ValueError mit verständlichem Text, wenn nichts eingerichtet ist."""
    if verfahren() == "secret":
        wert = geheimspeicher.lesen(SECRET_NAME)
        if not wert:
            raise ValueError("Das Secret der App fehlt. Einstellungen → EXO-Anbindung → Zustellung an Exchange → „Secret speichern“.")
        return wert
    geladen = _zertifikat_laden()
    if not geladen:
        raise ValueError("Das Zertifikat der App fehlt. Einstellungen → EXO-Anbindung → Zustellung an Exchange → „Zertifikat erzeugen“.")
    from cryptography.hazmat.primitives import hashes
    pem, cert = geladen
    return {"private_key": pem, "thumbprint": cert.fingerprint(hashes.SHA1()).hex()}
