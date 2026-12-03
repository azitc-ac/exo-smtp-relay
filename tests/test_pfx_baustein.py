"""Kunden-Klicktest 03.12.2026 — PFX-Import und eindeutige Knöpfe.
M11/M22: zwei gleich beschriftete „PFX importieren“, Kennwort ohne Beschriftung hinter dem Knopf, Import
startete bei der Dateiauswahl (wer zuerst wählte, importierte ohne Kennwort). M18: Statuszeile blieb auf
„Kein Zertifikat“. M19: kein Hinweis auf die interne CA. M10/M17: PFX nicht im Assistenten, „Let's Encrypt
empfohlen“ auch für .home.local, „Automatisch erneuern“ angehakt, obwohl es nicht wirkt."""
import collections
import re
from pathlib import Path
from html.parser import HTMLParser

import pytest

from test_oberflaeche import _anmelden, client  # noqa: F401  (Fixture)


class _Knoepfe(HTMLParser):
    def __init__(self):
        super().__init__()
        self.knoepfe, self._akt = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "button" or (tag in ("a", "label") and "btn" in (a.get("class") or "").split()):
            self._akt = [tag, ""]

    def handle_data(self, data):
        if self._akt:
            self._akt[1] += data

    def handle_endtag(self, tag):
        if self._akt and tag == self._akt[0]:
            self.knoepfe.append(" ".join(self._akt[1].split()))
            self._akt = None


# „Speichern“ am Ende jeder Karte speichert genau diese Karte — Konvention wie im Gateway (common.js).
_ERLAUBT_DOPPELT = {"Speichern"}


@pytest.mark.parametrize("pfad", ["/", "/relay", "/einstellungen", "/einrichtung", "/backup", "/aktualisierung", "/log"])
def test_kein_knopftext_zweimal_auf_einer_seite(client, pfad):  # noqa: F811
    """Geschwister-Suchlauf M11 als Test: gleich beschriftete Knöpfe auf EINER Seite."""
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    p = _Knoepfe()
    p.feed(client.get(pfad).text)
    doppelt = {k: n for k, n in collections.Counter(p.knoepfe).items() if n > 1 and k and k not in _ERLAUBT_DOPPELT}
    assert not doppelt, doppelt


class _Beschriftungen(HTMLParser):
    """Texte aller <label> und <legend> — so finden Nutzer (und Klicktest-Werkzeuge) ein Feld."""
    def __init__(self):
        super().__init__()
        self.texte, self._stapel = [], []

    def handle_starttag(self, tag, attrs):
        if tag in ("label", "legend"):
            self._stapel.append([tag, ""])

    def handle_data(self, data):
        for s in self._stapel:
            s[1] += data

    def handle_endtag(self, tag):
        if self._stapel and tag == self._stapel[-1][0]:
            self.texte.append(" ".join(self._stapel.pop()[1].split()))


@pytest.mark.parametrize("pfad", ["/", "/relay", "/einstellungen", "/einrichtung", "/backup", "/aktualisierung", "/log"])
def test_keine_feldbeschriftung_doppelt_oder_in_einer_anderen(client, pfad):  # noqa: F811
    """Klicktest Lauf 2 M8/M15 (03.12.2026): „PFX-Datei“ fand zwei Felder (steckt in „Kennwort der
    PFX-Datei“), „Adresse“ auch „Adresse aus der Adressleiste“. Geschwister-Suchlauf als Test: Keine
    Beschriftung darf auf derselben Seite doppelt vorkommen oder als ganzes Wort in einer anderen stehen."""
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    p = _Beschriftungen()
    p.feed(client.get(pfad).text)
    texte = [t for t in p.texte if t]
    doppelt = {k: n for k, n in collections.Counter(texte).items() if n > 1}
    assert not doppelt, doppelt
    enthalten = sorted({(a, b) for a in set(texte) for b in set(texte) if a != b
                        and re.search(rf"(?<![\w-]){re.escape(a.lower())}(?![\w-])", b.lower())})
    assert not enthalten, enthalten


def _pfx_bloecke(seite):
    return {m.group(1): seite[m.start():seite.index("</button>", m.start())]
            for m in re.finditer(r'<div class="pfx-import" id="([\w-]+)"', seite)}


