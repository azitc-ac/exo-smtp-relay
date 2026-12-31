"""Sichtbares „Von“ und Listen je Gerät (geraete_regeln): erst melden, Ablehnen nur mit Schalter; die Listen sind
optional und begrenzen Umschlag UND Von. Bestehende Geräte gehen nach dem Update unverändert durch.

Die Handler-Fälle laufen über `test_empfaenger_bilanz.lage` (Ersatz-Smarthost mit Mitschrift): Eine Ablehnung muss als
5xx beim Gerät ankommen, und es darf nichts zugestellt sein."""
import sqlite3

import pytest

import bilanz
import geraete_regeln
import relay_hosts
from test_empfaenger_bilanz import lage  # noqa: F401  (Fixture)

GERAET = "192.0.2.30"


def _mail(von: str | None = "scanner@firma.at") -> bytes:
    kopf = f"From: {von}\r\n" if von is not None else ""
    return (kopf + "To: chefin@firma.at\r\nSubject: Scan\r\nMessage-ID: <1@x>\r\n\r\nAnbei.\r\n").encode()


def _zaehler(name: str) -> int:
    return int(bilanz.stand().get(name, 0) or 0)


# ── A: Von-Prüfung ───────────────────────────────────────────────────────────
def test_fremdes_von_kommt_bei_ausgeschaltetem_schalter_an_und_wird_gezaehlt(lage):  # noqa: F811
    vorher = _zaehler("von_fremd")
    antwort = lage.lauf(["chefin@firma.at"], inhalt=_mail("Chef <chef@example.net>"))
    assert antwort.startswith("250"), antwort
    assert [r for r, _ in lage.angenommen] == ["chefin@firma.at"]
    assert _zaehler("von_fremd") == vorher + 1
    assert "example.net" in geraete_regeln.zuletzt()["text"]


def test_fremdes_von_wird_mit_schalter_beim_geraet_abgelehnt(lage, einstellungen):  # noqa: F811
    einstellungen[geraete_regeln.SCHALTER] = True
    antwort = lage.lauf(["chefin@firma.at"], inhalt=_mail("chef@example.net"))
    assert antwort.startswith("550 5.7.1"), antwort
    assert not lage.angenommen and not lage.inhalte, "abgelehnt, aber doch zugestellt"
    abw = {a["ip"]: a for a in relay_hosts.abgewiesene()}
    assert "fremde Domäne im Von: example.net" in abw[GERAET]["grund"]


def test_ohne_lesbares_von_getrennt_gezaehlt_und_so_benannt(lage, einstellungen):  # noqa: F811
    fremd, ohne = _zaehler("von_fremd"), _zaehler("von_unlesbar")
    assert lage.lauf(["chefin@firma.at"], inhalt=_mail(None)).startswith("250")
    assert (_zaehler("von_fremd"), _zaehler("von_unlesbar")) == (fremd, ohne + 1)
    assert "ohne lesbares Von" in geraete_regeln.zuletzt()["text"]
    einstellungen[geraete_regeln.SCHALTER] = True
    assert lage.lauf(["chefin@firma.at"], inhalt=_mail("kaputt")).startswith("550")


@pytest.mark.parametrize("von", ["scanner@firma.at, chef@example.net", "scanner@sub.firma.at"])
def test_alle_adressen_im_von_muessen_passen_subdomaene_gilt_als_fremd(lage, einstellungen, von):  # noqa: F811
    einstellungen[geraete_regeln.SCHALTER] = True
    assert lage.lauf(["chefin@firma.at"], inhalt=_mail(von)).startswith("550")


def test_eigenes_von_geht_mit_schalter_durch(lage, einstellungen):  # noqa: F811
    einstellungen[geraete_regeln.SCHALTER] = True
    assert lage.lauf(["chefin@firma.at"], inhalt=_mail("Scanner <Scanner@Firma.at>")).startswith("250")


# ── B: Listen je Gerät ───────────────────────────────────────────────────────
def test_absenderliste_prueft_auch_das_von(lage):  # noqa: F811
    assert geraete_regeln.speichern(GERAET, absender="scanner@firma.at") == ""
    antwort = lage.lauf(["chefin@firma.at"], inhalt=_mail("chefin@firma.at"))
    assert antwort == "550 5.7.1 Absender für dieses Gerät nicht freigegeben", antwort
    assert not lage.angenommen
    grund = {a["ip"]: a for a in relay_hosts.abgewiesene()}[GERAET]["grund"]
    assert "chefin@firma.at" in grund and "Feld „Nur diese Absender“" in grund
    assert lage.lauf(["chefin@firma.at"], inhalt=_mail("scanner@firma.at")).startswith("250")


def test_absenderliste_mit_domaene_und_umschlag(lage):  # noqa: F811
    assert geraete_regeln.speichern(GERAET, absender="@firma.at") == ""
    assert lage.lauf(["chefin@firma.at"], inhalt=_mail("wer@firma.at")).startswith("250")
    geraete_regeln.speichern(GERAET, absender="nur@firma.at")
    assert lage.lauf(["chefin@firma.at"], absender="scanner@firma.at", inhalt=_mail("nur@firma.at")).startswith("550")


