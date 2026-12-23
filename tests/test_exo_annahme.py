"""Annahme von Post aus Exchange Online (Smarthost): echte TLS-Verbindungen gegen den echten Listener, ohne Exchange.

Ein Test-CA stellt die Zertifikate aus; `exo_quelle.WURZELN` zeigt auf sie. Geprüft wird die ENTSCHEIDUNG des
Relays: Quelle (Zertifikat), Mandant, Absender, Ziele — und dass jeder andere Fall wie bisher abgewiesen wird."""
import datetime as dt
import smtplib
import socket
import ssl
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import main  # noqa: E402
import zert_hilfe  # noqa: E402

TENANT = "11111111-2222-3333-4444-555555555555"
FREMD = "99999999-2222-3333-4444-555555555555"
ABSENDER = "scanner@firma.at"
EXTERN = "kunde@example.net"
EXO_NAME = "mail.protection.outlook.com"


def _ca():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test-Wurzel")])
    jetzt = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(jetzt - dt.timedelta(minutes=5))
            .not_valid_after(jetzt + dt.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                         key_encipherment=False, data_encipherment=False, key_agreement=False,
                                         encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    return key, cert, cert.public_bytes(serialization.Encoding.PEM)


def _client(ca_key, ca_cert, name):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jetzt = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .issuer_name(ca_cert.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(jetzt - dt.timedelta(minutes=5))
            .not_valid_after(jetzt + dt.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()))


def _frei():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Lage:
    pass


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    import config
    import direktweg
    import exo_mailboxes
    import exo_quelle
    import mail_audit
    import relay_hosts
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: {"chefin@firma.at"})
    monkeypatch.setattr(mail_audit, "log_event", lambda **kw: None)
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    einstellungen.update({"PUBLIC_HOSTNAME": "relay.example.com", "TENANT_DOMAIN": "firma.onmicrosoft.com",
                          "TENANT_ID": TENANT, "EXO_SMARTHOST_ANNAHME": True, "DIREKT_ENABLED": True,
                          "DIREKT_MODUS": "mx", "SMTP_RELAY_ENABLED": True, "SMTP_QUELL_NETZE": []})
    ca_key, ca_cert, ca_pem = _ca()
    wurzeln = tmp_path / "wurzeln.pem"
    wurzeln.write_bytes(ca_pem)
    monkeypatch.setattr(exo_quelle, "WURZELN", wurzeln)
    # Serverzertifikat des Relays
    cert_pem, key_pem, _c, _k = zert_hilfe.erzeugen("relay.example.com")
    (tmp_path / "cert.pem").write_bytes(cert_pem)
    (tmp_path / "key.pem").write_bytes(key_pem)
    monkeypatch.setattr(config, "SMTP_TLS_CERT", str(tmp_path / "cert.pem"))
    monkeypatch.setattr(config, "SMTP_TLS_KEY", str(tmp_path / "key.pem"))
    l = _Lage()
    l.gesendet = []
    l.grenzen = []
    l.echt_senden = direktweg.senden

    def _gesendet(f, r, c, **k):
        l.gesendet.append((f, list(r), c))
        l.grenzen.append(k)
        return {"ziel": "mta", "antwort": "250 ok", "abgelehnt": {}}
    monkeypatch.setattr(direktweg, "senden", _gesendet)
    from handler import RelayHandler
    # Wie Python ab 3.13: create_default_context prüft streng (VERIFY_X509_STRICT) — auch unter älteren Fassungen
    # erzwingen, damit eine Test-CA ohne Schlüsselkennungen/Verwendungszweck dort nicht erst in der CI auffällt.
    echt = ssl.create_default_context

    def streng(*a, **k):
        c = echt(*a, **k)
        c.verify_flags |= ssl.VERIFY_X509_STRICT
        return c
    monkeypatch.setattr(ssl, "create_default_context", streng)
    ctrl = main._LenientController(RelayHandler(), hostname="127.0.0.1", port=_frei(),
                                   tls_context=main._build_tls_context(), require_starttls=True)
    ctrl.start()
    l.port, l.ca = ctrl.server.sockets[0].getsockname()[1] if getattr(ctrl, "server", None) else ctrl.port, (ca_key, ca_cert)
    l.einst, l.tmp, l.relay_hosts = einstellungen, tmp_path, relay_hosts
    try:
        yield l
    finally:
        ctrl.stop()


