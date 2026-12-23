"""Welche Postfächer gibt es im Tenant? — Exchange Online per PowerShell.

Die Frage entscheidet über beide Relay-Grenzen: Absenderdomäne (aus den
bekannten Adressen abgeleitet) und „nur interne Ziele" (gegen die Adressen
geprüft). Quelle ist `Get-EXOMailbox` über das ExchangeOnlineManagement-Modul
mit Zertifikatsanmeldung — sie ist die einzige, die echte Postfächer samt
Aliasen verlässlich liefert. Dazu im selben Lauf die Postfächer im lokalen
Exchange (`Get-MailUser`) und die akzeptierten Domänen: Liegen alle Postfächer
einer Domäne lokal, käme sie sonst nicht vor, und ihre Geräte bekämen 550.

DREI BESONDERHEITEN
-------------------
1. **Plattencache.** Hielte das Relay die Liste nur im Speicher, wiese es nach
   einem Neustart Post mit 451 ab, bis die erste Abfrage durch ist (mehrere
   Sekunden bis Minuten). Nicht jedes Gerät versucht eine abgewiesene Mail erneut.
   Deshalb wird der letzte Stand in
   `mailboxes.json` abgelegt und beim Start sofort geladen.
2. **Handeinträge.** `ADRESSEN_ZUSAETZLICH` aus den Einstellungen zählt mit —
   für Betreiber ohne App-Registrierung, oder für Adressen, die kein Postfach
   sind (Verteiler, Kontakte). `known_addresses()` liefert die Vereinigung.
3. **Shell.** `config.PWSH` statt fest `pwsh`: unter Windows läuft das Modul
   auch in der eingebauten PowerShell 5.1.

⚠️ NIE IM MAILPFAD ABFRAGEN. `known_addresses()` liest nur den Cache. Die
Abfrage selbst läuft im Zeitplaner (stündlich) und auf Knopfdruck.
"""
from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import config
import ps_text
import secure_io
import settings_store

log = logging.getLogger("exo_mailboxes")

AUTH_CERT_PATH = Path(config.DATA_DIR) / "auth.pfx"
NULL_GUID = "00000000-0000-0000-0000-000000000000"
CACHE_PATH = Path(config.DATA_DIR) / "mailboxes.json"
_TTL = 3600
_lock = threading.RLock()
_cache: list[dict] = []
# Zeitstempel „abgelaufen“: NICHT 0.0 — time.monotonic() zählt ab Systemstart; in der
# ersten Stunde nach einem Neustart des Servers wäre 0 noch „frisch“ und
# invalidate() wirkungslos.
_ABGELAUFEN = float("-inf")
_cache_ts: float = _ABGELAUFEN
_letzter_fehler: str = ""
_domaenen: list[str] = []          # akzeptierte Domänen des Tenants, klein


def fehlerkopf(text: str, grenze: int = 400) -> str:
    """Die ERSTE aussagekräftige Zeile einer Fehlerausgabe — dort steht bei .NET/pwsh die Ursache
    („… IOException: Read-only file system : '/opt/…/.cache'“). Die letzten 400 Zeichen träfen dagegen
    mitten in den Stacktrace („rder) at System.Management…“)."""
    zeilen = [z.strip() for z in (text or "").splitlines() if z.strip()]
    if not zeilen:
        return ""
    kopf = zeilen[0][:grenze]
    return kopf + (" …" if len(zeilen) > 1 or len(zeilen[0]) > grenze else "")
_letzter_erfolg: str = ""


def _norm_addresses(raw) -> list[str]:
    """`EmailAddresses` ist eine Liste — ConvertTo-Json macht aus EINEM Eintrag
    aber eine nackte Zeichenkette. Präfix `smtp:` weg, klein, ohne Doppelte."""
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    seen: set[str] = set()
    out: list[str] = []
    for a in raw:
        s = str(a)
        if s[:5].lower() == "smtp:":
            addr = s[5:].strip().lower()
            if addr and addr not in seen:
                seen.add(addr)
                out.append(addr)
    return out


def _parse_mailboxes(raw_json: str) -> list[dict]:
    try:
        data = json.loads(raw_json)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("EXO-Postfachliste: JSON unlesbar: %s", exc)
        return []
    if isinstance(data, dict):
        data = data["mailboxes"] or [] if "mailboxes" in data else [data]
        data = data if isinstance(data, list) else [data]
    out: list[dict] = []
    for m in data:
        primary = (m.get("primary") or "").strip().lower()
        if not primary:
            continue
        out.append({
            "primary": primary,
            "addresses": _norm_addresses(m.get("addresses")),
            "display_name": m.get("DisplayName") or "",
            "type": m.get("RecipientTypeDetails") or "",
        })
    return out


