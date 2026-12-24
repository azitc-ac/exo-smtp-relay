"""TLS-Zertifikat des Dienstes — aus PFX übernehmen oder von Let's Encrypt; nie selbstsigniert.

Ohne Zertifikat läuft die Oberfläche über HTTP und der SMTP-Listener ohne STARTTLS
(`main._run_webui`, `main._build_tls_context`). Das Relay erzeugt KEIN selbstsigniertes;
ein vorhandenes entfernt `altlast_entfernen()` beim Start, und der PFX-Import nimmt keins an. Mit einem Zertifikat einer CA wechselt die
Oberfläche auf HTTPS: beim ersten Zertifikat startet das Relay von selbst neu (`tls_umschalten`),
ein späteres mit anderen Namen kündigt das Band „Neustart nötig“ an (`tls_stand`).

Für den Rückweg zu Exchange reicht ein selbstsigniertes Zertifikat NICHT, wenn
der Inbound-Connector den Dienst am Zertifikat erkennt (`TlsSenderCertificateName`):
Microsoft verlangt dafür „a valid certification authority-signed (CA-signed)
certificate“, dessen Subject oder SAN eine akzeptierte Domäne des Tenants
enthält (MS Learn: „Set up connectors to route mail …“, Prerequisites, Punkt 2;
„How to set up a multifunction device or application …“, TLS certificate-based
connector). Ohne ein solches Zertifikat bleibt die Adressvariante
(`SenderIPAddresses`, feste öffentliche IP); `exo_setup.connector_einrichten`
lässt die Zertifikatsvariante dann nicht zu.
Wer ein Zertifikat einer CA hat, importiert es als PFX — oder holt eines von
Let's Encrypt (`le_certbot.py` HTTP-01, `tls_acme_dns.py` DNS-01 von Hand/API). Ein
Zertifikat aus der TESTUMGEBUNG von Let's Encrypt („(STAGING)“ im Aussteller)
stammt von einer nicht vertrauenswürdigen CA und zählt hier NICHT als
CA-signiert (`info()["ca_signiert"]`).

EIN SCHREIBWEG: PFX, Let's Encrypt — alle schreiben über
`_schreiben`. Der Listener lädt ein geändertes Paar bei der nächsten
Verbindung von selbst (`main._LenientController.tls_auffrischen`); die Oberfläche erst nach
einem Neustart (`tls_stand`).

Alles mit `cryptography`, ohne `openssl`-Binary — das gibt es unter Windows
nicht verlässlich.
"""
from __future__ import annotations

import datetime as _dt
import logging
from pathlib import Path

import config
import secure_io

log = logging.getLogger(__name__)


def aussteller_anzeige(name) -> str:
    """Aussteller für die Statuszeilen: Organisation + Common Name („Let's Encrypt YR1“ statt nur
    „YR1“). Steckt die Organisation schon im CN, nur der CN."""
    from cryptography.x509.oid import NameOID
    org = name.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    o, cn = (str(org[0].value) if org else ""), _cn(name)
    if o and cn and o.lower() not in cn.lower():
        return f"{o} {cn}"
    return cn or o or name.rfc4514_string()


def _cn(name) -> str:
    """Common Name eines x509.Name (Aussteller lesbar: „Firmen-CA“ statt „CN=Firmen-CA,O=…“)."""
    from cryptography.x509.oid import NameOID
    werte = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return str(werte[0].value) if werte else ""


def cert_hostnames(cert) -> list[str]:
    from cryptography import x509
    from cryptography.x509.oid import ExtensionOID, NameOID
    namen: list[str] = []
    try:
        san = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
        namen += san.value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        pass
    try:
        cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if cn:
            namen.append(cn[0].value)
    except Exception:                                         # noqa: BLE001
        pass
    out: list[str] = []
    for n in namen:
        n = (n or "").strip().lower()
        if n and n not in out:
            out.append(n)
    return out


def host_matches(host: str, namen: list[str]) -> bool:
    """RFC 6125: ein Wildcard deckt genau EINE Ebene ab."""
    host = (host or "").strip().lower()
    if not host:
        return False
    for n in namen:
        if n == host:
            return True
        if n.startswith("*.") and "." in host and host.split(".", 1)[1] == n[2:]:
            return True
    return False


def _schreiben(cert_pem: bytes, key_pem: bytes) -> None:
    cert_pfad, key_pfad = Path(config.SMTP_TLS_CERT), Path(config.SMTP_TLS_KEY)
    secure_io.ensure_dir(cert_pfad.parent)
    # Das Zertifikat ist öffentlich, der Schlüssel nicht — beide atomar.
    secure_io.write_public_bytes(cert_pfad, cert_pem)
    secure_io.write_secret_bytes(key_pfad, key_pem)


