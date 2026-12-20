"""„Port 587 mit Basic Authentication“ gibt es nicht mehr.

Regeln:
* Ein Stand, der auf Basic Authentication stand, wird beim Start nicht still verändert: Konto, Kennwort und
  Client-Werte kommen zuerst verschlüsselt in die Geheimablage (und werden zurückgelesen), erst dann werden die
  Einstellungen geleert. Gelingt das Sichern nicht, bleibt alles, wie es war.
* Der Rückweg steht danach auf „umstellung“: Das Relay stellt nichts zu (die Geräte bekommen 451 und wiederholen),
  bis unter Einstellungen → Rückweg umgestellt ist. Die Seite sagt das; es gibt kein Feld für Konto und Kennwort mehr.
* Im Code gibt es keine Anmeldung mit Konto und Kennwort mehr.
"""
import json
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))
from test_oauth_rueckweg import _seiten, speicher  # noqa: F401,E402

KENNWORT = "geheim-wert-nur-im-test"
ALT = {"EXO_SUBMIT_MODE": "submit", "SUBMIT_USER": "relay@example.com", "SUBMIT_PASSWORD": KENNWORT}


def test_altstand_wird_gesichert_und_erst_dann_geleert(speicher):
    import geheimspeicher
    import smarthost
    s = speicher({**ALT, "SUBMIT_CLIENT_ID": "app-alt"})
    assert smarthost.altstand_sichern() == "gesichert"
    gesichert = json.loads(geheimspeicher.lesen(smarthost.ALTWERTE_NAME))
    assert gesichert == {"SUBMIT_USER": "relay@example.com", "SUBMIT_PASSWORD": KENNWORT, "SUBMIT_CLIENT_ID": "app-alt"}
    assert s.get("EXO_SUBMIT_MODE") == "umstellung"
    assert not s.get("SUBMIT_USER") and not s.get("SUBMIT_PASSWORD") and not s.get("SUBMIT_CLIENT_ID")
    assert KENNWORT not in speicher.datei.read_text(encoding="utf-8"), "das Kennwort darf nicht mehr in den Einstellungen stehen"
    assert smarthost.altstand_sichern() == "", "ein zweiter Lauf ändert nichts"
    assert smarthost.altwerte_gesichert() is True


def test_misslingt_das_sichern_bleibt_alles_wie_es_war(speicher, monkeypatch):
    import geheimspeicher
    import smarthost
    s = speicher(ALT)

    def kaputt(name, wert):
        raise geheimspeicher.GeheimFehler("Platte voll")
    monkeypatch.setattr(geheimspeicher, "schreiben", kaputt)
    assert smarthost.altstand_sichern() == "fehler"
    assert s.get("EXO_SUBMIT_MODE") == "submit" and s.get("SUBMIT_USER") == "relay@example.com"
    assert s.get("SUBMIT_PASSWORD") == KENNWORT, "ohne sichere Kopie wird nichts gelöscht"


def test_altwerte_unter_smarthost_werden_ebenfalls_gesichert_der_weg_bleibt(speicher):
    import smarthost
    s = speicher({"EXO_SUBMIT_MODE": "smarthost", "SUBMIT_PASSWORD": KENNWORT, "EXO_SMARTHOST": "contoso.mail.protection.outlook.com"})
    assert smarthost.altstand_sichern() == "gesichert"
    assert s.get("EXO_SUBMIT_MODE") == "smarthost" and not s.get("SUBMIT_PASSWORD")


def test_nichts_zu_sichern_aendert_nichts(speicher):
    import smarthost
    speicher({"EXO_SUBMIT_MODE": "smarthost"})
    assert smarthost.altstand_sichern() == ""
    assert smarthost.altwerte_gesichert() is False


def test_umstellung_stellt_nichts_zu_und_sagt_warum(speicher):
    """Das Relay bleibt mit 451 stehen (der Handler übersetzt jeden Fehler des Rückwegs in 451): kein Versand,
    kein Verbindungstest, im Dashboard „nicht konfiguriert“."""
    import smarthost
    s = speicher(ALT)
    smarthost.altstand_sichern()
    assert smarthost.modus() == "umstellung"
    with pytest.raises(RuntimeError, match="noch nicht umgestellt"):
        smarthost.send("a@firma.at", ["b@example.net"], b"Subject: x\r\n\r\nx\r\n")
    r = smarthost.verbindungstest()
    assert r["ok"] is False and "noch nicht umgestellt" in r["text"]
    _, dashboard = _seiten(s)
    assert dashboard["rueckweg"]["konfiguriert"] is False and dashboard["rueckweg"]["umstellung"] is True


