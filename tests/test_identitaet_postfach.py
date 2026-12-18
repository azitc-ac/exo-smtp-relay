"""Postfach einer Sende-Identität in Exchange Online: das Skript und die Auswertung (ohne echtes Exchange).

Diese Tests MÜSSEN fehlschlagen, wenn:
  - ein eingesetzter Wert nicht durch `ps_text.lit` ginge (Einschleusung in den PowerShell-Text),
  - das Skript ein vorhandenes Postfach noch einmal anlegen wollte, den Dienstprinzipal doppelt anlegte oder das
    Vollzugriffsrecht doppelt vergäbe,
  - SMTP AUTH am Postfach nicht freigegeben würde,
  - das Modul je etwas löschte,
  - eine fehlgeschlagene Anlage als Erfolg gemeldet würde.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_oauth_rueckweg import speicher  # noqa: F401,E402

import identitaet_postfach as ip  # noqa: E402
import exo_setup  # noqa: E402


@pytest.fixture
def bereit(speicher, monkeypatch):
    speicher({"OAUTH_CLIENT_ID": "app-1", "OAUTH_SP_ID": "sp-1", "CLIENT_ID": "exo-app", "TENANT_DOMAIN": "t.example"})
    monkeypatch.setattr(exo_setup, "_voraussetzungen", lambda: (True, ""))
    monkeypatch.setattr(exo_setup, "_verbindung_kopf", lambda: "# verbunden")


def test_das_skript_legt_nur_an_was_fehlt_und_gibt_smtp_auth_frei(bereit):
    s = ip.skript("drucker.eg", "Drucker EG", "drucker.eg@example.com")
    assert "if (-not $mbx)" in s and "New-Mailbox -Shared" in s
    assert "Set-CASMailbox -Identity $adresse -SmtpClientAuthenticationDisabled $false" in s
    assert "if (-not $sp)" in s and "New-ServicePrincipal -AppId 'app-1' -ObjectId 'sp-1'" in s
    assert "if (-not $recht)" in s and "Add-MailboxPermission" in s and "FullAccess" in s
    assert "AutoMapping $false" in s


def test_das_modul_loescht_nie_etwas(bereit):
    s = ip.skript("drucker.eg", "Drucker EG", "drucker.eg@example.com")
    assert "Remove-" not in s


def test_werte_laufen_durch_ps_text_lit(bereit):
    s = ip.skript("a'b", "Name'; Remove-Mailbox -Identity 'x", "a@example.com")
    assert "'Name''; Remove-Mailbox -Identity ''x'" in s, "das Anführungszeichen ist verdoppelt, nicht beendet"
    assert "-Name 'a''b'" in s


def test_ohne_oauth_app_gibt_es_kein_vollzugriffsrecht(speicher, monkeypatch):
    speicher({"OAUTH_CLIENT_ID": "", "OAUTH_SP_ID": ""})
    monkeypatch.setattr(exo_setup, "_verbindung_kopf", lambda: "# verbunden")
    s = ip.skript("drucker.eg", "Drucker EG", "drucker.eg@example.com")
    assert "New-ServicePrincipal" not in s and "Add-MailboxPermission" not in s


def test_einrichten_wertet_die_ausgabe_aus(bereit, monkeypatch):
    monkeypatch.setattr(exo_setup, "_run_inline",
                        lambda body, timeout=300: {"ok": True, "output": 'ERGEBNIS {"ok":true,"angelegt":true,"email":"a@example.com"}'})
    r = ip.einrichten("drucker.eg", "Drucker EG", "drucker.eg@example.com")
    assert r["ok"] and r["angelegt"] and "angelegt" in r["text"]
    monkeypatch.setattr(exo_setup, "_run_inline",
                        lambda body, timeout=300: {"ok": True, "output": 'ERGEBNIS {"ok":true,"angelegt":false,"email":"a@example.com"}'})
    r = ip.einrichten("drucker.eg", "Drucker EG", "drucker.eg@example.com")
    assert r["ok"] and not r["angelegt"] and "schon vorhanden" in r["text"]


def test_ein_fehler_ist_kein_erfolg(bereit, monkeypatch):
    monkeypatch.setattr(exo_setup, "_run_inline",
                        lambda body, timeout=300: {"ok": False, "output": "boom", "meldung": "Exchange lehnt ab."})
    r = ip.einrichten("drucker.eg", "Drucker EG", "drucker.eg@example.com")
    assert r == {"ok": False, "angelegt": False, "text": "Exchange lehnt ab."}
    monkeypatch.setattr(exo_setup, "_run_inline", lambda body, timeout=300: {"ok": True, "output": "ohne Ergebniszeile"})
    assert ip.einrichten("drucker.eg", "Drucker EG", "drucker.eg@example.com")["ok"] is False


def test_ungueltige_eingaben_erreichen_exchange_nie(bereit, monkeypatch):
    aufgerufen = []
    monkeypatch.setattr(exo_setup, "_run_inline", lambda body, timeout=300: aufgerufen.append(body) or {"ok": True, "output": ""})
    assert ip.einrichten("drucker.eg", "x", "keine-adresse")["ok"] is False
    assert ip.einrichten("a b", "x", "a@example.com")["ok"] is False
    assert aufgerufen == []
