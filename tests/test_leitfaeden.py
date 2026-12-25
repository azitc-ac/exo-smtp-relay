"""Leitfäden unter docs/leitfaeden/ sagen dasselbe wie die Oberfläche.

Regeln (docs/entwicklung.md, Abschnitt „Leitfäden für Anwender“):
* Beschriftungen der Oberfläche stehen im Leitfaden in „Anführungszeichen“ — jede muss in den
  Vorlagen oder im Code vorkommen.
* Pfade „Einstellungen → Karte“ — jede Karte muss es als Überschrift geben.
* Wörtliche Statuszeilen und Meldungen stehen in Blöcken ```oberflaeche — jede Zeile muss im
  Code vorkommen (Zahlen sind Platzhalter).
* Jeder Leitfaden hat den festen Aufbau.

Gegenprobe: jede Art Abweichung wird an einem veränderten Text vorgeführt; ohne sie wäre der
grüne Lauf nichts wert."""
import html
import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

from test_oberflaeche import _anmelden, client  # noqa: E402,F401  (Fixture)

LEITFADEN = WURZEL / "docs" / "leitfaeden"
AUFBAU = ["Ziel", "Wann brauche ich das", "Voraussetzungen", "Schritte", "Was du danach siehst",
          "So prüfst du es", "Typische Fehlerbilder und Lösung", "Rückbau"]


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(t))


def _quellen() -> str:
    teile = []
    for muster in ("app/webui/templates/*.html", "app/webui/static/*.js", "app/*.py", "app/webui/routen/*.py"):
        for p in sorted(WURZEL.glob(muster)):
            teile.append(p.read_text(encoding="utf-8"))
    return _norm("\n".join(teile))


def _ueberschriften() -> set[str]:
    kopf = set()
    for p in (WURZEL / "app/webui/templates").glob("*.html"):
        for m in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>", p.read_text(encoding="utf-8"), re.S):
            t = re.sub(r"\{\{.*?\}\}|<[^>]+>", "", m.group(1))
            kopf.add(_norm(t).strip())
    return kopf


def _fachtext(text: str) -> str:
    """Ohne Codeblöcke."""
    return re.sub(r"```.*?```", "", text, flags=re.S)


def _bloecke(text: str) -> list[str]:
    return re.findall(r"```oberflaeche\n(.*?)```", text, re.S)


def pruefe(text: str, quellen: str | None = None, kopf: set[str] | None = None) -> list[str]:
    """Alle Abweichungen eines Leitfadens gegen Oberfläche und Code."""
    quellen = quellen if quellen is not None else _quellen()
    kopf = kopf if kopf is not None else _ueberschriften()
    fehler = []

    kapitel = re.findall(r"^## (.+)$", text, re.M)
    if kapitel != AUFBAU:
        fehler.append(f"Aufbau weicht ab: {kapitel} statt {AUFBAU}")

    fach = _fachtext(text)
    for roh in re.findall(r"„([^“\n]+)“", fach):
        for teil in roh.split(" → "):
            if _norm(teil).strip() not in quellen:
                fehler.append(f"Beschriftung nicht in der Oberfläche: „{teil}“")

    # „Einstellungen → Reiter → Karte“: Der Reiter darf davor stehen, geprüft wird die Karte.
    reiter = re.findall(r'role="tab" data-reiter="[^"]+"[^>]*>([^<]+)</a>',
                        (WURZEL / "app/webui/templates/einstellungen.html").read_text(encoding="utf-8"))
    assert reiter, "Reiter der Einstellungen nicht gefunden"
    for m in re.finditer(r"\b(?:Einstellungen|Relay|Einrichtung) → (?:(?:" + "|".join(map(re.escape, reiter))
                         + r") → )?([^→„“`,.:()\n]+)", fach):
        karte = m.group(1).strip()
        if not any(karte == k or karte.startswith(k + " ") for k in kopf):
            fehler.append(f"Karte ohne Überschrift: {karte}")

    for block in _bloecke(text):
        for zeile in block.splitlines():
            zeile = _norm(zeile).strip()
            if not zeile or zeile in quellen:
                continue
            for stueck in re.split(r"\d+|\s·\s", zeile):
                stueck = stueck.strip()
                if len(stueck) > 3 and stueck not in quellen:
                    fehler.append(f"Meldung nicht im Code: {stueck}")
    return fehler


def _leitfaeden() -> list[Path]:
    return sorted(LEITFADEN.glob("*.md"))


def test_es_gibt_den_direktversand_leitfaden():
    assert (LEITFADEN / "direktversand.md").exists()


def test_jeder_leitfaden_stimmt_mit_der_oberflaeche_ueberein():
    quellen, kopf = _quellen(), _ueberschriften()
    for p in _leitfaeden():
        assert pruefe(p.read_text(encoding="utf-8"), quellen, kopf) == [], p.name