def _parse_domaenen(raw_json: str) -> list[str]:
    """Akzeptierte Domänen aus derselben Antwort; leer, wenn sie fehlen."""
    try:
        roh = json.loads(raw_json).get("domaenen")
    except Exception:                                         # noqa: BLE001 — auch die alte Form (Liste)
        return []
    return sorted({str(d).strip().lower() for d in (roh if isinstance(roh, list) else [roh]) if d})


def _ps_script(app_id: str, org: str) -> str:
    # PS-5.1-tauglich: kein `::new()` mit Flags-Kombination über `-bor` in
    # einem Argument ist nötig; `EphemeralKeySet` gibt es ab .NET 4.7.2 und in
    # PS 7 gleichermassen.
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "Import-Module ExchangeOnlineManagement",
        "$cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(",
        f"    '{ps_text.lit(AUTH_CERT_PATH)}', [string]$null,",
        "    [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::EphemeralKeySet)",
        f"Connect-ExchangeOnline -AppId '{ps_text.lit(app_id)}' -Certificate $cert -Organization '{ps_text.lit(org)}'"
        " -ShowBanner:$false -ShowProgress:$false | Out-Null",
        "$felder = @{n='primary';e={$_.PrimarySmtpAddress}}, 'DisplayName', 'RecipientTypeDetails',"
        " @{n='addresses';e={@($_.EmailAddresses | Where-Object {$_ -clike 'smtp:*' -or $_ -clike 'SMTP:*'})}}",
        "$mbx = @(Get-EXOMailbox -RecipientTypeDetails UserMailbox,SharedMailbox -ResultSize Unlimited"
        " -Properties EmailAddresses | Select-Object $felder)",
        # Beides ergänzt nur: Scheitert ein Abruf (Rechte), gilt, was die Postfächer hergeben. Postfächer im
        # lokalen Exchange sind synchronisierte MailUser mit ExchangeGuid; Gäste und externe Benutzer sind es nicht.
        "try { $mbx += @(Get-MailUser -ResultSize Unlimited | Where-Object {"
        " \"$($_.RecipientTypeDetails)\" -eq 'MailUser' -and $_.IsDirSynced"
        f" -and \"$($_.ExchangeGuid)\" -ne '{ps_text.lit(NULL_GUID)}' -and \"$($_.ExchangeGuid)\""
        " -and \"$($_.PrimarySmtpAddress)\" -notlike '*.teams.ms' } | Select-Object $felder) }"
        " catch { [Console]::Error.WriteLine(\"Get-MailUser: $_\") }",
        "$domaenen = @()",
        "try { $domaenen = @(Get-AcceptedDomain | Where-Object { \"$($_.DomainType)\" -in 'Authoritative','InternalRelay' }"
        " | ForEach-Object { \"$($_.DomainName)\" }) } catch { [Console]::Error.WriteLine(\"Get-AcceptedDomain: $_\") }",
        "@{ mailboxes = $mbx; domaenen = $domaenen } | ConvertTo-Json -Depth 5",
        "Disconnect-ExchangeOnline -Confirm:$false -ErrorAction SilentlyContinue | Out-Null",
    ])


def abfrage_moeglich() -> tuple[bool, str]:
    """Sind App-ID, Tenant und Zertifikat da? (ja/nein, Grund)."""
    app_id = (settings_store.get("CLIENT_ID") or "").strip()
    org = (settings_store.get("TENANT_DOMAIN") or "").strip()
    if not app_id:
        return False, "App-ID (Client-ID) fehlt"
    if not org:
        return False, "Tenant-Domäne fehlt"
    if not AUTH_CERT_PATH.exists():
        return False, f"Auth-Zertifikat fehlt ({AUTH_CERT_PATH})"
    return True, ""