def install_pfx(pfx_bytes: bytes, password: str, expected_host: str = "",
                allow_mismatch: bool = False) -> dict:
    """PFX entpacken, gegen den Hostnamen prüfen, als cert.pem/key.pem ablegen."""
    from cryptography.hazmat.primitives.serialization import (
        pkcs12, Encoding, PrivateFormat, NoEncryption)
    pw = password.encode() if password else None
    try:
        key, cert, chain = pkcs12.load_key_and_certificates(pfx_bytes, pw)
    except Exception as exc:                                  # noqa: BLE001
        raise ValueError(f"PFX nicht lesbar (falsches Passwort?): {exc}") from exc
    if key is None or cert is None:
        raise ValueError("PFX enthält kein Zertifikat mit privatem Schlüssel.")
    if cert.issuer == cert.subject:
        raise ValueError("Das Zertifikat ist selbstsigniert. Das Relay nimmt nur Zertifikate einer CA "
                         "(auch einer internen CA) oder von Let's Encrypt.")
    ende = cert.not_valid_after_utc
    if ende < _dt.datetime.now(_dt.timezone.utc):
        raise ValueError(f"Das Zertifikat ist am {ende.strftime('%d.%m.%Y')} abgelaufen. Das bisherige bleibt in Betrieb.")
    namen = cert_hostnames(cert)
    warnung = ""
    if expected_host and not host_matches(expected_host, namen):
        meldung = (f"Zertifikat passt nicht zum Hostnamen {expected_host!r} "
                   f"(enthält: {', '.join(namen) or 'keine DNS-Namen'}).")
        if not allow_mismatch:
            raise ValueError(meldung + " Ist der Import trotzdem gewollt, "
                             "die Option 'Prüfung übergehen' aktivieren.")
        warnung = meldung
    cert_pem = cert.public_bytes(Encoding.PEM) + b"".join(
        c.public_bytes(Encoding.PEM) for c in (chain or []))
    key_pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    _schreiben(cert_pem, key_pem)
    aus = info()
    aus["warnung"] = warnung
    return aus


_OEFFENTLICHE_WURZELN: list | None = None


def _oeffentliche_wurzeln() -> list:
    """Die Wurzel-CAs aus dem Mozilla-Bündel (certifi) — die Liste öffentlich vertrauter CAs."""
    global _OEFFENTLICHE_WURZELN
    if _OEFFENTLICHE_WURZELN is None:
        from cryptography import x509
        try:
            import certifi
            import warnings
            daten = Path(certifi.where()).read_bytes()
            with warnings.catch_warnings():                   # alte Wurzeln mit Seriennummer ≤ 0
                warnings.simplefilter("ignore")
                _OEFFENTLICHE_WURZELN = x509.load_pem_x509_certificates(daten)
        except Exception as exc:                              # noqa: BLE001
            log.warning("certifi-Bündel nicht lesbar (%s) — Zertifikate gelten als nicht öffentlich", exc)
            _OEFFENTLICHE_WURZELN = []
    return _OEFFENTLICHE_WURZELN


def _ausgestellt_von(cert, kandidaten) -> object | None:
    """Das Zertifikat aus `kandidaten`, das `cert` wirklich unterschrieben hat (Name UND Signatur), sonst None."""
    for ca in kandidaten:
        if ca.subject != cert.issuer:
            continue
        try:
            cert.verify_directly_issued_by(ca)
            return ca
        except Exception:                                     # noqa: BLE001 — anderer Schlüssel oder unbekanntes Verfahren
            continue
    return None


def kette_pruefen(kette: list) -> str:
    """Wohin führt die Kette vom Blatt (kette[0]) aus? „oeffentlich“: zu einer öffentlichen Wurzel (Mozilla-Bündel).
    „intern“: zu einer eigenen Wurzel in der Datei. „offen“: In der Datei fehlt ein Aussteller — dann ist NICHT zu
    erkennen, ob die CA öffentlich ist, auch ein gekauftes Zertifikat sieht ohne Zwischenzertifikate so aus.

    Für Hinweise in der Oberfläche, nicht für Vertrauensentscheidungen."""
    cert = kette[0]
    for _ in kette:                                           # höchstens so viele Schritte wie Zertifikate
        if _ausgestellt_von(cert, _oeffentliche_wurzeln()):
            return "oeffentlich"
        if cert.issuer == cert.subject:
            return "intern"
        naechstes = _ausgestellt_von(cert, kette)
        if naechstes is None:
            return "offen"
        cert = naechstes
    return "offen"