def test_gegenprobe_jede_art_abweichung_wird_gefunden():
    """Ohne diese Probe könnte `pruefe` leer durchlaufen und alles für gut halten."""
    text = (LEITFADEN / "direktversand.md").read_text(encoding="utf-8")
    quellen, kopf = _quellen(), _ueberschriften()
    assert pruefe(text, quellen, kopf) == []
    mutationen = {
        "Beschriftung": ("„Port 25 prüfen“", "„Port 25 testen“"),
        "Pfad": ("Einstellungen → Erweitert → Direktversand. Oben", "Einstellungen → Versandkarte. Oben"),
        "Statuszeile": ("Direktversand läuft ·", "Direktversand arbeitet ·"),
        "Meldung": ("Relay nur an Empfänger im eigenen Tenant\n", "Relay nur an Empfänger im Tenant\n"),
        "Abschnitt": ("\n## Rückbau\n", "\n## Zurück\n"),
        "Reihenfolge": ("\n## So prüfst du es\n", "\n## So prüfst du es\n\n## Ziel\n"),
    }
    for art, (alt, neu) in mutationen.items():
        assert alt in text, f"Mutation {art} trifft nichts — Gegenprobe wertlos"
        assert pruefe(text.replace(alt, neu, 1), quellen, kopf), f"{art}: Abweichung unbemerkt"


def test_leitfaden_beantwortet_die_stolpersteine():
    text = (LEITFADEN / "direktversand.md").read_text(encoding="utf-8")
    assert "ob der Direktversand läuft" in text and "Statuszeile" in text          # wo steht, ob er läuft
    assert "Was „Selbst zustellen“ bedeutet" in text                              # was heißt das
    assert "Testrechner" in text and "Erlaubte Netze" in text and "Darf extern senden" in text
    assert "Testmail" in text and "darf extern senden" in text                         # Testmail, Gerät extern erlaubt
    assert "Antwort des eigenen Postfix" in text and "status=sent" in text          # nicht „Antwort von Exchange“


def test_readme_verlinkt_die_leitfaeden():
    readme = (WURZEL / "README.md").read_text(encoding="utf-8")
    for p in _leitfaeden():
        assert f"docs/leitfaeden/{p.name}" in readme, p.name


def test_testmail_vorlage_zweimal_ohne_doppelte_ids(client):  # noqa: F811
    """Dieselbe Vorlage in Rückweg und Direktversand: keine Kopie, aber auch keine doppelten ids."""
    import relay_hosts
    _anmelden(client)
    relay_hosts.speichern("192.0.2.10", kommentar="Scanner", extern=True)
    seite = client.get("/einstellungen").text
    ids = re.findall(r'\sid="([^"]+)"', seite)
    doppelt = {i for i in ids if ids.count(i) > 1}
    assert not doppelt, doppelt
    assert 'id="testmail-btn"' in seite and 'id="direkt-testmail-btn"' in seite
    direkt = seite.split('id="direkt-testmail-karte"', 1)[1].split("</fieldset>", 1)[0]
    assert "testmailSenden(this, 'direkt-testmail')" in direkt


def test_testmail_ergebnis_nennt_den_weg(client):  # noqa: F811
    """Über den Direktversand: Antwort des eigenen Postfix, nicht „von Exchange“; sonst wie bisher."""
    import settings_store
    _anmelden(client)
    lauf = {"zeit": "2026-12-06T10:00:00Z", "ok": True, "von": "a@example.com", "an": "b@example.net",
            "geraet": "192.0.2.10", "mid": "<x@example.com>", "antwort": "250 2.0.0 Ok: queued as ABC",
            "ziel": "Direktversand (mta:25)"}
    settings_store.update({"TESTMAIL_LAUF": lauf})
    seite = client.get("/einstellungen").text
    assert "Antwort des eigenen Postfix: <code>250 2.0.0 Ok: queued as ABC</code>" in seite
    assert "Antwort von Exchange" not in seite.split('id="direkt-testmail-ergebnis"', 1)[1][:900]
    settings_store.update({"TESTMAIL_LAUF": {**lauf, "ziel": "mail.example.com:25", "antwort": "250 Queued"}})
    seite = client.get("/einstellungen").text
    assert "Antwort von Exchange: <code>250 Queued</code>" in seite


def test_schritt_6_sagt_nach_der_testmail_was_noch_fehlt(client):  # noqa: F811
    import settings_store
    _anmelden(client)
    lauf = {"zeit": "2026-12-01T12:00:00Z", "ok": True, "von": "a@example.com", "an": "b@example.com", "geraet": "192.0.2.10",
            "mid": "<1@x>", "ziel": "mail.example.com:25", "antwort": "250 Queued", "fehler": ""}
    settings_store.update({"SETUP_COMPLETE": False, "TESTMAIL_LAUF": lauf})
    kopf = client.get("/einrichtung").text.split('id="step-6"')[1].split('class="step-body"')[0]
    assert "Testmail ok, noch abschließen" in kopf and "Ausstehend" not in kopf
    settings_store.update({"TESTMAIL_LAUF": {**lauf, "ok": False, "fehler": "550"}})
    kopf = client.get("/einrichtung").text.split('id="step-6"')[1].split('class="step-body"')[0]
    assert "Ausstehend" in kopf


def test_hinweis_zur_leeren_ip_steht_nur_einmal():
    from pathlib import Path
    vorlage = (Path(__file__).parent.parent / "app/webui/templates/einrichtung.html").read_text(encoding="utf-8")
    felder = vorlage.split("macro connector_felder(")[1].split("endmacro")[0]
    assert "{% if e.connector_variante != 'zertifikat' %}<span class=\"hint\">Leer lassen nur" in felder