def test_empfaengerliste_lehnt_die_ganze_mail_ab(lage):  # noqa: F811
    assert geraete_regeln.speichern(GERAET, empfaenger="chefin@firma.at", extern=True) == ""
    antwort = lage.lauf(["chefin@firma.at", "kunde@example.net"], inhalt=_mail())
    assert antwort == "550 5.7.1 Empfänger für dieses Gerät nicht freigegeben", antwort
    assert not lage.angenommen and not lage.inhalte


def test_leerer_umschlag_bleibt_abgelehnt_mit_und_ohne_liste(lage):  # noqa: F811
    ohne = lage.lauf(["chefin@firma.at"], absender="", inhalt=_mail())
    geraete_regeln.speichern(GERAET, absender="scanner@firma.at")
    mit = lage.lauf(["chefin@firma.at"], absender="", inhalt=_mail())
    assert ohne == mit and ohne.startswith("550"), (ohne, mit)
    assert not lage.angenommen


def test_listen_eingabe_wird_geprueft(lage):  # noqa: F811
    assert "gehört nicht zu diesem Tenant" in geraete_regeln.speichern(GERAET, absender="x@example.net")
    assert "Nur diese Absender" in geraete_regeln.speichern(GERAET, absender="kein eintrag!")
    assert "nicht extern senden" in geraete_regeln.speichern(GERAET, empfaenger="kunde@example.net", extern=False)
    assert geraete_regeln.lesen(GERAET) == {"absender": [], "empfaenger": []}, "abgelehnte Eingabe trotzdem gespeichert"


def test_loeschen_des_geraets_nimmt_die_listen_mit(lage):  # noqa: F811
    geraete_regeln.speichern(GERAET, absender="scanner@firma.at")
    from fastapi.testclient import TestClient
    from webui.app import app
    from webui.deps import _check_auth
    app.dependency_overrides[_check_auth] = lambda: "test"
    try:
        r = TestClient(app, base_url="https://testserver").post("/api/relay/geraet/loeschen", json={"ip": GERAET})
    finally:
        app.dependency_overrides.pop(_check_auth, None)
    assert r.json()["ok"]
    assert geraete_regeln.lesen(GERAET) == {"absender": [], "empfaenger": []}


# ── Bestand ──────────────────────────────────────────────────────────────────
def test_alte_datenbank_dieselbe_mail_geht_wie_vorher_durch(lage, tmp_path, monkeypatch):  # noqa: F811
    """Geräteliste aus einer Fassung ohne Listen-Tabelle: Umschlag eigen, Von fremd, Schalter aus → zugestellt."""
    alt = tmp_path / "alt.db"
    c = sqlite3.connect(alt)
    c.execute("CREATE TABLE hosts (ip TEXT PRIMARY KEY, dns TEXT NOT NULL DEFAULT '', kommentar TEXT NOT NULL DEFAULT '',"
              " ansprechpartner TEXT NOT NULL DEFAULT '', extern INTEGER NOT NULL DEFAULT 0, gelernt INTEGER NOT NULL"
              " DEFAULT 0, erstellt TEXT NOT NULL DEFAULT '', letzte_mail TEXT NOT NULL DEFAULT '')")
    c.execute("INSERT INTO hosts (ip, kommentar, extern) VALUES (?, 'Kopierer', 1)", (GERAET,))
    c.commit()
    c.close()
    monkeypatch.setattr(relay_hosts, "DB_PATH", alt)
    antwort = lage.lauf(["chefin@firma.at"], inhalt=_mail("chef@example.net"))
    assert antwort.startswith("250"), antwort
    assert [r for r, _ in lage.angenommen] == ["chefin@firma.at"]


# ── Sicherung und Rücksicherung ──────────────────────────────────────────────
def test_sicherung_enthaelt_die_listen_und_alte_sicherung_laesst_sich_zurueckspielen(lage):  # noqa: F811
    """Die Listen liegen in relay_hosts.db und reisen mit. Eine Sicherung aus einer Fassung ohne die Tabelle spielt
    sich zurück; danach gelten keine Listen (Stand jener Sicherung), und die Prüfung läuft ohne Fehler."""
    import backup_manager
    alt = backup_manager._db_lesen(relay_hosts.DB_PATH)          # vor den Listen: ohne Tabelle geraete_regeln
    assert b"geraete_regeln" not in alt
    geraete_regeln.speichern(GERAET, absender="scanner@firma.at")
    mit = backup_manager._db_lesen(relay_hosts.DB_PATH)
    geraete_regeln.entfernen(GERAET)
    backup_manager._db_schreiben(relay_hosts.DB_PATH, mit)
    assert geraete_regeln.lesen(GERAET)["absender"] == ["scanner@firma.at"]
    backup_manager._db_schreiben(relay_hosts.DB_PATH, alt)
    assert geraete_regeln.lesen(GERAET) == {"absender": [], "empfaenger": []}
    assert lage.lauf(["chefin@firma.at"], inhalt=_mail("chefin@firma.at")).startswith("250")
