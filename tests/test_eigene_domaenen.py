"""Eine Domäne, deren Postfächer alle im lokalen Exchange liegen, gehört trotzdem zum Tenant."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import direktweg  # noqa: E402
import exo_mailboxes  # noqa: E402
import relay_hosts  # noqa: E402
import settings_store  # noqa: E402
import smtp_relay  # noqa: E402
from ps_lauf import ps_run  # noqa: E402

CLOUD, LOKAL, IP = "firma-a.example", "firma-b.example", "10.99.0.30"
ANTWORT = {"mailboxes": [
    {"primary": f"chef@{CLOUD}", "DisplayName": "Chef", "RecipientTypeDetails": "UserMailbox", "addresses": f"SMTP:chef@{CLOUD}"},
    {"primary": f"max@{LOKAL}", "DisplayName": "Max", "RecipientTypeDetails": "MailUser",
     "addresses": [f"SMTP:max@{LOKAL}", f"smtp:m.muster@{LOKAL}"]}], "domaenen": [CLOUD, "Firma-B.example"]}


@pytest.fixture
def anlage(monkeypatch, tmp_path):
    """Echte Abfrage bis auf den PowerShell-Prozess, echter Cache auf der Platte."""
    werte = {"SMTP_RELAY_ENABLED": True, "TENANT_DOMAIN": "firma.onmicrosoft.com", "REINJECT_MODE": "smtp", "CLIENT_ID": "x"}
    monkeypatch.setattr(settings_store, "get", lambda k, *a, **kw: werte.get(k))
    attrappe = tmp_path / "vorhanden"
    attrappe.write_bytes(b"x")
    monkeypatch.setattr(exo_mailboxes, "AUTH_CERT_PATH", attrappe)
    monkeypatch.setattr(exo_mailboxes, "CACHE_PATH", tmp_path / "mailboxes.json")
    monkeypatch.setattr(relay_hosts, "DB_PATH", tmp_path / "relay_hosts.db")
    relay_hosts.speichern(IP, kommentar="Kopierer")
    werte["antwort"] = ANTWORT
    monkeypatch.setattr(exo_mailboxes.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 0, "WARNUNG vorab\n" + json.dumps(werte["antwort"]), ""))
    _leeren(monkeypatch)
    return werte


def _leeren(monkeypatch):
    monkeypatch.setattr(exo_mailboxes, "_cache", [])
    monkeypatch.setattr(exo_mailboxes, "_domaenen", [])


def test_geraete_der_rein_lokalen_domaene(anlage):
    exo_mailboxes.list_mailboxes(force=True)
    assert smtp_relay.pruefe(f"kopierer@{LOKAL}", [f"chef@{CLOUD}"], IP)[0]
    for ziel, erlaubt in ((f"max@{LOKAL}", True), (f"m.muster@{LOKAL}", True), (f"gibtesnicht@{LOKAL}", False)):
        assert smtp_relay.pruefe(f"kopierer@{CLOUD}", [ziel], IP)[0] is erlaubt, ziel
    assert smtp_relay.pruefe("kopierer@fremd.example", [f"chef@{CLOUD}"], IP)[2].startswith("550")


def test_post_an_die_lokale_domaene_geht_ueber_exchange_online(anlage):
    exo_mailboxes.list_mailboxes(force=True)
    assert not direktweg.ist_extern(f"wer@{LOKAL}") and direktweg.ist_extern("wer@fremd.example")


def test_stand_uebersteht_neustart_und_antwort_ohne_domaenen(anlage, monkeypatch):
    exo_mailboxes.list_mailboxes(force=True)
    _leeren(monkeypatch)
    assert LOKAL in exo_mailboxes.weitere_domaenen()                                  # von der Platte
    for ohne in ([], None):
        anlage["antwort"] = {**ANTWORT, "domaenen": ohne}
        exo_mailboxes.list_mailboxes(force=True)
        assert LOKAL in exo_mailboxes.weitere_domaenen(), "Abruf gescheitert: letzter Stand gilt weiter"


@pytest.mark.parametrize("alt", [ANTWORT["mailboxes"], ANTWORT["mailboxes"][0]])
def test_alte_antwortform_bleibt_lesbar(alt):
    text = json.dumps(alt)
    assert exo_mailboxes._parse_mailboxes(text)[0]["primary"] == f"chef@{CLOUD}" and exo_mailboxes._parse_domaenen(text) == []


def test_cache_einer_aelteren_fassung(anlage):
    exo_mailboxes.CACHE_PATH.write_text(json.dumps({"mailboxes": [{"primary": f"chef@{CLOUD}", "addresses": []}]}), "utf-8")
    assert exo_mailboxes.weitere_domaenen() == set() and f"chef@{CLOUD}" in exo_mailboxes.known_addresses()


def test_abfrage_nimmt_nur_echte_lokale_postfaecher():
    s = exo_mailboxes._ps_script("app", "firma.onmicrosoft.com")
    for teil in ("IsDirSynced", exo_mailboxes.NULL_GUID, "*.teams.ms", "'Authoritative','InternalRelay'"):
        assert teil in s, teil


CMDLETS = r"""
function Import-Module { }
function New-Object { 'x' }
function Connect-ExchangeOnline { }
function Disconnect-ExchangeOnline { }
$n = [guid]::Empty; $g = [guid]::NewGuid()
function Get-EXOMailbox { [pscustomobject]@{ PrimarySmtpAddress='chef@firma-a.example'; DisplayName='Chef'; RecipientTypeDetails='UserMailbox'; EmailAddresses=@('SMTP:chef@firma-a.example','X500:/o=x') } }
function Get-MailUser {
  [pscustomobject]@{ PrimarySmtpAddress='max@firma-b.example'; DisplayName='Max'; RecipientTypeDetails='MailUser'; IsDirSynced=$true; ExchangeGuid=$g; EmailAddresses=@('SMTP:max@firma-b.example','smtp:m.muster@firma-b.example') }
  [pscustomobject]@{ PrimarySmtpAddress='extern@firma-a.example'; RecipientTypeDetails='MailUser'; IsDirSynced=$true; ExchangeGuid=$n; EmailAddresses=@('SMTP:extern@firma-a.example','smtp:gast@fremd.example') }
  [pscustomobject]@{ PrimarySmtpAddress='gast@fremd.example'; RecipientTypeDetails='GuestMailUser'; IsDirSynced=$false; ExchangeGuid=$g; EmailAddresses=@() }
}
function Get-AcceptedDomain {
  [pscustomobject]@{ DomainName='firma-a.example'; DomainType='Authoritative' }
  [pscustomobject]@{ DomainName='Firma-B.example'; DomainType='InternalRelay' }
  [pscustomobject]@{ DomainName='partner.example'; DomainType='ExternalRelay' }
}
"""


@pytest.mark.parametrize("ohne_rechte", [False, True])
def test_abfrage_laeuft_wirklich(ohne_rechte):
    """Das Skript selbst, nur die Cmdlets sind nachgestellt. Fehlen Rechte für die Ergänzungen, bleiben die Postfächer."""
    import shutil
    if not shutil.which("pwsh"):
        pytest.skip("pwsh fehlt")
    kopf = CMDLETS
    if ohne_rechte:
        kopf += "function Get-MailUser { throw 'keine Rechte' }\nfunction Get-AcceptedDomain { throw 'keine Rechte' }\n"
    r = ps_run(["pwsh", "-NoProfile", "-NonInteractive", "-Command",
                kopf + exo_mailboxes._ps_script("app", "firma.onmicrosoft.com")], timeout=60)
    assert r.returncode == 0, r.stderr
    adressen = [(m["primary"], m["addresses"]) for m in exo_mailboxes._parse_mailboxes(r.stdout)]
    chef = ("chef@firma-a.example", ["chef@firma-a.example"])
    lokal = ("max@firma-b.example", ["max@firma-b.example", "m.muster@firma-b.example"])
    assert adressen == ([chef] if ohne_rechte else [chef, lokal])
    assert exo_mailboxes._parse_domaenen(r.stdout) == ([] if ohne_rechte else ["firma-a.example", "firma-b.example"])