def connector_variante(st: dict, hostname: str) -> str:
    """Woran kann Exchange das Relay erkennen (Einrichtung, Schritt 4)? „zertifikat“: öffentliche CA und der Hostname
    steht darin. „kette“: Es fehlen Zwischenzertifikate, ob die CA öffentlich ist, bleibt offen. Sonst „ip“."""
    if not st.get("vorhanden") or st.get("fehler") or st.get("staging") \
            or not host_matches(hostname, st.get("hostnames") or []):
        return "ip"
    if st.get("lets_encrypt") or st.get("oeffentlich"):
        return "zertifikat"
    return "kette" if st.get("kette") == "offen" else "ip"


def oeffentlicher_name(name: str) -> bool:
    """Kann eine öffentliche CA (Let's Encrypt) für diesen Namen ausstellen? Nein für interne Endungen
    (.local, .lan, .home.arpa …), einteilige Namen und IP-Adressen — sonst hieße es „Let's Encrypt
    empfohlen“ auch für relay.firma.local."""
    import ipaddress
    name = (name or "").strip().lower().rstrip(".")
    if not name or "." not in name:
        return False
    try:
        ipaddress.ip_address(name)
        return False
    except ValueError:
        pass
    intern = (".local", ".lan", ".localdomain", ".internal", ".intranet", ".corp", ".home", ".home.arpa",
              ".private", ".test", ".example", ".invalid", ".localhost")
    return not name.endswith(intern)


def fingerabdruck(cert) -> str:
    """SHA-256 wie Browser und Windows ihn zeigen: AB:CD:… in Großbuchstaben."""
    from cryptography.hazmat.primitives import hashes
    return cert.fingerprint(hashes.SHA256()).hex(":").upper()


def info() -> dict:
    """Was liegt gerade da? Für die Oberfläche."""
    cert_pfad, key_pfad = Path(config.SMTP_TLS_CERT), Path(config.SMTP_TLS_KEY)
    if not (cert_pfad.exists() and key_pfad.exists()):
        return {"vorhanden": False}
    try:
        from cryptography import x509
        kette = x509.load_pem_x509_certificates(cert_pfad.read_bytes())
        cert = kette[0]
        selbst = cert.issuer == cert.subject
        aussteller = cert.issuer.rfc4514_string()
        staging = "(STAGING)" in aussteller.upper()
        stand_kette = kette_pruefen(kette)
        rest = cert.not_valid_after_utc - _dt.datetime.now(_dt.timezone.utc)
        return {"vorhanden": True, "hostnames": cert_hostnames(cert),
                "not_after": cert.not_valid_after_utc.isoformat(),
                "tage_rest": rest.days,
                "selbstsigniert": selbst,
                "staging": staging,
                "ca_signiert": not selbst and not staging,
                "lets_encrypt": "let's encrypt" in aussteller.lower(),
                "oeffentlich": not staging and stand_kette == "oeffentlich",
                "kette": stand_kette,
                "aussteller": aussteller,
                "aussteller_name": _cn(cert.issuer) or aussteller,
                "aussteller_anzeige": aussteller_anzeige(cert.issuer),
                # Zum Vergleich mit der Zertifikatsanzeige des Browsers.
                "fingerabdruck": fingerabdruck(cert)}
    except Exception as exc:                                  # noqa: BLE001
        return {"vorhanden": True, "fehler": str(exc)}


def altlast_entfernen() -> bool:
    """Beim Start: ein selbstsigniertes Zertifikat entfernen (ältere Fassungen erzeugten es beim
    ersten Start).

    Selbstsignierte Zertifikate gibt es nicht mehr: Ohne Zertifikat läuft die
    Oberfläche über HTTP und SMTP ohne STARTTLS, mit einem Zertifikat einer CA (Let's Encrypt,
    PFX-Import) über HTTPS. Ein selbstsigniertes bringt Warnseiten, und sein stiller Wechsel gegen
    Let's Encrypt beim nächsten Neustart ließe die Aktualisierungsseite an „Failed to fetch“ hängen.
    True, wenn eines entfernt wurde."""
    st = info()
    if not (st.get("vorhanden") and st.get("selbstsigniert")):
        return False
    for pfad in (Path(config.SMTP_TLS_CERT), Path(config.SMTP_TLS_KEY)):
        try:
            pfad.unlink()
        except FileNotFoundError:
            pass
    log.warning("Selbstsigniertes TLS-Zertifikat (%s) entfernt — Oberfläche ohne TLS, SMTP ohne "
                "STARTTLS, bis ein Zertifikat einer CA vorliegt (Let's Encrypt oder PFX-Import)",
                ", ".join(st.get("hostnames") or []))
    return True
