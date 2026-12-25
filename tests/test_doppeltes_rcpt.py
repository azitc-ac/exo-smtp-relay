"""Dieselbe Adresse mehrfach im SMTP-Dialog (RCPT TO x, RCPT TO x — auch Chefin@ und chefin@): EINE Übergabe, EIN Ergebnis in der
Bilanz, 250 an das Gerät. Die Wiederholung desselben Dialogs (auch in anderer Schreibweise oder Reihenfolge) bekommt 250, ohne dass
die Nachricht noch einmal übergeben wird. Vorher: Chefin@/chefin@ gingen beide in die Übergabe, die Bilanz meldete „doppelt“ und
das Gerät bekam 451, obwohl schon übergeben war."""
import pytest

from test_dashboard import _lauf, anlage  # noqa: F401  (Fixture anlage)

import bilanz
import direktweg
import mail_audit
import smarthost

A = "chefin@firma.at"


@pytest.fixture
def uebergaben(anlage, monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(direktweg, "_UEBERGEBEN_DATEI", None, raising=False)
    gesendet = []
    monkeypatch.setattr(smarthost, "send", lambda mf, rcpts, c, **kw: gesendet.append(list(rcpts)) or {"abgelehnt": {}})
    monkeypatch.setattr(direktweg, "senden", lambda mf, rcpts, c, **kw: gesendet.append(list(rcpts)) or {"abgelehnt": {}})
    return gesendet


def _offen():
    return {k: v for k, v in bilanz.stand().items() if v}


@pytest.mark.parametrize("liste", [(A, A), ("Chefin@firma.at", A), (A, "CHEFIN@firma.at", A),
                                   ("kunde@extern.example", "Kunde@Extern.example")])
def test_doppelte_adresse_eine_uebergabe_250_und_bilanz_ohne_doppelt(uebergaben, liste):
    antwort = _lauf("10.1.5.30", empfaenger=liste)
    assert antwort.startswith("250"), antwort
    assert len(uebergaben) == 1 and uebergaben[0] == [liste[0]], uebergaben      # die erste Schreibweise bleibt
    assert not _offen().get("doppelt") and not _offen().get("luecke"), _offen()


def test_protokoll_zeigt_die_adresse_einmal(uebergaben):
    _lauf("10.1.5.30", empfaenger=("Chefin@firma.at", A))
    ev = mail_audit.query_events(limit=3)
    assert ev and all(len(e["recipients"]) == 1 for e in ev if e.get("recipients")), [e.get("recipients") for e in ev]


def test_wiederholung_in_anderer_schreibweise_bekommt_250_ohne_neue_uebergabe(uebergaben):
    kopf = b"Message-ID: <1@drucker>\r\n"             # erst damit ist es dieselbe Mail (direktweg.wiedererkennbar)
    assert _lauf("10.1.5.30", empfaenger=("Chefin@firma.at", A), kopf=kopf).startswith("250")
    assert len(uebergaben) == 1
    assert _lauf("10.1.5.30", empfaenger=(A, "Chefin@firma.at"), kopf=kopf).startswith("250")      # umgekehrt, wie ein Gerät es wiederholt
    assert _lauf("10.1.5.30", empfaenger=("CHEFIN@firma.at",), kopf=kopf).startswith("250")
    assert len(uebergaben) == 1, f"die Wiederholung darf nicht noch einmal übergeben: {uebergaben}"
    assert not _offen().get("doppelt"), _offen()


def test_verschiedene_adressen_bleiben_verschieden(uebergaben):
    assert _lauf("10.1.5.30", empfaenger=(A, "lager@firma.at")).startswith("250")
    assert len(uebergaben) == 1 and sorted(uebergaben[0]) == sorted([A, "lager@firma.at"])