def test_einstellungen_zwei_eindeutige_pfx_bloecke_kennwort_vor_datei_vor_knopf(client):  # noqa: F811
    _anmelden(client)
    seite = client.get("/einstellungen").text
    assert "PFX importieren" not in seite
    bloecke = _pfx_bloecke(seite)
    assert set(bloecke) == {"auth-pfx", "tls-pfx"}, bloecke.keys()
    assert "Auth-Zertifikat (PFX) hochladen" in bloecke["auth-pfx"]
    assert "TLS-Zertifikat (PFX) hochladen" in bloecke["tls-pfx"]
    for kid, b in bloecke.items():
        pw, datei, knopf = b.index(f'id="{kid}-pw"'), b.index(f'id="{kid}-datei"'), b.index(f'id="{kid}-btn"')
        assert pw < datei < knopf, kid                                     # Kennwort → Datei → Knopf
        marke = 'TLS-PFX' if kid == 'tls-pfx' else 'Auth-PFX'
        assert f'<label for="{kid}-pw">{marke}-Kennwort</label>' in b and f'>{marke}-Datei</label>' in b, kid
        assert re.search(rf'id="{kid}-btn" disabled', b), kid             # erst nach der Dateiwahl
        datei_tag = b[b.rindex("<input", 0, datei):b.index(">", datei)]
        assert "pfxGewaehlt" in datei_tag and "Hochladen" not in datei_tag, datei_tag  # Wahl ≠ Import


def _reihenfolge_le_vor_interner_ca(schritt: str):
    """Alex 03.12.2026 (Klicktest Lauf 2 M10): Let's Encrypt steht oben und ist „Empfohlen“; das
    Zertifikat der internen CA darunter als „2. Wahl“ — mit Grund und der Folge für den Connector."""
    le, empf = schritt.index("TLS-Zertifikat von Let's Encrypt"), schritt.index('id="le-empfohlen"')
    weg = schritt.index('id="pfx-weg"')
    assert le < empf < weg and schritt.index('id="le-details"') < weg, "empfohlener Weg nicht zuerst"
    pfx = schritt[weg:]
    assert re.search(r'id="pfx-zweite-wahl">2\. Wahl<', pfx), "2.-Wahl-Kennzeichnung fehlt"
    grund = re.sub(r"<[^>]+>|\s+", " ", pfx)
    assert "Nur wenn kein öffentlicher DNS-Name möglich ist" in grund, grund[:400]
    assert "festen öffentlichen IP" in grund and "Schritt 4" in grund, grund[:400]
    assert 'id="ass-pfx"' in pfx


def test_interner_name_le_trotzdem_oben_interne_ca_zweite_wahl(client):  # noqa: F811
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay-manuell.home.local", "LE_METHODE": "dns01", "DNS01_PROVIDER": ""})
    import dns_pruefung
    orig = dns_pruefung.pruefen
    dns_pruefung.pruefen = lambda name: {"ok": True, "hinweis": ""}
    try:
        seite = client.get("/einrichtung").text
    finally:
        dns_pruefung.pruefen = orig
    schritt = seite.split('id="step-2"', 1)[1].split('id="step-3"', 1)[0]
    assert 'id="le-nicht-moeglich"' in schritt and "öffentlichen" in schritt
    _reihenfolge_le_vor_interner_ca(schritt)
    haken = re.search(r'<input type="checkbox" id="LE_AUTO_RENEW"[^>]*>', schritt).group(0)
    assert "disabled" in haken and "checked" not in haken, haken


def test_oeffentlicher_name_le_empfohlen_pfx_daneben(client):  # noqa: F811
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos",
                           "LE_AUTO_RENEW": True})
    import dns_pruefung
    orig = dns_pruefung.pruefen
    dns_pruefung.pruefen = lambda name: {"ok": True, "hinweis": ""}
    try:
        seite = client.get("/einrichtung").text
    finally:
        dns_pruefung.pruefen = orig
    schritt = seite.split('id="step-2"', 1)[1].split('id="step-3"', 1)[0]
    assert 'id="le-nicht-moeglich"' not in schritt
    _reihenfolge_le_vor_interner_ca(schritt)
    haken = re.search(r'<input type="checkbox" id="LE_AUTO_RENEW"[^>]*>', schritt).group(0)
    assert "checked" in haken and "disabled" not in haken, haken


@pytest.mark.parametrize("name, oeffentlich", [
    ("relay.firma.de", True), ("relay-manuell.home.local", False), ("relay", False),
    ("10.0.0.5", False), ("relay.lan", False), ("relay.corp", False), ("", False)])
