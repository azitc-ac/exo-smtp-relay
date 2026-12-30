"""Aufbau der Einrichtungskarten: genau EIN Primärknopf, und zwar am Ende.

Warum: Steht „Connector anlegen“ mitten in der Karte und darunter Postfachliste, Rechte und
Schlüssel, liegt Erledigtes unter der nächsten Aktion. Wäre im Zustand „Eingerichtet“ „Connector
nachziehen“ blau und das nötige „Anmelden und herabstufen“ grau, übersähe der Betreiber das
Herabstufen — die App behielte dauerhaft Exchange-Administrator.

Regel je Karte (.wizard-step), zustandsabhängig gerendert:
  * offene Karte mit Bedienelementen → genau ein Primärknopf; erledigte → höchstens einer;
  * nach dem Primärknopf kein weiteres Bedienelement und kein Erfolgskasten.
Ausgenommen: `data-fortsetzung` (Einfügefeld nach einem Login, erscheint erst auf Klick),
`data-alternative` (gleichwertiger anderer Weg, z. B. Gerät von Hand), und `data-baustein`
(eigenständiger Block mit eigener Ordnung — der Let's-Encrypt-Block, zählt als EIN Primärknopf).
"""
import re
from pathlib import Path
from html.parser import HTMLParser

import pytest

from test_oberflaeche import _anmelden, client  # noqa: F401  (Fixture)

_LEER = {"input", "br", "img", "meta", "link", "hr", "source", "wbr"}
_BEDIEN = {"button", "input", "select", "textarea"}