def _mail(tenant=TENANT, extra=b""):
    kopf = b"From: Scanner <scanner@firma.at>\r\nTo: kunde@example.net\r\nSubject: Scan\r\nMessage-ID: <1@firma.at>\r\n"
    if tenant:
        kopf += b"X-MS-Exchange-CrossTenant-Id: " + tenant.encode() + b"\r\n"
    return kopf + extra + b"\r\nAnbei.\r\n"


# Die Verbindung kommt von 127.0.0.1 (eine „eigene Quelle“ des Servers): Die Abweisung für Fremde (554) kommt dann
# erst bei DATA statt bei RCPT. Gemessen wird die Antwort, nicht die Stelle.

def _senden(l, *, name=EXO_NAME, mit_zertifikat=True, starttls=True, absender=ABSENDER, empf=(EXTERN,), mail=None,
            fremde_ca=False):
    """→ ("ok", None) | ("rcpt", antwort) | ("data", antwort) | ("tls", fehler)."""
    s = smtplib.SMTP("127.0.0.1", l.port, timeout=10)
    try:
        s.ehlo()
        if starttls:
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
            if mit_zertifikat:
                ca = _ca() if fremde_ca else l.ca
                cert, key = _client(ca[0], ca[1], name)
                cf, kf = l.tmp / "c.pem", l.tmp / "k.pem"
                cf.write_bytes(cert); kf.write_bytes(key)
                ctx.load_cert_chain(str(cf), str(kf))
            try:
                s.starttls(context=ctx)
                s.ehlo()      # TLS 1.3: Der Client ist „fertig“, bevor der Server sein Zertifikat prüft — der Abbruch zeigt sich erst hier
            except (ssl.SSLError, OSError, smtplib.SMTPException) as exc:
                return "tls", exc
        s.mail(absender)
        for r in empf:
            code, text = s.rcpt(r)
            if code >= 400:
                return "rcpt", f"{code} {text.decode()}"
        code, text = s.data(mail if mail is not None else _mail())
        return ("ok", f"{code}") if code < 400 else ("data", f"{code} {text.decode()}")
    finally:
        try:
            s.close()
        except Exception:                                   # noqa: BLE001
            pass


def test_exo_mit_zertifikat_und_richtigem_mandanten_wird_angenommen_und_direkt_versendet(lage):
    assert _senden(lage) == ("ok", "250")
    assert [(f, r) for f, r, _c in lage.gesendet] == [(ABSENDER, [EXTERN])]
    assert lage.relay_hosts.liste() == [], "die Quelle wird nicht als Gerät gelernt"


@pytest.mark.parametrize("mandant", [FREMD, None, ""], ids=["fremder-mandant", "kein-kopf", "leerer-kopf"])
def test_mandantengate_weist_ab_und_stellt_nichts_zu(lage, mandant):
    art, antwort = _senden(lage, mail=_mail(tenant=mandant) if mandant != "" else
                           b"From: a@firma.at\r\nTo: kunde@example.net\r\nX-MS-Exchange-CrossTenant-Id: \r\n\r\nx\r\n")
    assert art == "data" and antwort.startswith("550 5.7.1")
    assert lage.gesendet == []


def test_mandantengate_ohne_eigene_mandanten_id_ist_zu(lage):
    lage.einst.update({"TENANT_ID": ""})
    art, antwort = _senden(lage)
    assert antwort.startswith("554"), "ohne Mandanten-ID ist die Annahme aus: wie jeder Fremde"
    assert lage.gesendet == []


def test_mandantengate_bei_fehler_in_der_pruefung_weist_ab(lage, monkeypatch):
    import exo_quelle
    monkeypatch.setattr(exo_quelle, "mandant_passt", lambda raw: 1 / 0)
    art, antwort = _senden(lage)
    assert art == "data" and antwort.startswith("550 5.7.1") and lage.gesendet == []


def test_gegenprobe_ohne_gate_ginge_die_fremde_post_durch(lage, monkeypatch):
    import exo_quelle
    monkeypatch.setattr(exo_quelle, "mandant_passt", lambda raw: True)
    assert _senden(lage, mail=_mail(tenant=FREMD)) == ("ok", "250")


def test_ohne_starttls_oder_ohne_zertifikat_gilt_554_wie_fuer_fremde(lage):
    for art in (dict(starttls=False), dict(mit_zertifikat=False)):
        wo, antwort = _senden(lage, **art)
        # 127.0.0.1 ist „eigene Quelle“: ohne STARTTLS kommt 530 statt 554 — angenommen wird in keinem Fall
        assert not str(antwort).startswith("2") and wo != "ok", art
    assert lage.gesendet == []


