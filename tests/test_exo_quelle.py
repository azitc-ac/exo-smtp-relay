"""EXO als Quelle: Zertifikatsname, Mandant, Schleifenschutz, Wurzel-Datei — ohne Exchange."""
import hashlib
import re
import ssl

import pytest

import exo_quelle as q


def _cert(cn=None, sans=()):
    c = {"subject": ((("commonName", cn),),) if cn else (), "subjectAltName": tuple(("DNS", s) for s in sans)}
    return c


@pytest.mark.parametrize("cert,erwartet", [
    (_cert("mail.protection.outlook.com"), True),
    (_cert("MAIL.Protection.Outlook.com"), True),
    (_cert("x.example.com", ["mail.protection.outlook.com"]), True),
    (_cert("*.mail.protection.outlook.com"), False),
    (_cert("fremd-mail.protection.outlook.com"), False),
    (_cert("mail.protection.outlook.com.example.net"), False),
    (None, False), ({}, False),
])
def test_zertifikatsname_exakt(cert, erwartet):
    assert q.zertifikat_von_exo(cert) is erwartet


def _mail(tenant=None, extra=""):
    k = f"X-MS-Exchange-CrossTenant-Id: {tenant}\r\n" if tenant else ""
    return (k + extra + "Subject: t\r\n\r\nx").encode()


def test_mandant(monkeypatch):
    monkeypatch.setattr(q.settings_store, "get", lambda k, *a: "AAAA-1111" if k == "TENANT_ID" else None)
    assert q.mandant_passt(_mail("aaaa-1111"))
    assert not q.mandant_passt(_mail("bbbb-2222"))           # fremder Mandant
    assert not q.mandant_passt(_mail())                      # Kopf fehlt


def test_ohne_eingestellte_mandanten_id_nie(monkeypatch):
    monkeypatch.setattr(q.settings_store, "get", lambda k, *a: "")
    assert not q.mandant_passt(_mail(""))
    assert not q.mandant_passt(_mail("x"))


def test_schleife(monkeypatch):
    monkeypatch.setattr(q.settings_store, "get", lambda k, *a: "aaaa-1111")
    stempel = q.schleifen_kopf()
    assert q.ist_schleife(stempel + _mail("aaaa-1111")), "ein Stempel von einem anderen Weg als Exchange: Schleife"
    assert not q.ist_schleife(_mail("aaaa-1111"))
    monkeypatch.setattr(q.settings_store, "get", lambda k, *a: "andere-installation")
    assert not q.ist_schleife(stempel + _mail()), "Stempel einer anderen Installation zählt nicht"


def test_eine_rueckkehr_ueber_exchange_ist_erlaubt_die_zweite_nicht(monkeypatch):
    monkeypatch.setattr(q.settings_store, "get", lambda k, *a: "aaaa-1111")
    stempel = q.schleifen_kopf()
    assert q.schleifen_anzahl(_mail("aaaa-1111")) == 0
    assert q.schleifen_anzahl(stempel + _mail("aaaa-1111")) == 1
    assert q.schleifen_anzahl(stempel * 2 + _mail("aaaa-1111")) == 2
    assert not q.ist_schleife(stempel + _mail("aaaa-1111"), aus_exo=True)
    assert q.ist_schleife(stempel * 2 + _mail("aaaa-1111"), aus_exo=True)
    assert q.ist_schleife(stempel * 2 + _mail("aaaa-1111"), aus_exo=False)


def test_geraete_bekommen_nie_eine_zertifikatsanforderung(monkeypatch):
    import smtp_relay
    monkeypatch.setattr(smtp_relay, "ist_relay_quelle", lambda ip: ip == "192.0.2.5")
    assert not q.zertifikat_anfordern("192.0.2.5")
    assert q.zertifikat_anfordern("203.0.113.9")
    assert not q.zertifikat_anfordern("")


def test_wurzeldatei_hat_die_geprueften_fingerabdruecke():
    text = q.WURZELN.read_text(encoding="utf-8")
    pems = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", text, re.S)
    assert len(pems) == 1
    der = ssl.PEM_cert_to_DER_cert(pems[0])
    assert hashlib.sha256(der).hexdigest().upper() == "4348A0E9444C78CB265E058D5E8944B4D84F9662BD26DB257F8934A443C70161"
    assert hashlib.sha1(der, usedforsecurity=False).hexdigest().upper() == "A8985D3A65E5E5C4B2D7D66D40C6DD2FB19C5436"


def test_kontext_laedt_die_wurzel():
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    q.clientzert_anfordern(ctx)
    assert ctx.verify_mode == ssl.CERT_OPTIONAL
    assert any(c["subject"][-1][0][1] == "DigiCert Global Root CA" for c in ctx.get_ca_certs())


def test_nur_der_kopf_zaehlt_nicht_der_text(monkeypatch):
    """Ein Mandantenkopf im Nachrichtentext darf nicht gelten (und der Text wird nicht gelesen)."""
    monkeypatch.setattr(q.settings_store, "get", lambda k, *a: "aaaa-1111")
    im_text = b"Subject: t\r\n\r\nX-MS-Exchange-CrossTenant-Id: aaaa-1111\r\n"
    assert not q.mandant_passt(im_text)
    assert q.mandant_passt(b"X-MS-Exchange-CrossTenant-Id: aaaa-1111\n\nkoerper")