class _Karten(HTMLParser):
    """Je Karte die Ereignisfolge: ('primaer', text) | ('bedien', tag) | ('erfolg', '')."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stapel = []          # (tag, attrs)
        self.karten = {}          # id -> {"done": bool, "folge": [...]}
        self._knopf = None

    def _innen(self, merkmal):
        return any(merkmal in a for _, a in self.stapel)

    def _karte(self):
        for tag, a in reversed(self.stapel):
            if "wizard-step" in (a.get("class") or "").split():
                return a.get("id")
        return None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        a = {k: (v if v is not None else "") for k, v in a.items()}
        if tag not in _LEER:
            self.stapel.append((tag, a))
        if "wizard-step" in (a.get("class") or "").split():
            self.karten[a["id"]] = {"done": "done" in a["class"].split(), "folge": []}
            return
        karte = self._karte()
        if not karte or self._innen("data-fortsetzung"):
            return
        folge = self.karten[karte]["folge"]
        klassen = (a.get("class") or "").split()
        # Ausgeblendet (style display:none) sieht niemand — erst das Skript blendet es ein, wenn der
        # Schritt dorthin kommt (z. B. „DNS erneut prüfen“ nach dem ersten Speichern).
        if "display:none" in (a.get("style") or "").replace(" ", ""):
            return
        alternativ = self._innen("data-alternative")
        if self._innen("data-baustein"):
            if tag == "button" and "primary" in klassen and not any(
                    e[0] == "primaer" and e[2] for e in folge):
                folge.append(("primaer", "[Baustein]", True, False))
            return
        if tag == "button" and "primary" in klassen:
            self._knopf = [("primaer", "", False, "disabled" in a)]
            folge.append(self._knopf)
        elif tag in _BEDIEN and a.get("type") != "hidden":
            folge.append(("bedien", tag + "#" + (a.get("id") or a.get("onclick") or ""), alternativ))
        elif tag == "div" and {"alert", "success"} <= set(klassen):
            folge.append(("erfolg", a.get("id") or "", alternativ))

    def handle_data(self, data):
        if self._knopf is not None:
            alt = self._knopf[0]
            self._knopf[0] = (alt[0], alt[1] + data, alt[2], alt[3])

    def handle_endtag(self, tag):
        if tag == "button":
            self._knopf = None
        for i in range(len(self.stapel) - 1, -1, -1):
            if self.stapel[i][0] == tag:
                del self.stapel[i:]
                break


def _karten(seite: str) -> dict:
    p = _Karten()
    p.feed(seite)
    aus = {}
    for kid, k in p.karten.items():
        folge = [e[0] if isinstance(e, list) else e for e in k["folge"]]
        aus[kid] = {"done": k["done"], "folge": folge}
    return aus


def _primaer(folge):
    return [(i, " ".join(e[1].split())) for i, e in enumerate(folge) if e[0] == "primaer" and not e[3]]


def _regel_pruefen(seite: str) -> dict:
    """Prüft die Regel für alle Karten; liefert je Karte den Text des Primärknopfs (oder None)."""
    ergebnis = {}
    for kid, k in _karten(seite).items():
        folge = k["folge"]
        prim = _primaer(folge)
        hat_bedien = any(e[0] in ("bedien", "primaer") for e in folge)
        if not k["done"] and hat_bedien:
            assert len(prim) == 1, f"{kid}: offene Karte braucht genau einen Primärknopf, hat {prim}"
        assert len(prim) <= 1, f"{kid}: mehr als ein Primärknopf: {prim}"
        if prim:
            danach = [e for e in folge[prim[0][0] + 1:] if e[0] in ("bedien", "erfolg") and not e[2]]
            assert not danach, f"{kid}: nach „{prim[0][1]}“ steht noch {danach}"
        ergebnis[kid] = prim[0][1] if prim else None
    return ergebnis


_GRUND = {"PUBLIC_HOSTNAME": "relay.firma.at"}
_APP = {"AZURE_APP_CREATED": True, "APP_EIGEN": True, "CLIENT_ID": "c", "APP_SP_ID": "s"}
_ADMIN_LAUF = {"RECHTE_LAUF": {"zeit": "2026-11-27T10:00:00Z", "ok": False, "stufe": "admin",
                               "text": "Admin-Anmeldung abgelaufen — die App hat weiter Exchange-Administrator."}}

ZUSTAENDE = {
    # name: (Einstellungen, admin_token, erwarteter Primärknopf in Schritt 4)
    "frisch": ({}, False, None),
    "app_angelegt": ({**_GRUND, **_APP}, False, "Connector anlegen"),
    "connector_admin_ohne_anmeldung": ({**_GRUND, **_APP, **_ADMIN_LAUF, "EXO_CONNECTOR_CREATED": True},
                                       False, "Anmelden und auf Leserechte zurücksetzen"),
    "connector_admin_angemeldet": ({**_GRUND, **_APP, "EXO_CONNECTOR_CREATED": True},
                                   True, "Jetzt auf Leserechte zurücksetzen"),
    "herabgestuft": ({**_GRUND, **_APP, "EXO_CONNECTOR_CREATED": True,
                      "RECHTE_HERABGESTUFT": "2026-11-27T10:00:00Z"}, False, None),
    "fremde_app": ({**_GRUND, "AZURE_APP_CREATED": True, "CLIENT_ID": "c", "EXO_CONNECTOR_CREATED": True},
                   False, None),
    "abgeschlossen": ({**_GRUND, **_APP, "EXO_CONNECTOR_CREATED": True, "SETUP_COMPLETE": True,
                       "RECHTE_HERABGESTUFT": "2026-11-27T10:00:00Z",
                       "RECHTE_WIRKSAM": {"zeit": "2026-11-27T11:00:00Z", "minuten": 60}}, False, None),
}


@pytest.mark.parametrize("name", list(ZUSTAENDE))
def test_genau_ein_primaerknopf_am_kartenende(client, monkeypatch, name):  # noqa: F811
    import rechte
    import settings_store
    werte, token, erwartet = ZUSTAENDE[name]
    _anmelden(client)
    settings_store.update(werte)
    monkeypatch.setattr(rechte, "admin_token", lambda: "tok" if token else None)
    seite = client.get("/einrichtung").text
    primaer = _regel_pruefen(seite)
    assert set(primaer) == {f"step-{i}" for i in range(1, 7)}, primaer
    assert primaer["step-4"] == erwartet, (name, primaer["step-4"])
    if werte.get("EXO_CONNECTOR_CREATED") and werte.get("APP_EIGEN"):
        assert "Connector aktualisieren" in seite, "Aktualisieren fehlt in der Pflege"
    if name == "connector_admin_ohne_anmeldung":
        # Nächster Schritt als Anleitung, nicht als Störung: kein gelber Kasten „abgelaufen“.
        block = seite.split('id="herabstufen-block"', 1)[1].split("<!-- ── 5", 1)[0]
        assert "Nächster Schritt: App auf Leserechte zurücksetzen" in block
        assert "Dafür meldest du dich kurz an." in block
        assert "Admin-Anmeldung abgelaufen" not in seite, "Normalfall erscheint als Störung"


def test_regel_erkennt_den_alten_aufbau():
    """Gegenprobe ohne Server: der alte Aufbau (Pflege unter „Connector anlegen“, zwei
    Primärknöpfe) fällt durch."""
    alt = ('<div class="wizard-step" id="step-4"><div class="step-body">'
           '<button class="btn primary">Connector anlegen</button>'
           '<button class="btn secondary">Rechte jetzt messen</button></div></div>')
    with pytest.raises(AssertionError, match="nach „Connector anlegen“"):
        _regel_pruefen(alt)
    zwei = ('<div class="wizard-step done" id="step-4"><div class="step-body">'
            '<button class="btn primary">Connector nachziehen</button>'
            '<button class="btn primary">Anmelden und herabstufen</button></div></div>')
    with pytest.raises(AssertionError, match="mehr als ein Primärknopf"):
        _regel_pruefen(zwei)


# ── Platzhalter sehen nicht wie eingetragene Werte aus ───────────────────────

_WERTARTIG = re.compile(r"\d+\.\d+\.\d+|@|\b[\w-]+\.(?:de|com|net|at|ch|org)\b|^[0-9a-f]{8}-|://")


def test_beispiel_platzhalter_beginnen_mit_z_b():
    """Ein Platzhalter wie „203.0.113.10“ liest sich wie ein eingetragener Wert — neben dem
    Hinweis „leer lassen“. Beispiele tragen deshalb „z. B.“; Muster (xxxx, …) und
    Vorgaben aus Jinja (`{{ … }}`, der echte Ersatzwert) sind ausgenommen."""
    from pathlib import Path
    vorlagen = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
    falsch = []
    for datei in sorted(vorlagen.glob("*.html")):
        for wert in re.findall(r'placeholder="([^"]*)"', datei.read_text(encoding="utf-8")):
            if "{{" in wert or "…" in wert or "xxxx" in wert:
                continue
            if _WERTARTIG.search(wert) and not wert.startswith("z. B. "):
                falsch.append(f"{datei.name}: {wert}")
    assert not falsch, falsch


# ── Jede Aktion endet mit einer BLEIBENDEN Ergebnisanzeige in ihrer Karte ────
#
# Steht das Ergebnis nur kurz am Knopf und zeigt die Karte danach nur das Abzeichen
# „Eingerichtet“, sieht der Betreiber nach dem Neuladen nicht mehr, was passiert ist. Je Aktion (onclick/onchange in der Einrichtung samt
# Let's-Encrypt-Baustein) steht hier, woran ihr Ergebnis nach dem Neuladen zu sehen ist —
# eine neue Aktion ohne Eintrag lässt den Test scheitern.

BLEIBEND = {
    "passwortSetzen": ["Eigenes Passwort gesetzt"],
    "hostnameSpeichern": ['<span class="step-status done">{{ e.hostname }}</span>'],
    "dnsPruefen": ["statuszeile('dns-status'", "e.dns.hinweis"],
    "anmelden": ['App-Registrierung <strong>{{ s.APP_NAME or s.GATEWAY_NAME }}</strong>', 'id="rechte-ergebnis"'],
    "einfuegen": ['App-Registrierung <strong>{{ s.APP_NAME or s.GATEWAY_NAME }}</strong>'],
    "connectorEinrichten": ['id="conn-ergebnis"'],
    "herabstufen": ['id="rechte-ergebnis"'],
    "rechteMessen": ['id="messung-ergebnis"'],
    "schluesselErneuern": ["{{ e.auth_cert_lauf.text }}"],
    "abfragen": ["(Stand {{ e.exo.letzter_erfolg | ortszeit }})"],
    "lernStarten": ['id="lern-ergebnis"'],
    "geraetHinzufuegen": ["{{ e.geraete }} Gerät"],
    "abschliessen": ['<span class="step-status done">Erledigt</span>'],
    "leHttp": ["statuszeile('le-status'"],
    "dns01Auto": ["statuszeile('le-status'"],
    "dns01Fertig": ["statuszeile('le-status'"],
    "dns01Start": ['id="dns01-offen"', "{{ le.dns01.record_value if le.dns01 else '' }}"],
    "dns01Verwerfen": ['id="dns01-start"'],
    "speichern": ['value="{{ s.LE_EMAIL }}"'],
    "testmailSenden": ['id="{{ p }}-ergebnis"'],
    "handWeg": ['id="hand-block"'],
    "handSpeichern": ['id="hand-smarthost" value="{{ e.smarthost }}"'],
    "handConnector": ["Von dir angelegt"],
    "azureEinrichten": ["statuszeile('azure-app-status'", "le.azure_app.text"],
}
OHNE_BLEIBEND = {
    "exoPruefen": "Prüfung ohne Zustandsänderung — die Antwort steht am Knopf bis zum Neuladen",
    "dns01Testen": "Prüfung der Zugangsdaten ohne Zustandsänderung",
    "leMethodeZeigen": "schaltet nur die Anzeige um (onchange)",
    "dns01ProviderZeigen": "schaltet nur die Anzeige um (onchange)",
    "knopfAktion": "„Erneut durchgehen“ — das Ergebnis ist die neu geladene Einrichtung selbst",
    "pasteZeigen": "blendet nur das Einfügefeld ein (Notweg)",
    "dns01AnmeldungZeigen": "schaltet nur die Anzeige um (onchange)",
    "azureAnmelden": "öffnet nur das Anmeldefenster; der Zustand ändert sich erst beim Einrichten",
    "azureEinloesen": "zeigt nur die Zonenauswahl; der Zustand ändert sich erst beim Einrichten",
    "handBefehlKopieren": "kopiert nur den Befehl",
    "azurePasteZeigen": "blendet nur das Einfügefeld ein (Notweg)",
}


def _vorlagen_text():
    from pathlib import Path
    v = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
    return "\n".join((v / n).read_text(encoding="utf-8") for n in ("einrichtung.html", "_letsencrypt.html",
                                                                     "_dns_provider.html", "_testmail.html"))


def test_jede_aktion_hat_eine_bleibende_ergebnisanzeige():
    text = _vorlagen_text()
    aktionen = set(re.findall(r'on(?:click|change)="([A-Za-z0-9_]+)\(', text))
    assert aktionen == set(BLEIBEND) | set(OHNE_BLEIBEND), (
        "ohne Eintrag:", aktionen - set(BLEIBEND) - set(OHNE_BLEIBEND),
        "veraltet:", (set(BLEIBEND) | set(OHNE_BLEIBEND)) - aktionen)
    for aktion, merkmale in BLEIBEND.items():
        for m in merkmale:
            assert m in text, f"{aktion}: Ergebnisanzeige {m!r} fehlt in der Vorlage"


def test_connector_ergebnis_bleibt_mit_zeitpunkt_und_variante(client, monkeypatch):  # noqa: F811
    import exo_setup
    import settings_store
    _anmelden(client)
    settings_store.update({**_GRUND, **_APP})
    import tls_cert
    monkeypatch.setattr(exo_setup, "_voraussetzungen", lambda: (True, ""))
    monkeypatch.setattr(exo_setup, "_run", lambda args: {"ok": True, "output": "ok"})
    monkeypatch.setattr(tls_cert, "info", lambda: {"vorhanden": True, "ca_signiert": True, "lets_encrypt": True,
                                                   "staging": False, "selbstsigniert": False,
                                                   "hostnames": ["relay.firma.at"], "not_after": "2027-02-01",
                                                   "aussteller": "CN=R11"})
    assert (exo_setup.SCRIPTS / "setup_relay_connector.ps1").exists()
    r = exo_setup.connector_einrichten("relay.firma.at", [])
    assert r["ok"], r
    lauf = settings_store.get("EXO_CONNECTOR_LAUF")
    assert lauf["hostname"] == "relay.firma.at" and lauf["ips"] == [] and lauf["zeit"].endswith("Z")
    seite = client.get("/einrichtung").text
    kasten = re.search(r'<div class="alert success" id="conn-ergebnis"[^>]*>(.*?)</div>', seite, re.S).group(1)
    from webui import deps
    assert "✓ Connector angelegt am " + deps.ortszeit(lauf["zeit"]) in kasten
    assert "am Zertifikat für <code>relay.firma.at</code>" in kasten
    settings_store.update({"EXO_CONNECTOR_LAUF": {**lauf, "ips": ["203.0.113.10"]}})
    kasten = re.search(r'id="conn-ergebnis"[^>]*>(.*?)</div>', client.get("/einrichtung").text, re.S).group(1)
    assert "an der IP <code>203.0.113.10</code>" in kasten and "Zertifikat" not in kasten


def test_herabgestuft_und_lernmodus_bleiben_sichtbar(client):  # noqa: F811
    from datetime import datetime, timedelta, timezone
    import settings_store
    _anmelden(client)
    settings_store.update({**_GRUND, **_APP, "EXO_CONNECTOR_CREATED": True,
                           "RECHTE_HERABGESTUFT": "2026-11-27T10:00:00Z"})
    seite = client.get("/einrichtung").text
    assert re.search(r'id="rechte-ergebnis"[^>]*>✓ Auf Leserechte zurückgesetzt am 27.11.2026 11:00', seite)  # Europe/Berlin
    assert 'href="#step-5">Schritt 5' in seite
    assert 'id="lern-ergebnis"' not in seite
    settings_store.update({"SMTP_RELAY_LERN_NETZE": ["10.99.0.0/24"],
                           "SMTP_RELAY_LERN_BIS": (datetime.now(timezone.utc) + timedelta(minutes=14, seconds=30)).isoformat()})
    lern = re.search(r'id="lern-ergebnis"[^>]*>(.*?)</div>', client.get("/einrichtung").text, re.S).group(1)
    assert "läuft noch 15 Minuten" in lern and "10.99.0.0/24" in lern


# ── Anmeldung: Zustimmung angekündigt, nur nötige Scopes ─────────────────────

def test_scopes_der_anmeldung_sind_festgeschrieben():
    """Least Privilege: kein offline_access (Refresh-Token wird nie benutzt). Eine neue
    Berechtigung ist eine bewusste Änderung dieser Liste, keine Nebenwirkung."""
    import pkce
    assert pkce.BOOTSTRAP_SCOPES == [
        "https://graph.microsoft.com/Application.ReadWrite.All",
        "https://graph.microsoft.com/AppRoleAssignment.ReadWrite.All",
        "https://graph.microsoft.com/Directory.Read.All",
        "https://graph.microsoft.com/RoleManagement.ReadWrite.Directory",
    ]
    _, url = pkce.create_session("http://localhost:1/cb")
    assert "offline_access" not in url
    app_dir = __import__("pathlib").Path(pkce.__file__).parent
    # Einzige Ausnahme: Azure DNS selbst einrichten holt das Graph-Token per Refresh-Token
    # (eine Anmeldung, zwei Ressourcen; das Code-Einlösen nimmt nur eine). Die Anmeldung
    # der Einrichtung (Schritt 3) bleibt ohne.
    # Zweite Ausnahme: der Rückweg auf Port 587 („587 mit OAuth“) braucht für den Dauerbetrieb ein Refresh-Token
    # (oauth_rueckweg.py); es liegt nur in der verschlüsselten Geheimablage und hat mit der Anmeldung der Einrichtung
    # nichts zu tun (andere App, anderer Scope).
    # Dritte Ausnahme: die automatische Sicherung nach OneDrive oder Dropbox; auch hier nur in der Geheimablage.
    ausnahmen = {app_dir / "azure_dns_app.py", app_dir / "oauth_rueckweg.py", app_dir / "sicherung_ziele.py"}
    for f in app_dir.rglob("*.py"):
        if f in ausnahmen:
            continue
        assert "refresh_token" not in f.read_text(encoding="utf-8"), f"{f}: nutzt doch ein Refresh-Token"


@pytest.mark.parametrize("name", list(ZUSTAENDE))
def test_jeder_anmeldeknopf_kuendigt_die_zustimmung_an(client, monkeypatch, name):  # noqa: F811
    import rechte
    import settings_store
    werte, token, _ = ZUSTAENDE[name]
    _anmelden(client)
    settings_store.update(werte)
    monkeypatch.setattr(rechte, "admin_token", lambda: "tok" if token else None)
    seite = client.get("/einrichtung").text
    teile = re.split(r'<button[^>]*onclick="anmelden\(', seite)
    for i, davor in enumerate(teile[:-1]):
        # Erste Anmeldung: Der Hinweis erscheint nach dem Klick neben dem Eingabefeld, sonst steht er vor dem Knopf.
        erste = teile[i + 1].startswith("this, 'paste')")
        ort = teile[i + 1].split('id="paste-url"', 1)[0] if erste else davor
        assert "zustimmung-hinweis" in ort, f"{name}: Anmeldeknopf {i + 1} ohne Hinweis auf die Zustimmung"
        assert "Consent on behalf of your organization" in ort


# ── Rückadresse: die Adresse, die der Browser des Admins erreicht ────────────

_OEFFENTLICH = "https://relay.firma.at:8443/auth/callback"


@pytest.fixture
def login_app(client, monkeypatch):  # noqa: F811
    import config
    import settings_store
    monkeypatch.setattr(config, "WEBUI_PORT", 8443)
    _anmelden(client)
    settings_store.update({**_GRUND, "BOOTSTRAP_CLIENT_ID": "boot-1", "BOOTSTRAP_REDIRECT_URIS": [
        "http://localhost:8443/auth/callback", _OEFFENTLICH]})
    return client


def test_rueckadresse_folgt_der_aufruf_adresse_nicht_dem_zertifikatsnamen(login_app):
    """Die Rückadresse darf nicht einfach der öffentliche Hostname sein, sobald er an der Login-App
    steht — ruft der Admin das Relay über eine andere Adresse auf und kann den Namen gar nicht
    auflösen (DNS-01 braucht nur TXT), endete das Fenster auf NXDOMAIN."""
    intern = login_app.get("/auth/start", params={"zweck": "herabstufen"},
                           headers={"host": "10.99.0.5:8443"}).json()
    assert intern["redirect_uri"] == "http://localhost:8443/auth/callback" and intern["paste"], intern
    aussen = login_app.get("/auth/start", params={"zweck": "herabstufen"},
                           headers={"host": "relay.firma.at:8443"}).json()
    assert aussen["redirect_uri"] == _OEFFENTLICH and not aussen["paste"], aussen


def test_einfuegen_nimmt_eine_rueckadresse_mit_fremdem_host(login_app, monkeypatch):
    """Notweg: Landet das Fenster auf einem unerreichbaren Namen, trägt die kopierte Adresse
    trotzdem — entscheidend sind code und state, nicht der Host."""
    import pkce
    import rechte
    gesehen = {}

    async def tausch(code, verifier, redirect_uri, client_id=""):
        gesehen["code"] = code
        return {"access_token": "tok", "expires_in": 600}

    async def herab(token=None):
        gesehen["token"] = token
        return {"ok": True, "text": "herabgestuft", "zeit": "2026-11-27T10:00:00Z"}
    monkeypatch.setattr(pkce, "exchange_code", tausch)
    monkeypatch.setattr(rechte, "herabstufen", herab)
    state, _ = pkce.create_session(_OEFFENTLICH, "herabstufen")
    r = login_app.post("/api/setup/auth-paste",
                       json={"url": f"https://irgendwo.invalid:8443/auth/callback?code=c-1&state={state}"})
    assert r.status_code == 200 and r.json()["ok"], r.text
    assert gesehen == {"code": "c-1", "token": "tok"}


def test_aufruf_adresse_wird_an_der_login_app_nachgetragen(monkeypatch):
    import asyncio
    import settings_store
    import setup_wizard
    stand = {"uris": ["http://localhost:8443/auth/callback"]}
    patches = []

    async def gh(art, url, token, json=None):
        if art == "get":
            return {"value": [{"id": "obj-1", "publicClient": {"redirectUris": list(stand["uris"])}}]}
        patches.append(json["publicClient"]["redirectUris"])
        if any("10.99.0.5" in u for u in json["publicClient"]["redirectUris"]):
            raise RuntimeError("abgelehnt")
        stand["uris"] = json["publicClient"]["redirectUris"]
        return {}
    werte = {"BOOTSTRAP_CLIENT_ID": "boot-1", "PUBLIC_HOSTNAME": "relay.firma.at"}
    monkeypatch.setattr(settings_store, "get", lambda k, d=None: werte.get(k, d))
    monkeypatch.setattr(settings_store, "update", lambda d: werte.update(d))
    monkeypatch.setattr(setup_wizard, "_gh", gh)
    monkeypatch.setattr(setup_wizard.config, "WEBUI_PORT", 8443)
    asyncio.run(setup_wizard.patch_bootstrap_redirect_uri("tok", "https://relay.intern.firma.at:8443/auth/callback"))
    assert "https://relay.intern.firma.at:8443/auth/callback" in werte["BOOTSTRAP_REDIRECT_URIS"]
    assert _OEFFENTLICH in werte["BOOTSTRAP_REDIRECT_URIS"]
    # Lehnt Entra die Aufruf-Adresse ab, bleiben die übrigen eingetragen.
    asyncio.run(setup_wizard.patch_bootstrap_redirect_uri("tok", "https://10.99.0.5:8443/auth/callback"))
    assert not any("10.99.0.5" in u for u in werte["BOOTSTRAP_REDIRECT_URIS"])
    assert _OEFFENTLICH in werte["BOOTSTRAP_REDIRECT_URIS"]


def test_jeder_anmeldeknopf_hat_den_notweg_zum_einfuegen(client, monkeypatch):  # noqa: F811
    import rechte
    import settings_store
    for name, (werte, token, _) in ZUSTAENDE.items():
        _anmelden(client)
        settings_store.update(werte)
        monkeypatch.setattr(rechte, "admin_token", lambda t=token: "tok" if t else None)
        seite = client.get("/einrichtung").text
        for m in re.finditer(r"<button[^>]*onclick=\"anmelden\(this, '([a-z-]+)'", seite):
            rest = seite[m.end():m.end() + 900]
            assert f"pasteZeigen('{m.group(1)}')" in rest, f"{name}: Anmeldeknopf für {m.group(1)} ohne Notweg"
            assert f'id="{m.group(1)}"' in seite


def test_platzhalter_sind_blasser_als_werte():
    """Zur „z. B.“-Regel gehört die Darstellung: ein eigener, gedämpfter Ton für Platzhalter
    (style.css, gespiegelt mit dem Gateway — dort gilt dieselbe Regel)."""
    from pathlib import Path
    css = (Path(__file__).resolve().parent.parent / "app/webui/static/style.css").read_text(encoding="utf-8")
    regel = re.search(r"input::placeholder,\s*textarea::placeholder\s*\{([^}]*)\}", css)
    assert regel and "#94a3b8" in regel.group(1) and "opacity: 1" in regel.group(1)


def test_testmail_steht_in_schritt_6_und_unter_einstellungen(client, tmp_path, monkeypatch):  # noqa: F811
    """EINE Vorlage an beiden Orten; in Schritt 6 vor „Einrichtung abschließen“ (nicht Pflicht)."""
    import relay_hosts
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "geraete.db")
    relay_hosts.speichern("10.99.0.7", kommentar="Scanner")
    _anmelden(client)
    schritt6 = client.get("/einrichtung").text.split('id="step-6"', 1)[1]
    assert schritt6.index('id="testmail-block"') < schritt6.index("Einrichtung abschließen")
    assert 'value="10.99.0.7"' in schritt6
    einst = client.get("/einstellungen").text
    assert 'id="testmail-block"' in einst.split('id="testmail"', 1)[1]


# ── Schritt 3: keine fremde Login-App, kein eigener Localhost-Link ──────────────────────────
#
# Eine vorhandene Login-App wird nicht eingetragen, sondern bei Bedarf erkannt, wenn der Betreiber
# „Jetzt anmelden“ klickt; danach läuft die Anmeldung über Localhost. Der Knopf geht diesen Weg selbst (pkce.client_fuer); ein zweiter
# Link dafür und das Feld für eine fremde Client-ID kommen nicht zurück — in keinem Zustand.

_VERBOTEN_SCHRITT3 = {
    "Feld/Block fremde Login-App": re.compile(r'id="bootstrap-client-id"|bootstrapSpeichern|vorhandene Login-App'),
    "Zwischenüberschrift 1 · Login-App": re.compile(r"1 · Login-App"),
    "Link per Localhost": re.compile(r"per Localhost|anmelden\([^)]*,\s*true\)|localhost=1"),
}


@pytest.mark.parametrize("name", list(ZUSTAENDE))
def test_schritt3_ohne_fremde_login_app_und_ohne_localhost_link(client, monkeypatch, name):  # noqa: F811
    import rechte
    import settings_store
    werte, token, _ = ZUSTAENDE[name]
    _anmelden(client)
    settings_store.update({**werte, "BOOTSTRAP_CLIENT_ID": "boot-1"})
    monkeypatch.setattr(rechte, "admin_token", lambda: "tok" if token else None)
    seite = client.get("/einrichtung").text
    for was, muster in _VERBOTEN_SCHRITT3.items():
        assert not muster.search(seite), f"{name}: {was} ist wieder da"
    # Der Notweg bleibt; den Weg ohne Anmeldung gibt es, solange keine App angelegt ist.
    schritt3 = seite.split('id="step-3"', 1)[1].split('id="step-4"', 1)[0]
    assert "Fenster zeigt eine Fehlerseite? Adresse hier einfügen" in schritt3
    assert ('id="hand-waehlen"' in schritt3) == (not werte.get("AZURE_APP_CREATED"))


def test_endpunkt_fuer_fremde_login_app_ist_weg(client):  # noqa: F811
    """Lebenszyklus: ohne Feld auch kein Endpunkt, über den BOOTSTRAP_CLIENT_ID von außen
    gesetzt würde."""
    _anmelden(client)
    r = client.post("/api/setup/bootstrap-client", json={"client_id": "x"})
    assert r.status_code in (404, 405), r.status_code


def test_regel_ueberspringt_nur_ausgeblendete_knoepfe():
    """Gegenprobe zur Ausnahme oben: Ein SICHTBARER Knopf hinter dem Primärknopf fällt weiter durch."""
    karte = ('<div class="wizard-step" id="step-2"><div class="step-body">'
             '<button class="btn primary">Speichern</button>{}</div></div>')
    _regel_pruefen(karte.format('<button id="x" style="display:none">DNS</button>'))
    with pytest.raises(AssertionError, match="nach"):
        _regel_pruefen(karte.format('<button id="x">DNS</button>'))


@pytest.mark.parametrize("herab, muss, darf_nicht", [
    ("", "Noch mit Admin-Rechten", "Auf Leserechte zurückgesetzt — Exchange übernimmt"),
    ("2026-11-27T10:00:00Z", "Auf Leserechte zurückgesetzt — Exchange übernimmt", "Noch mit Admin-Rechten"),
])
def test_rechte_text_folgt_dem_herabstufen(client, herab, muss, darf_nicht):  # noqa: F811
    """„Sobald Exchange das übernommen hat, kann ein kopierter Schlüssel nichts mehr ändern“ gilt nur
    NACH dem Herabstufen; vorher hat die App Admin-Rechte. Der Text sagt das je nach Stand —
    sachlich, als zusätzliche Absicherung, ohne den Eindruck zu wecken, der private Schlüssel
    läge offen herum."""
    import settings_store
    _anmelden(client)
    settings_store.update({**_GRUND, **_APP, "RECHTE_HERABGESTUFT": herab})
    block = client.get("/einrichtung").text.split('id="rechte-block"', 1)[1].split("</p>", 2)
    text = " ".join(" ".join(block[:2]).split())
    assert muss in text and darf_nicht not in text, text[:400]
    assert "kopierter Schlüssel" not in text
    # Unter Windows lesen auch lokale Administratoren data\ (install.ps1) — nie „nur für den Dienst“.
    assert "nur für den Dienst lesbar" not in text and "zeigt unten" not in text


def _graph_attrappe(apps_im_tenant):
    """Graph-Attrappe für create_app_registration: Apps nach id, Anfragen werden mitgeschrieben."""
    aufrufe = []

    async def gh(art, url, token, json=None):
        aufrufe.append((art, url, json))
        if art == "get" and "/applications/" in url and "?$select=" in url:
            obj = url.split("/applications/", 1)[1].split("?", 1)[0]
            return apps_im_tenant[obj]
        if art == "get" and "displayName eq" in url:
            name = url.split("displayName eq '", 1)[1].split("'", 1)[0]
            return {"value": [a for a in apps_im_tenant.values() if a["displayName"] == name]}
        if art == "post" and url.endswith("/applications"):
            neu = {"id": "obj-neu", "appId": "app-neu", "displayName": json["displayName"]}
            apps_im_tenant["obj-neu"] = neu
            return neu
        if art == "get" and "servicePrincipals" in url:
            return {"value": [{"id": "sp-1"}]}
        return {}
    return gh, aufrufe


@pytest.mark.parametrize("gespeichert", [False, True])
def test_zweites_relay_im_tenant_nimmt_nicht_die_app_des_ersten(monkeypatch, gespeichert):
    """Schritt 3 auf einem zweiten Relay darf die App des ersten nicht über den gemeinsamen Namen
    „EXO SMTP Relay“ finden — sonst ersetzte es per PATCH alle ihre Schlüssel und sperrte das erste
    Relay aus. Deshalb: eigene App je Installation, Name mit Hostname — auch wenn die gemeinsame
    App als eigene gespeichert ist (Bestandsinstallation aus der Zeit davor)."""
    import asyncio
    import rechte
    import settings_store
    import setup_wizard
    tenant = {"obj-alt": {"id": "obj-alt", "appId": "app-alt", "displayName": "EXO SMTP Relay"}}
    gh, aufrufe = _graph_attrappe(tenant)
    werte = {"PUBLIC_HOSTNAME": "relay2.firma.at", "GATEWAY_NAME": "EXO SMTP Relay"}
    if gespeichert:
        werte.update({"APP_OBJECT_ID": "obj-alt", "CLIENT_ID": "app-alt", "APP_EIGEN": True})
    monkeypatch.setattr(settings_store, "get", lambda k, d=None: werte.get(k, d))
    monkeypatch.setattr(settings_store, "update", lambda d: werte.update(d))
    monkeypatch.setattr(setup_wizard, "_gh", gh)

    async def keine_rolle(token):
        return {"ok": True}
    monkeypatch.setattr(rechte, "adminrolle_zuweisen", keine_rolle)
    ergebnis = asyncio.run(setup_wizard.create_app_registration("tok"))
    assert ergebnis["app_id"] == "app-neu", "die gemeinsame App des anderen Relays wurde genommen"
    assert tenant["obj-neu"]["displayName"] == "EXO SMTP Relay (relay2.firma.at)"
    assert not any(a == "patch" and "obj-alt" in u for a, u, _ in aufrufe), "fremde App verändert"


def test_eigene_app_mit_passendem_namen_wird_wiederverwendet(monkeypatch):
    """Gegenstück: Erneutes Anmelden derselben Installation legt keine zweite App an."""
    import asyncio
    import rechte
    import settings_store
    import setup_wizard
    tenant = {"obj-1": {"id": "obj-1", "appId": "app-1", "displayName": "EXO SMTP Relay (relay.firma.at)"}}
    gh, aufrufe = _graph_attrappe(tenant)
    werte = {"PUBLIC_HOSTNAME": "relay.firma.at", "APP_OBJECT_ID": "obj-1", "CLIENT_ID": "app-1", "APP_EIGEN": True}
    monkeypatch.setattr(settings_store, "get", lambda k, d=None: werte.get(k, d))
    monkeypatch.setattr(settings_store, "update", lambda d: werte.update(d))
    monkeypatch.setattr(setup_wizard, "_gh", gh)

    async def keine_rolle(token):
        return {"ok": True}
    monkeypatch.setattr(rechte, "adminrolle_zuweisen", keine_rolle)
    assert asyncio.run(setup_wizard.create_app_registration("tok"))["app_id"] == "app-1"
    assert not any(a == "post" and u.endswith("/applications") for a, u, _ in aufrufe)


def test_connector_je_relay_und_alter_wird_nur_gelesen(monkeypatch, tmp_path):
    """Gleiche Fehlerklasse wie die App: Hieße der Connector für alle Relays „EXO SMTP Relay -
    Inbound“, überschriebe ein zweites Relay beim Nachziehen IP/Zertifikatsnamen des ersten. Deshalb
    eigener Name je Installation; den alten liest „Prüfen“ nur noch als Rückfall."""
    import exo_setup
    import settings_store
    werte = {"PUBLIC_HOSTNAME": "relay2.firma.at", "GATEWAY_NAME": "EXO SMTP Relay",
             "CLIENT_ID": "app-1", "TENANT_DOMAIN": "firma.onmicrosoft.com"}
    monkeypatch.setattr(settings_store, "get", lambda k, d=None: werte.get(k, d))
    monkeypatch.setattr(settings_store, "update", lambda d: werte.update(d))
    monkeypatch.setattr(exo_setup, "_voraussetzungen", lambda: (True, ""))
    skript = tmp_path / "setup_relay_connector.ps1"
    skript.write_text("")
    monkeypatch.setattr(exo_setup, "SCRIPTS", tmp_path)
    gerufen = {}
    monkeypatch.setattr(exo_setup, "_run", lambda args, timeout=300: gerufen.setdefault("args", args) and {"ok": True, "output": ""})
    monkeypatch.setattr(exo_setup, "_run_inline", lambda body, timeout=300: gerufen.setdefault("inline", body) and {"ok": True, "output": "CONNECTOR-FEHLT"})
    exo_setup.connector_einrichten("relay2.firma.at", ["203.0.113.5"])     # IP-Variante (ohne CA-Zertifikat)
    a = gerufen["args"]
    assert a[a.index("-ConnectorName") + 1] == "EXO SMTP Relay (relay2.firma.at) - Inbound"
    exo_setup.connector_pruefen()
    body = gerufen["inline"]
    assert body.index("EXO SMTP Relay (relay2.firma.at) - Inbound") < body.index("'EXO SMTP Relay - Inbound'")
    assert "Set-InboundConnector" not in body and "New-InboundConnector" not in body


def test_postfachliste_zeigt_die_ursache_nicht_das_ende_des_stacktraces():
    """Der Fehlerkopf zeigt den Anfang der Ausgabe, nicht „Postfachliste: … rder) at
    System.Management.Automation…“ ohne die eigentliche Ursache."""
    import exo_mailboxes
    ausgabe = ("Unhandled exception. System.TypeInitializationException: The type initializer for "
               "'PowerShellConfig' threw an exception. ---> System.IO.IOException: Read-only file system : "
               "'/opt/exo-smtp-relay/.cache'\n" + "\n".join(f"   at Frame{i}.Methode()" for i in range(40)))
    kopf = exo_mailboxes.fehlerkopf(ausgabe)
    assert "Read-only file system" in kopf and "Frame39" not in kopf and kopf.endswith("…")


def test_anmeldefenster_oeffnet_links_am_rand():
    """Das Anmeldefenster darf Anleitung und Einfügefeld nicht verdecken. common.js (aus dem Gateway)
    kennt dafür fensterImKlick(…, 'links'); EIN Aufruf im Relay, über den alle Logins laufen."""
    import pathlib
    html = (pathlib.Path(__file__).resolve().parents[1] / "app" / "webui" / "templates" / "einrichtung.html").read_text(encoding="utf-8")
    aufrufe = re.findall(r"anmeldeFenster\([\s\S]*?\}, '([^']+)', ([^)]+)\)", html)
    assert aufrufe and all(art.strip() == "'links'" for _, art in aufrufe), aufrufe
    js = (pathlib.Path(__file__).resolve().parents[1] / "app" / "webui" / "static" / "common.js").read_text(encoding="utf-8")
    assert "'links'" in js and "availLeft" in js, "gespiegeltes common.js ohne Fensterlage"


def test_pwsh_aufruf_schaltet_skriptblock_logging_ab(monkeypatch, tmp_path):
    """pwsh schreibt beim Laden des EXO-Moduls sonst dessen Quelltext ins Journal (rund 10 MB in
    wenigen Minuten). Unter Linux bekommt jeder Aufruf -SettingsFile mit ausdrücklich abgeschaltetem
    Skriptblock-Logging; unter Windows PowerShell 5.1 (kennt -SettingsFile nicht) bleibt er wie er war."""
    import json
    import config
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "PWSH", "pwsh")
    monkeypatch.setattr(config.sys, "platform", "linux")
    a = config.pwsh_aufruf()
    datei = a[a.index("-SettingsFile") + 1]
    einst = json.loads(open(datei, encoding="utf-8").read())
    assert einst["PowerShellPolicies"]["ScriptBlockLogging"]["EnableScriptBlockLogging"] is False
    monkeypatch.setattr(config, "PWSH", "powershell")
    assert "-SettingsFile" not in config.pwsh_aufruf()


def test_kein_pwsh_aufruf_an_der_gemeinsamen_stelle_vorbei():
    """Eine Stelle für alle PowerShell-Aufrufe (config.pwsh_aufruf) — sonst fehlt die Einstellung wieder."""
    import pathlib
    app = pathlib.Path(__file__).resolve().parents[1] / "app"
    treffer = [f"{p.name}:{i}" for p in app.rglob("*.py") if p.name != "config.py"
               for i, z in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
               if "[config.PWSH" in z.replace(" ", "")]   # Aufruf als Liste — Anzeigen wie "pwsh": config.PWSH zählen nicht
    assert not treffer, treffer


def test_keine_rohe_iso_zeit_in_den_vorlagen():
    """Zeitwerte nie roh ausgeben (nicht „Stand 2026-12-02T23:33:57Z“). Jede Ausgabe eines Feldes mit
    zeit/erfolg/geprueft/herabgestuft im Namen braucht den Filter „ortszeit“ — eine UTC-Zeit kurz
    vor Mitternacht wirkt sonst wie „gestern“."""
    import pathlib
    vorlagen = pathlib.Path(__file__).resolve().parents[1] / "app" / "webui" / "templates"
    roh = [f"{p.name}: {m.group(0)}" for p in vorlagen.glob("*.html")
           for m in re.finditer(r"\{\{ *\(?[a-z_.]*(?:zeit|erfolg|geprueft|herabgestuft)\b[^}]*\}\}",
                                p.read_text(encoding="utf-8"))
           if "| ortszeit" not in m.group(0)]
    assert not roh, roh
    utc = [p.name for p in vorlagen.glob("*.html") if "replace('T', ' ') }} UTC" in p.read_text(encoding="utf-8")]
    assert not utc, utc


def test_ortszeit_rechnet_in_die_eingestellte_zone(monkeypatch):
    """2026-12-02T23:53Z ist in Berlin der 03.12. 00:53 — nicht „gestern“."""
    from webui import deps
    monkeypatch.setattr(deps.settings_store, "get", lambda k, *a: {"LOG_TIMEZONE": "Europe/Berlin"}.get(k))
    assert deps.ortszeit("2026-12-02T23:53:10Z") == "03.12.2026 00:53"
    assert deps.ortszeit("2026-12-02T23:53:10+00:00") == "03.12.2026 00:53"
    assert deps.ortszeit("") == ""
    monkeypatch.setattr(deps.settings_store, "get", lambda k, *a: {"LOG_TIMEZONE": "UTC"}.get(k))
    assert deps.ortszeit("2026-12-02T23:53:10Z") == "02.12.2026 23:53 UTC"
    monkeypatch.setattr(deps.settings_store, "get", lambda k, *a: {"LOG_TIMEZONE": "Mond/Krater"}.get(k))
    assert deps.ortszeit("2026-12-02T23:53:10Z") == "02.12.2026 23:53 UTC"


def test_rechte_des_admin_logins_stehen_vor_dem_knopf(client):  # noqa: F811
    """Microsoft fragt den Admin nach mehreren weitreichenden Rechten, nicht nur nach
    Exchange.ManageAsApp. Jedes angefragte Recht steht mit Zweck vor dem Knopf."""
    import pkce
    _anmelden(client)
    seite = client.get("/einrichtung").text
    assert 'id="login-rechte"' in seite
    block = seite.split('id="login-rechte"', 1)[1].split("</div>", 1)[0]
    for scope in pkce.BOOTSTRAP_SCOPES:
        recht = scope.rsplit("/", 1)[-1]
        assert pkce.BOOTSTRAP_ZWECK.get(recht), f"kein Zweck für {recht}"
        assert pkce.BOOTSTRAP_DIALOG.get(recht), f"keine Dialog-Beschriftung für {recht}"
        assert f"<code>{recht}</code> (im Dialog: „{pkce.BOOTSTRAP_DIALOG[recht]}“) — " in block, recht
    standard = seite.split('id="login-standardrechte"', 1)[1].split("</p>", 1)[0]
    for t in pkce.DIALOG_STANDARD:
        assert f"„{t}“" in standard, t
    assert seite.index('id="login-rechte"') < seite.index('id="login-block"') + 4000


def test_schritt5_listet_geraete_und_beschriftet_jedes_feld(client):  # noqa: F811
    """Ein eingetragenes Gerät erscheint mit Adresse, nicht nur als „1 Gerät“; jedes Handfeld ist
    beschriftet, und Fehlermeldungen verschwinden nach dem Ausfüllen."""
    import relay_hosts
    _anmelden(client)
    relay_hosts.speichern("10.1.5.7", kommentar="Kopierer Empfang")
    try:
        seite = client.get("/einrichtung").text
    finally:
        relay_hosts.entfernen("10.1.5.7")
    schritt = seite.split('id="step-5"', 1)[1].split('id="step-6"', 1)[0]
    assert 'id="geraete-liste"' in schritt and "<code>10.1.5.7</code> — Kopierer Empfang" in schritt
    for feld in ("lern-bereiche", "lern-minuten", "neu-ip", "neu-kommentar"):
        assert f'<label for="{feld}"' in schritt, feld
    assert "oninput=\"meldungWeg('lern-result')\"" in schritt and "oninput=\"meldungWeg('neu-result')\"" in schritt
    assert "btn-sm" not in schritt


def test_smarthost_hinweis_nennt_die_form_der_einrichtung(client):  # noqa: F811
    """Der Hilfetext zur Smarthost-Adresse beschreibt die Form, die die Einrichtung einträgt
    (Erstdomäne: firma.onmicrosoft.com → firma.mail.protection.outlook.com), nicht nur die MX-Form."""
    import setup_wizard
    quelle = Path(setup_wizard.__file__).read_text(encoding="utf-8")
    assert 'initial.replace(".onmicrosoft.com", ".mail.protection.outlook.com")' in quelle
    _anmelden(client)
    hinweis = client.get("/einstellungen").text.split('id="smarthost-hinweis"', 1)[1].split("</span>", 1)[0]
    assert "<code>contoso.onmicrosoft.com</code>" in hinweis
    assert "<code>contoso.mail.protection.outlook.com</code>" in hinweis
    assert "<code>contoso-com.mail.protection.outlook.com</code>" in hinweis


def test_browser_fortsetzen_knopf_verschwindet_beim_einfuegen(client, monkeypatch):  # noqa: F811
    """Nach dem Einfügen der Rückadresse geht es von selbst los — der Knopf „Einrichtung fortsetzen“
    verschwindet dann, sonst sieht es aus, als müsse man ihn noch drücken. Nach einem Fehler kommt er
    als „Erneut versuchen“ zurück."""
    from test_tls_anzeige import _browser

    def schritte(seite):
        seite.evaluate("""() => { window.ANTWORT = new Promise(() => {});
            window.postJSON = () => window.ANTWORT; pasteZeigen('paste');
            const e = document.getElementById('paste-url');
            e.value = 'http://localhost/?code=1.AbC&state=xyz'; e.dispatchEvent(new Event('input')); }""")
        seite.wait_for_timeout(200)
        waehrend = seite.evaluate("() => document.querySelector('#paste [data-fortsetzen-knopf]').checkVisibility()")
        seite.evaluate("""() => { window.postJSON = async () => ({ok: false, error: 'state passt nicht'});
            delete document.getElementById('paste-url').dataset.laeuft; einfuegen('paste'); }""")
        seite.wait_for_timeout(300)
        nachher = seite.evaluate("""() => { const k = document.querySelector('#paste [data-fortsetzen-knopf]');
            return {sichtbar: k.checkVisibility(), text: k.textContent.trim()}; }""")
        return waehrend, nachher
    waehrend, nachher = _browser(monkeypatch, "/einrichtung", schritte)
    assert waehrend is False, "Knopf noch sichtbar, obwohl die Einrichtung schon läuft"
    assert nachher == {"sichtbar": True, "text": "Erneut versuchen"}, nachher


def test_jeder_fortsetzen_knopf_ist_markiert():
    """Alle Einfügefelder (Rückadresse) haben den markierten Knopf, den einfuegen() ausblendet."""
    text = (Path(__file__).resolve().parent.parent / "app/webui/templates/einrichtung.html").read_text(encoding="utf-8")
    knoepfe = re.findall(r'<div class="actions"[^>]*>\s*<button[^>]*onclick="einfuegen\(', text)
    assert len(knoepfe) == 3 and all("data-fortsetzen-knopf" in k for k in knoepfe), knoepfe


@pytest.mark.parametrize("name, soll", [("connector_admin_angemeldet", "Rechte zurücksetzen"), ("connector_admin_ohne_anmeldung", "Rechte zurücksetzen"),
                                        ("herabgestuft", "Erledigt"), ("fremde_app", "Erledigt"), ("app_angelegt", "Ausstehend")])
def test_schritt_4_ist_erst_mit_leserechten_erledigt(client, monkeypatch, name, soll):  # noqa: F811
    import rechte
    import settings_store
    werte, token, _ = ZUSTAENDE[name]
    _anmelden(client)
    settings_store.update(werte)
    monkeypatch.setattr(rechte, "admin_token", lambda: "tok" if token else None)
    kopf = client.get("/einrichtung").text.split('<span class="step-badge">4</span>')[1].split("</div>")[0]
    assert f">{soll}</span>" in kopf


@pytest.mark.parametrize("rechte, offen", [({"eigene_app": True, "herabgestuft": ""}, True), ({"eigene_app": True, "herabgestuft": "2026-12-01"}, False),
                                           ({"eigene_app": False}, False), ({}, False)])
def test_abschluss_wartet_auf_die_leserechte(rechte, offen):
    from webui.routen import einrichtung
    assert (4 in einrichtung.offene_schritte({"connector_created": True, "rechte": rechte})) is offen