def test_zertifikat_mit_anderem_namen_wird_abgewiesen(lage):
    wo, antwort = _senden(lage, name="mail.example.org")
    assert antwort.startswith("554") and lage.gesendet == []


def test_zertifikat_einer_fremden_ca_scheitert_schon_im_handshake(lage):
    wo, _ = _senden(lage, fremde_ca=True)
    assert wo == "tls" and lage.gesendet == []


def test_annahme_ausgeschaltet_dann_554_auch_mit_exo_zertifikat(lage):
    lage.einst.update({"EXO_SMARTHOST_ANNAHME": False})
    wo, antwort = _senden(lage)
    assert antwort.startswith("554") and lage.gesendet == []


def test_geraet_der_geraeteliste_bekommt_nie_eine_zertifikatsanforderung(lage):
    """Ein eingetragenes Gerät mit Zertifikat einer fremden CA scheitert NICHT am Handshake — für Nicht-Geräte (oben)
    schon. Gegenprobe der Auswahl des Kontexts."""
    lage.relay_hosts.speichern("127.0.0.1", kommentar="Drucker", extern=True)
    lage.einst.update({"SMTP_QUELL_NETZE": ["127.0.0.0/8"]})
    wo, _ = _senden(lage, fremde_ca=True)
    assert wo != "tls", "Gerät: Handshake trotz unbekanntem Client-Zertifikat"


def test_interner_empfaenger_wird_nicht_zugestellt(lage):
    art, antwort = _senden(lage, empf=("chefin@firma.at",))
    assert art == "data" and antwort.startswith("550 5.7.1") and lage.gesendet == []
    art, antwort = _senden(lage, empf=("unbekannt@firma.at",))
    assert art == "data" and antwort.startswith("550 5.7.1"), "auch eine Adresse der Mandantendomäne"


def test_umschlag_absender_einer_fremden_domaene_wird_abgewiesen(lage):
    art, antwort = _senden(lage, absender="jemand@example.org")
    assert art == "data" and antwort.startswith("550 5.7.1") and lage.gesendet == []


def test_weiterleitung_mit_srs_umschlag_wird_angenommen_auch_bei_externem_kopf_from(lage):
    """Exchange leitet mit SRS um: Umschlag trägt die Mandantendomäne, der Kopf-From bleibt extern.
    Bekannte Grenze (docs/hintergruende.md): DMARC beim Empfänger richtet sich nach dem Kopf-From."""
    srs = "SRS0=abcd=ef=example.org=absender@firma.at"
    mail = (b"From: Absender <absender@example.org>\r\nTo: kunde@example.net\r\nSubject: Fwd\r\nMessage-ID: <2@example.org>\r\n"
            b"X-MS-Exchange-CrossTenant-Id: " + TENANT.encode() + b"\r\n\r\nWeitergeleitet.\r\n")
    assert _senden(lage, absender=srs, mail=mail) == ("ok", "250")
    assert lage.gesendet[0][0] == srs


def test_post_mit_einem_stempel_aus_exchange_wird_einmal_angenommen(lage):
    """Der echte Ablauf: Gerät → Relay (Domänenroute) → Exchange → Signaturdienst → Exchange → Relay. Der Dienst behält
    die Kopfzeilen samt Stempel; die Post geht jetzt nur noch per Direktversand hinaus."""
    import exo_quelle
    mail = exo_quelle.schleifen_kopf() + _mail()
    art, antwort = _senden(lage, mail=mail)
    assert (art, antwort[:3]) == ("ok", "250") and len(lage.gesendet) == 1


def test_post_mit_zwei_stempeln_aus_exchange_ist_eine_schleife(lage):
    import exo_quelle
    mail = exo_quelle.schleifen_kopf() * 2 + _mail()
    art, antwort = _senden(lage, mail=mail)
    assert art == "data" and antwort.startswith("554 5.4.6") and lage.gesendet == []


def test_direktversand_nicht_bereit_antwortet_451(lage):
    lage.einst.update({"DIREKT_ENABLED": False})
    art, antwort = _senden(lage)
    assert art == "data" and antwort.startswith("451") and lage.gesendet == []


def test_post_aus_exo_geht_nie_zu_exchange_zurueck(lage, monkeypatch):
    import smarthost
    monkeypatch.setattr(smarthost, "send", lambda *a, **k: pytest.fail("Rückweg zu Exchange benutzt"))
    lage.einst.update({"DOMAIN_ROUTES": {"example.net": "exo"}})      # Domänenroute nach EXO gilt für diese Quelle nicht
    assert _senden(lage) == ("ok", "250")