def test_oeffentlicher_name(name, oeffentlich):
    import tls_cert
    assert tls_cert.oeffentlicher_name(name) is oeffentlich


def test_test_ca_gilt_als_nicht_oeffentlich_und_wird_benannt(client):  # noqa: F811
    import tls_cert
    import zert_hilfe
    zert_hilfe.ablegen("relay.firma.de")
    i = tls_cert.info()
    assert i["oeffentlich"] is False and i["aussteller_name"] == "Test-CA R1"
    _anmelden(client)
    seite = client.get("/einstellungen").text
    assert "Keine öffentliche CA" in seite and "„Test-CA R1“" in seite


def test_readme_nennt_lets_encrypt_zuerst_und_die_interne_ca_als_zweite_wahl():
    """Alex 03.12.2026 (Klicktest Lauf 2 M10): README in derselben Reihenfolge und mit derselben
    Begründung wie der Assistent."""
    from pathlib import Path
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    schritt = readme.split("2. **Hostname**", 1)[1].split("3. **Entra-Login**", 1)[0]
    le, zweit = schritt.index("**Empfohlen: Let's Encrypt.**"), schritt.index("**2. Wahl: Zertifikat der internen CA")
    assert le < zweit, "empfohlener Weg nicht zuerst"
    grund = " ".join(schritt[zweit:].split())
    assert "Nur wenn kein öffentlicher DNS-Name möglich ist" in grund and "**festen öffentlichen IP**" in grund, grund


def test_zustimmung_ist_bedingt_angekuendigt(client):  # noqa: F811
    """Klicktest Lauf 2 M11: „Microsoft fragt dabei nach einer Zustimmung … Klicke Accept“ — nach früherer
    Zustimmung kam aber kein Dialog. Formulierung bedingt."""
    _anmelden(client)
    seite = client.get("/einrichtung").text
    assert "Fragt Microsoft nach einer Zustimmung" in seite and "nicht noch einmal" in seite
    assert "Microsoft fragt dabei nach einer Zustimmung" not in seite


def test_zustimmung_nennt_microsofts_beschriftungen_in_beiden_sprachen(client):  # noqa: F811
    """Klicktest Lauf 3 M9: Der Hinweis nannte nur „Permissions requested“, „Accept“ und „Consent on behalf
    of your organization“ — Microsoft zeigte „Angeforderte Berechtigungen“, „Akzeptieren“ und „Zustimmung
    im Namen Ihrer Organisation“. Jede Beschriftung in beiden Sprachen, an JEDER Stelle des Hinweises."""
    import re
    _anmelden(client)
    seite = client.get("/einrichtung").text
    hinweise = [" ".join(re.sub(r"<[^>]+>", "", h).split())
                for h in re.findall(r'<p class="hint zustimmung-hinweis".*?</p>', seite, re.S)]
    assert hinweise
    for h in hinweise:
        for de, en in (("Angeforderte Berechtigungen", "Permissions requested"), ("Akzeptieren", "Accept"),
                       ("Zustimmung im Namen Ihrer Organisation", "Consent on behalf of your organization")):
            assert de in h and en in h, (de, en, h)


def test_fingerabdruck_ist_sha256_wie_im_browser(einstellungen, monkeypatch, tmp_path):
    """Klicktest Lauf 2 M18: Fingerabdruck zum Vergleich mit der Zertifikatsanzeige des Browsers."""
    import hashlib

    import config
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    import zert_hilfe
    monkeypatch.setattr(config, "SMTP_TLS_CERT", str(tmp_path / "cert.pem"))
    monkeypatch.setattr(config, "SMTP_TLS_KEY", str(tmp_path / "key.pem"))
    info = zert_hilfe.ablegen("relay.firma.local")
    der = x509.load_pem_x509_certificate((tmp_path / "cert.pem").read_bytes()).public_bytes(Encoding.DER)
    erwartet = ":".join(f"{b:02X}" for b in hashlib.sha256(der).digest())
    assert info["fingerabdruck"] == erwartet, info["fingerabdruck"]