def test_die_seite_zeigt_die_umstellung_und_kein_feld_fuer_konto_und_kennwort(speicher):
    import smarthost
    s = speicher(ALT)
    smarthost.altstand_sichern()
    seite, _ = _seiten(s)
    assert 'id="umstellung-hinweis"' in seite and "noch nicht umgestellt" in seite
    assert "von früher sind gesichert" in seite
    assert 'id="modus-submit"' not in seite and 'id="SUBMIT_USER"' not in seite and 'id="SUBMIT_PASSWORD"' not in seite
    assert "Port 587 mit Basic Authentication" in seite and 'id="modus-oauth"' in seite
    assert KENNWORT not in seite
    assert 'id="modus-smarthost" checked' not in seite and 'id="modus-oauth" checked' not in seite


def test_dashboard_vorlage_nennt_die_umstellung():
    quelle = (WURZEL / "app/webui/templates/dashboard.html").read_text(encoding="utf-8")
    assert "r.rueckweg.umstellung" in quelle and "gibt es nicht mehr" in quelle


def test_im_code_gibt_es_keine_anmeldung_mit_konto_und_kennwort():
    """Struktur: weder `login(` noch Lesen der alten Felder im Versandweg."""
    quelle = (WURZEL / "app" / "smarthost.py").read_text(encoding="utf-8")
    assert ".login(" not in quelle
    assert 'get("SUBMIT_PASSWORD")' not in quelle.replace("settings_store.get(k)", "")


# ── Die Sicherung der Einstellungen (settings.bak) trägt keine Altwerte mehr ──

def _bak(speicher):
    return speicher.datei.with_suffix(".bak")


def test_nach_der_umstellung_steht_das_alte_kennwort_nirgends_im_klartext(speicher):
    import smarthost
    speicher({**ALT, "SUBMIT_CLIENT_ID": "app-alt"})
    assert smarthost.altstand_sichern() == "gesichert"
    bak = _bak(speicher)
    assert bak.exists(), "die Sicherung entsteht beim Speichern"
    assert KENNWORT not in bak.read_text(encoding="utf-8"), "das alte Kennwort steht noch in settings.bak"
    assert KENNWORT not in speicher.datei.read_text(encoding="utf-8")


def test_eine_aeltere_sicherung_mit_altwerten_wird_beim_start_bereinigt(speicher):
    import smarthost
    speicher({"EXO_SUBMIT_MODE": "smarthost"})
    bak = _bak(speicher)
    bak.write_text(json.dumps({"EXO_SUBMIT_MODE": "submit", "SUBMIT_PASSWORD": KENNWORT, "PUBLIC_HOSTNAME": "relay.example.com"}),
                   encoding="utf-8")
    assert smarthost.altstand_sichern() == ""
    daten = json.loads(bak.read_text(encoding="utf-8"))
    assert daten["SUBMIT_PASSWORD"] == "" and KENNWORT not in bak.read_text(encoding="utf-8")
    assert daten["PUBLIC_HOSTNAME"] == "relay.example.com", "der Rest der Sicherung bleibt brauchbar"


def test_jedes_bewusst_geleerte_geheimnis_bleibt_nicht_in_der_sicherung(speicher):
    """Allgemein, nicht nur für den entfallenen Weg: Wer ein Kennwort löscht, will es auch aus der Sicherung loswerden."""
    s = speicher({"DIREKT_SMARTHOST_PW": "direkt-geheim-nur-im-test", "ADMIN_PASSWORD_HASH": "hash-bleibt"})
    s.update({"DIREKT_SMARTHOST_PW": ""})
    text = _bak(speicher).read_text(encoding="utf-8")
    assert "direkt-geheim-nur-im-test" not in text


def test_nicht_geleerte_geheimnisse_bleiben_fuer_die_wiederherstellung_in_der_sicherung(speicher):
    s = speicher({"ADMIN_PASSWORD_HASH": "hash-bleibt", "DIREKT_SMARTHOST_PW": "direkt-geheim-nur-im-test"})
    s.update({"PUBLIC_HOSTNAME": "relay.example.com"})
    daten = json.loads(_bak(speicher).read_text(encoding="utf-8"))
    assert daten["ADMIN_PASSWORD_HASH"] == "hash-bleibt" and daten["DIREKT_SMARTHOST_PW"] == "direkt-geheim-nur-im-test"


def test_unlesbare_alte_datei_ueberlebt_die_bereinigung_unveraendert(speicher):
    import settings_store
    speicher({})
    assert settings_store._sicherung_inhalt(b"{kaputt", {}) == b"{kaputt"
    assert settings_store._sicherung_inhalt(b"[1]", {}) == b"[1]"