def test_quelle_exo_entscheidet_auch_ohne_den_tls_kontext_nach_dem_schalter(lage):
    """Zweite Sicherung neben der Kontextwahl: Selbst mit einem Zertifikat von Exchange in der Sitzung gilt die Quelle nur
    bei eingeschalteter Annahme und bekannter Mandanten-ID."""
    import exo_quelle

    class _S:
        ssl = {"peercert": {"subject": ((("commonName", EXO_NAME),),)}}
    assert exo_quelle.quelle_exo(_S()) is True
    lage.einst.update({"EXO_SMARTHOST_ANNAHME": False})
    assert exo_quelle.quelle_exo(_S()) is False
    lage.einst.update({"EXO_SMARTHOST_ANNAHME": True, "TENANT_ID": ""})
    assert exo_quelle.quelle_exo(_S()) is False
    lage.einst.update({"TENANT_ID": TENANT})

    class _Ohne:
        ssl = None
    assert exo_quelle.quelle_exo(_Ohne()) is False


def test_dashboard_meldet_den_sonderbetrieb_und_die_oberflaeche_klappt_den_bereich_zu(lage, monkeypatch):
    """Eingeschaltet liefert /api/dashboard den Zustand (für den Hinweis); die Vorlage zeigt ihn und der Bereich ist
    ab Werk zugeklappt, in einer eigenen Karte im Reiter Erweitert."""
    lage.einst.update({"SETUP_COMPLETE": True})
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        c = TestClient(app, base_url="https://testserver")
        daten = c.get("/api/dashboard").json()
        assert daten["exo_annahme"]["aktiv"] is True
        lage.einst.update({"EXO_SMARTHOST_ANNAHME": False})
        assert c.get("/api/dashboard").json()["exo_annahme"]["aktiv"] is False
        seite = c.get("/einstellungen").text
        dash = c.get("/").text
    finally:
        app.dependency_overrides.pop(_check_auth, None)
    assert '<details class="karte-zu" id="exo-annahme-details" data-mit-anker>' in seite, "ab Werk zugeklappt (kein open)"
    assert "<h2>Exchange Online als Absender (Smarthost-Modus)<" in seite and "Nur nötig, wenn Exchange Online seine ausgehende Post" in seite
    assert "Sonderbetrieb: Exchange Online als Absender" in dash and "#exo-annahme" in dash


def test_zaehlerdatei_einer_aelteren_fassung_ohne_die_neuen_zaehler_laesst_das_dashboard_antworten(lage):
    """Nach einem Update liegt noch die Zählerdatei der Vorfassung (ohne exo_angenommen/exo_abgewiesen):
    /api/dashboard antwortet 200 und zählt die fehlenden Zähler als 0."""
    import json
    import config
    import bilanz
    from datetime import datetime, timezone
    heute = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    alt = {k: 0 for k in ("luecke", "doppelt", "abgewiesen", "ndr", "ndr_unterdrueckt", "zurueckgehalten",
                          "schleife", "wiederholungen")}
    alt["abgewiesen"] = 2
    (Path(config.DATA_DIR) / bilanz.ZAEHLER_DATEI).write_text(json.dumps({heute: alt}), encoding="utf-8")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        r = TestClient(app, base_url="https://testserver").get("/api/dashboard")
    finally:
        app.dependency_overrides.pop(_check_auth, None)
    assert r.status_code == 200, r.text[:300]
    assert r.json()["bilanz"]["abgewiesen"] == 2
    assert r.json()["exo_annahme"]["angenommen"] == 0 and r.json()["exo_annahme"]["abgewiesen"] == 0


# ── Signatur nur für Domänen des eigenen Mandanten ───────────────────────────

def test_post_aus_exchange_wird_nur_fuer_domaenen_des_eigenen_mandanten_signiert(lage):
    assert _senden(lage) == ("ok", "250")
    assert lage.grenzen == [{"signieren_fuer": {"firma.at", "firma.onmicrosoft.com"}}]