def fetch_mailboxes() -> list[dict]:
    """EXO JETZT abfragen (blockierend, Sekunden). Leer bei jedem Fehler. Die akzeptierten
    Domänen derselben Antwort landen in `_domaenen`; fehlen sie, bleibt der letzte Stand."""
    global _letzter_fehler, _domaenen
    ok, grund = abfrage_moeglich()
    if not ok:
        _letzter_fehler = grund
        log.warning("EXO-Postfachliste übersprungen — %s", grund)
        return []
    app_id = settings_store.get("CLIENT_ID").strip()
    org = settings_store.get("TENANT_DOMAIN").strip()
    with tempfile.NamedTemporaryFile(suffix=".ps1", mode="w", delete=False,
                                     encoding="utf-8-sig") as f:
        f.write(_ps_script(app_id, org))
        ps_path = f.name
    try:
        proc = subprocess.run(
            [*config.pwsh_aufruf(), "-File", ps_path],
            capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        _letzter_fehler = f"PowerShell nicht gefunden ({config.PWSH})"
        log.error("EXO-Postfachliste: %s", _letzter_fehler)
        return []
    except Exception as exc:                                  # noqa: BLE001
        _letzter_fehler = str(exc)
        log.error("EXO-Postfachliste fehlgeschlagen: %s", exc)
        return []
    finally:
        try:
            Path(ps_path).unlink()
        except OSError:
            pass
    if proc.returncode != 0:
        _letzter_fehler = fehlerkopf(proc.stderr or proc.stdout or "")
        log.error("EXO-Postfachliste rc=%s: %s", proc.returncode, _letzter_fehler)
        return []
    out = proc.stdout or ""
    starts = [x for x in (out.find("["), out.find("{")) if x >= 0]
    out = out[min(starts):] if starts else out
    liste = _parse_mailboxes(out)
    if liste:
        _domaenen = _parse_domaenen(out) or _domaenen
    if liste:
        _letzter_fehler = ""
    else:
        _letzter_fehler = "Antwort enthielt keine Postfächer"
    return liste


def _cache_laden() -> None:
    """Letzten Stand von der Platte — einmal, beim ersten Zugriff."""
    global _cache, _cache_ts, _domaenen
    if _cache or not CACHE_PATH.exists():
        return
    try:
        daten = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if isinstance(daten, dict) and isinstance(daten.get("mailboxes"), list):
            _cache = daten["mailboxes"]
            _domaenen = [str(d) for d in daten.get("domaenen") or []]
            # Alt genug, dass der Zeitplaner sofort nachlädt — aber vorhanden.
            _cache_ts = _ABGELAUFEN
            log.info("EXO-Postfachliste: %d Postfächer aus %s geladen", len(_cache), CACHE_PATH)
    except Exception as exc:                                  # noqa: BLE001
        log.warning("EXO-Postfachliste: Cache %s unlesbar: %s", CACHE_PATH, exc)


def _cache_schreiben() -> None:
    try:
        secure_io.write_secret_json(CACHE_PATH, {"mailboxes": _cache, "domaenen": _domaenen, "ts": _letzter_erfolg})
    except Exception as exc:                                  # noqa: BLE001
        log.warning("EXO-Postfachliste: Cache nicht geschrieben: %s", exc)


def list_mailboxes(force: bool = False) -> list[dict]:
    """Postfächer aus dem Cache (1 h); bei Bedarf frisch. Fällt bei einem
    Fehlschlag auf den alten Stand zurück — ein Aussetzer bei Microsoft darf
    die Welt nicht leeren."""
    global _cache, _cache_ts, _letzter_erfolg
    with _lock:
        _cache_laden()
        if not force and _cache and (time.monotonic() - _cache_ts) < _TTL:
            return _cache
        mbs = fetch_mailboxes()
        if mbs:
            _cache = mbs
            _cache_ts = time.monotonic()
            _letzter_erfolg = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            _cache_schreiben()
        return mbs or _cache


def known_addresses() -> set[str]:
    """Alle bekannten Adressen (Cache + Handeinträge), klein. Nie eine Abfrage.
    Leer heisst „unbekannt", nicht „es gibt keine" — die Aufrufer verweigern
    dann das Relay (siehe `smtp_relay.pruefe`)."""
    with _lock:
        _cache_laden()
        aus: set[str] = set()
        for m in _cache:
            if m.get("primary"):
                aus.add(m["primary"])
            aus.update(m.get("addresses") or [])
    for a in settings_store.get("ADRESSEN_ZUSAETZLICH") or []:
        a = str(a).strip().lower()
        if "@" in a:
            aus.add(a)
    return aus


def weitere_domaenen() -> set[str]:
    """Eigene Domänen, auch ohne ein einziges Postfach in Exchange Online: die akzeptierten
    Domänen aus dem Cache. Leer, solange sie nie gelesen wurden."""
    with _lock:
        _cache_laden()
        return set(_domaenen)


def lokale_adressen() -> set[str]:
    """Naht für smtp_relay: Die Postfächer im lokalen Exchange stehen hier schon in
    `known_addresses()`; zugestellt wird an sie wie an alle über Exchange Online."""
    return set()


def zustand() -> dict:
    """Für die Oberfläche: Woher kommen die Adressen, wie alt sind sie?"""
    with _lock:
        _cache_laden()
        anzahl = len(_cache)
    ok, grund = abfrage_moeglich()
    return {
        "postfaecher": anzahl,
        "handeintraege": len(settings_store.get("ADRESSEN_ZUSAETZLICH") or []),
        "letzter_erfolg": _letzter_erfolg,
        "letzter_fehler": _letzter_fehler,
        "abfrage_moeglich": ok,
        "abfrage_hinweis": grund,
        "cache_datei": CACHE_PATH.exists(),
    }


def invalidate() -> None:
    global _cache_ts
    with _lock:
        _cache_ts = _ABGELAUFEN
