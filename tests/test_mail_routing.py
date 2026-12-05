"""Mail-Routing im Relay: direktweg.aufteilen über den gespiegelten routing_kern.

Rot, sobald
  * die Aufteilung für irgendeine Schalterkombination der bisherigen Einstellungen anders
    ausfällt als die Fassung vor dem Kern (Goldtest, Referenz unten wörtlich erhalten),
  * eine Domänen-Route `exo` nicht vor der Route für externe Empfänger gilt,
  * eine Route auf `direkt` bei ausgeschaltetem oder gesperrtem Direktversand nicht auf
    Exchange Online zurückfällt,
  * die Vorgaben ab Werk nicht mehr „externe Empfänger direkt“ heißen,
  * der Kern Einstellungen liest, die /api/einstellungen nicht sperrt.
"""
import itertools
import logging

import pytest

import direktversand
import direktweg
import routing_kern
import settings_store

HOST = "relay.firma.at"
LISTE = {"chefin@firma.at", "@filiale.example.com"}
ADRESSEN = ["chefin@firma.at",            # bekannte Adresse
            "tippfehler@firma.at",        # eigene Domäne, Adresse unbekannt
            "wer@filiale.example.com",    # @domain von Hand
            "wer@firma.onmicrosoft.com",  # Startdomäne (TENANT_DOMAIN)
            "kunde@example.net", "Kunde@Example.NET", "b@contoso.com",
            "ohne-domaene"]


# ── Referenz für den Vergleichstest ───────────────────────────────────────────

def _alt_ist_extern(adresse: str) -> bool:
    import exo_mailboxes
    import smtp_relay
    a = (adresse or "").strip().lower()
    if "@" not in a:
        return False
    bekannt = exo_mailboxes.known_addresses()
    if not bekannt or smtp_relay.ist_intern(a, bekannt):
        return False
    return a.rsplit("@", 1)[-1] not in smtp_relay._eigene_domaenen()


def _alt_aufteilen(empfaenger: list[str]) -> tuple[list[str], list[str]]:
    if not empfaenger:
        return [], []
    if not direktversand.aktiv():
        return [], list(empfaenger)
    grund = direktweg.sperre()
    if grund:
        if any(_alt_ist_extern(r) for r in empfaenger):
            direktweg.log.warning("Direktversand eingeschaltet, aber gesperrt (%s) — Post geht über "
                                  "Exchange Online", grund)
        return [], list(empfaenger)
    direkt = [r for r in empfaenger if _alt_ist_extern(r)]
    return direkt, [r for r in empfaenger if r not in direkt]


@pytest.fixture
def lage(einstellungen, monkeypatch, tmp_path):
    import config
    import exo_mailboxes
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    liste = {"wert": set(LISTE)}
    monkeypatch.setattr(exo_mailboxes, "known_addresses", lambda: set(liste["wert"]))
    einstellungen.update({"PUBLIC_HOSTNAME": HOST, "TENANT_DOMAIN": "firma.onmicrosoft.com",
                          "DIREKT_ENABLED": True})
    einstellungen["_liste"] = liste
    return einstellungen


def _empfaengerlisten():
    yield []
    for a in ADRESSEN:
        yield [a]
    yield list(ADRESSEN)
    yield list(reversed(ADRESSEN))
    yield ["kunde@example.net", "kunde@example.net", "chefin@firma.at"]


@pytest.mark.parametrize("aktiv,betrieb,hostname,liste", list(itertools.product(
    [False, True], ["docker", "windows", "systemd"], [HOST, ""], ["gefuellt", "leer"])))