def test_umschlag_des_mandanten_mit_fremdem_kopf_from_bekommt_keine_fremde_signatur(lage, monkeypatch, tmp_path):
    """Die Annahme prüft den Umschlag, signiert wird nach dem Kopf-From: Ein Schlüssel einer fremden Domäne darf
    für Post aus Exchange nie benutzt werden."""
    import sys
    import types
    import dkim_signatur
    monkeypatch.setattr(dkim_signatur, "_domaenen", lambda: {"fremd.example": "s1", "firma.at": "s1"})
    pem = tmp_path / "k.pem"
    pem.write_bytes(b"x")
    monkeypatch.setattr(dkim_signatur, "_schluesselpfad", lambda d, s: pem)
    monkeypatch.setitem(sys.modules, "dkim", types.SimpleNamespace(sign=lambda *a, **k: b"DKIM-Signature: t\r\n"))
    fremd = b"From: Max <max@fremd.example>\r\nTo: kunde@example.net\r\nSubject: x\r\n\r\nHallo\r\n"
    eigen = fremd.replace(b"fremd.example", b"firma.at")
    assert _senden(lage, mail=_mail() + b"") == ("ok", "250")
    grenze = lage.grenzen[0]["signieren_fuer"]
    import direktweg
    monkeypatch.setattr(direktweg, "helo", lambda: "relay.example.com")
    import nur_docker
    import smarthost
    monkeypatch.setattr(nur_docker, "pruefen", lambda: None)
    abgesendet = []

    class _Smtp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def ehlo(self): pass
    monkeypatch.setattr(smarthost, "verbinden", lambda *a, **k: _Smtp())
    monkeypatch.setattr(smarthost, "_uebergeben",
                        lambda smtp, von, an, inhalt: abgesendet.append(inhalt) or ("250 ok", {}))
    lage.echt_senden(ABSENDER, [EXTERN], fremd, signieren_fuer=grenze)
    lage.echt_senden(ABSENDER, [EXTERN], eigen, signieren_fuer=grenze)
    lage.echt_senden("scanner@firma.at", [EXTERN], fremd)
    assert b"DKIM-Signature" not in abgesendet[0], "fremde Domäne: nie signiert, obwohl ein Schlüssel vorliegt"
    assert abgesendet[1].startswith(b"DKIM-Signature"), "eigene Domäne wird signiert"
    assert abgesendet[2].startswith(b"DKIM-Signature"), "ohne Grenze (Geräte) gilt weiter jede Domäne mit Schlüssel"


# ── leerer Umschlag-Absender (MAIL FROM:<>) ──────────────────────────────────

def test_leerer_umschlag_absender_mit_passendem_mandanten_wird_angenommen_und_unveraendert_zugestellt(lage):
    assert _senden(lage, absender="") == ("ok", "250")
    assert lage.gesendet[0][0] == "" and lage.gesendet[0][1] == [EXTERN]


def test_leerer_umschlag_absender_mit_fremdem_mandanten_wird_abgewiesen(lage):
    art, antwort = _senden(lage, absender="", mail=_mail(tenant="00000000-0000-0000-0000-000000000000"))
    assert art == "data" and antwort.startswith("550 5.7.1") and lage.gesendet == []


def test_leerer_umschlag_absender_ohne_mandanten_kennung_wird_abgewiesen(lage):
    art, antwort = _senden(lage, absender="", mail=_mail(tenant=""))
    assert art == "data" and antwort.startswith("550 5.7.1") and lage.gesendet == []


def test_leerer_umschlag_absender_ohne_nachweis_der_sitzung_wird_von_pruefe_abgewiesen(lage):
    import exo_quelle
    erlaubt, grund, antwort = exo_quelle.pruefe("", [EXTERN])
    assert not erlaubt and antwort.startswith("550 5.7.1") and "(leer)" in grund
    erlaubt, _, antwort = exo_quelle.pruefe("<>", [EXTERN], mandant_ok=False)
    assert not erlaubt and antwort.startswith("550 5.7.1")


def test_leerer_umschlag_absender_aendert_die_uebrigen_pruefungen_nicht(lage):
    assert _senden(lage, absender="", empf=("postfach@firma.at",))[0] == "data"
    assert lage.gesendet == []
    assert _senden(lage, absender="jemand@example.org")[0] == "data"       # nicht leer, fremde Domäne: weiter 550


def test_pruefe_behandelt_die_schreibweise_leer_und_spitze_klammern_gleich(lage):
    import exo_quelle
    assert exo_quelle.pruefe("", [EXTERN], mandant_ok=True)[0] is True
    assert exo_quelle.pruefe("<>", [EXTERN], mandant_ok=True)[0] is True
    assert exo_quelle.pruefe("<>", [EXTERN])[0] is False