class _Felder(HTMLParser):
    """Eingabefelder und ihre Beschriftung: <label for>, umschließendes <label>, aria-label oder
    aria-labelledby. Ein Platzhalter zählt nicht — er verschwindet beim Tippen und wird von
    Hilfsmitteln nicht als Name gelesen (Klicktest Lauf 3 M11)."""
    OHNE_NAMEN = {"hidden", "submit", "button", "reset", "image"}

    def __init__(self):
        super().__init__()
        self.felder, self.fuer, self._in_label = [], set(), 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "label":
            self._in_label += 1
            if a.get("for"):
                self.fuer.add(a["for"])
        elif tag in ("input", "select", "textarea") and (a.get("type") or "text") not in self.OHNE_NAMEN:
            self.felder.append((a.get("id") or "", a.get("name") or "", bool(self._in_label),
                                bool(a.get("aria-label") or a.get("aria-labelledby"))))

    def handle_endtag(self, tag):
        if tag == "label" and self._in_label:
            self._in_label -= 1

    def ohne_beschriftung(self):
        return [f[0] or f[1] or "?" for f in self.felder if not (f[2] or f[3] or (f[0] and f[0] in self.fuer))]


@pytest.mark.parametrize("pfad", ["/", "/relay", "/einstellungen", "/einrichtung", "/backup", "/aktualisierung", "/log"])
def test_jedes_feld_hat_eine_beschriftung(client, pfad):  # noqa: F811
    """Klicktest Lauf 3 M11: Das Suchfeld der Protokoll-Suche hatte nur einen Platzhalter. Geschwister-
    Suchlauf als Test über alle Seiten."""
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de", "LE_METHODE": "dns01", "DNS01_PROVIDER": "ionos"})
    p = _Felder()
    p.feed(client.get(pfad).text)
    assert p.felder
    assert not p.ohne_beschriftung(), p.ohne_beschriftung()


DNS_BEDARF = ("Der Name muss in deiner öffentlichen Domain liegen (z. B. relay.firma.de). Über DNS-01 genügt die "
              "öffentliche DNS-Zone für den TXT-Record, ein öffentlicher A-Record ist nicht nötig; nur HTTP-01 braucht "
              "einen öffentlichen A-Record und Port 80 von außen.")


def test_dns_bedarf_in_oberflaeche_und_readme_gleich(client):  # noqa: F811
    """Klicktest Lauf 3 M3: Schritt 2 sagte „Einen öffentlichen DNS-Eintrag braucht nur Let's Encrypt über HTTP-01“,
    die README „Braucht einen öffentlichen DNS-Namen“. Jetzt EIN Satz, wörtlich an beiden Stellen."""
    import settings_store
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.local"})
    seite = " ".join(re.sub(r"<[^>]+>", "", client.get("/einrichtung").text).split())
    readme = " ".join((Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
                      .replace("`", "").split())
    assert DNS_BEDARF in seite and DNS_BEDARF in readme
    for alt in ("braucht nur Let's Encrypt über HTTP-01", "Braucht einen öffentlichen DNS-Namen",
                "Let's Encrypt braucht einen öffentlichen DNS-Namen"):
        assert alt not in seite and alt not in readme, alt


def test_aussteller_mit_organisation_nicht_nur_yr1(client, monkeypatch):  # noqa: F811
    """Klicktest Lauf 3 M7: „TLS-Zertifikat: relay-klick.azitc.org · YR1 · bis 2027-03-03“ — „YR1“ ohne Erklärung.
    Jetzt „Aussteller: Let's Encrypt YR1“ (Organisation + CN), auf beiden Seiten."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    import settings_store
    import tls_cert
    name = x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Let's Encrypt"),
                      x509.NameAttribute(NameOID.COMMON_NAME, "YR1")])
    assert tls_cert.aussteller_anzeige(name) == "Let's Encrypt YR1"
    assert tls_cert.aussteller_anzeige(x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Firma"),
                                                   x509.NameAttribute(NameOID.COMMON_NAME, "Firma Root CA")])) == "Firma Root CA"
    monkeypatch.setattr(tls_cert, "info", lambda: {"vorhanden": True, "hostnames": ["relay.firma.de"], "lets_encrypt": True,
                                                   "not_after": "2027-03-03T00:00:00", "aussteller": "CN=YR1,O=Let's Encrypt,C=US",
                                                   "aussteller_name": "YR1", "aussteller_anzeige": "Let's Encrypt YR1",
                                                   "oeffentlich": True, "tage_rest": 90})
    _anmelden(client)
    settings_store.update({"PUBLIC_HOSTNAME": "relay.firma.de"})
    for pfad in ("/einrichtung", "/einstellungen"):
        import html
        seite = " ".join(html.unescape(re.sub(r"<[^>]+>", "", client.get(pfad).text)).split())
        assert "Aussteller: Let's Encrypt YR1" in seite and "· YR1 ·" not in seite, pfad