def test_goldtest_neue_aufteilung_wie_die_alte(lage, monkeypatch, caplog, aktiv, betrieb,
                                               hostname, liste):
    monkeypatch.setenv("RELAY_BETRIEBSART", betrieb)
    lage["DIREKT_ENABLED"] = aktiv
    lage["PUBLIC_HOSTNAME"] = hostname
    lage["_liste"]["wert"] = set(LISTE) if liste == "gefuellt" else set()
    for empf in _empfaengerlisten():
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="direktweg"):
            alt = _alt_aufteilen(list(empf))
        warn_alt = [r.getMessage() for r in caplog.records]
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="direktweg"):
            neu = direktweg.aufteilen(list(empf))
        warn_neu = [r.getMessage() for r in caplog.records]
        assert neu == alt, f"{empf}: neu {neu} ≠ alt {alt}"
        assert warn_neu == warn_alt, f"{empf}: Warnung neu {warn_neu} ≠ alt {warn_alt}"


def test_goldtest_deckt_beide_wege_und_die_warnung_ab(lage, monkeypatch, caplog):
    """Der Goldtest wäre wertlos, wenn alle Kombinationen nur „alles über Exchange“ ergäben."""
    direkt, exo = direktweg.aufteilen(list(ADRESSEN))
    assert direkt == ["kunde@example.net", "Kunde@Example.NET", "b@contoso.com"]
    assert "chefin@firma.at" in exo and "ohne-domaene" in exo
    lage["PUBLIC_HOSTNAME"] = ""
    with caplog.at_level(logging.WARNING, logger="direktweg"):
        assert direktweg.aufteilen(["kunde@example.net"]) == ([], ["kunde@example.net"])
    assert any("eingeschaltet, aber gesperrt" in r.getMessage() for r in caplog.records)


# ── Rangfolge und Rückfall ───────────────────────────────────────────────────

def test_vorgaben_ab_werk():
    assert settings_store.DEFAULTS["EXTERN_ROUTE"] == routing_kern.DIREKT
    assert settings_store.DEFAULTS["DOMAIN_ROUTES"] == {}


def test_ausdrueckliche_exo_route_geht_vor(lage):
    lage["DOMAIN_ROUTES"] = {"example.net": "exo"}
    assert direktweg.aufteilen(["kunde@example.net", "b@contoso.com", "chefin@firma.at"]) == \
        (["b@contoso.com"], ["kunde@example.net", "chefin@firma.at"])


def test_externroute_exo_schickt_alles_ueber_exchange(lage):
    lage["EXTERN_ROUTE"] = ""
    assert direktweg.aufteilen(["kunde@example.net"]) == ([], ["kunde@example.net"])


@pytest.mark.parametrize("sperre", ["aus", "windows", "ohne_hostname"])
def test_route_auf_direkt_faellt_ohne_bereitschaft_auf_exchange(lage, monkeypatch, sperre):
    lage["DOMAIN_ROUTES"] = {"example.net": "direkt"}
    if sperre == "aus":
        lage["DIREKT_ENABLED"] = False
    elif sperre == "windows":
        monkeypatch.setenv("RELAY_BETRIEBSART", "windows")
    else:
        lage["PUBLIC_HOSTNAME"] = ""
    assert not direktweg.bereit()
    empf = ["kunde@example.net", "b@contoso.com", "chefin@firma.at"]
    assert direktweg.aufteilen(empf) == ([], empf)


def test_unbekanntes_ziel_faellt_auf_exchange(lage):
    """Ein Ziel, das es im Relay nicht gibt (etwa aus einer Gateway-Einstellungsdatei), ist
    ungültig — Exchange Online statt ins Leere."""
    lage["DOMAIN_ROUTES"] = {"example.net": "onprem"}
    lage["EXTERN_ROUTE"] = "onprem"
    assert direktweg.aufteilen(["kunde@example.net", "b@contoso.com"]) == \
        ([], ["kunde@example.net", "b@contoso.com"])


def test_routing_schluessel_sind_die_des_kerns():
    """/api/einstellungen sperrt direktweg.ROUTING_SCHLUESSEL — es müssen genau die sein, die der
    Kern liest, sonst ließe sich ein neuer Schlüssel ohne Oberfläche setzen."""
    import pathlib

    from test_defaults_gespiegelt import zugriffe
    gelesen, _, _ = zugriffe(pathlib.Path(routing_kern.__file__).read_text(encoding="utf-8"))
    assert gelesen == set(direktweg.ROUTING_SCHLUESSEL)
