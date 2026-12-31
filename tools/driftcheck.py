#!/usr/bin/env python3
"""driftcheck — gespiegelte Dateien müssen mit dem grossen Gateway inhaltsgleich sein.

Das Relay teilt sich mit dem EXO Signature Gateway die Regeln (`smtp_relay.py`),
die Geräteliste (`relay_hosts.py`) und einige Bausteine. Sie sind KOPIEN, kein
Paket — bewusst, damit jeder Dienst für sich installierbar bleibt. Der Preis
ist, dass zwei Kopien auseinanderlaufen können. Dieses Skript ist der Preis.

AUFRUF
    python3 tools/driftcheck.py                  # sucht das Gateway daneben
    python3 tools/driftcheck.py --gateway PFAD   # ausdrücklich

Rückgabe 1 bei einer Abweichung, 0 wenn alles gleich ist — oder 0 mit Hinweis,
wenn kein Gateway-Baum gefunden wurde (in der CI des eigenen Repos).
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

RELAY = Path(__file__).resolve().parent.parent

# Dateien, die in beiden Anwendungen inhaltsgleich sein MÜSSEN.
MIRRORED: list[tuple[str, str]] = [
    ("app/smtp_relay.py", "die drei Grenzen des Relays und der Lernmodus"),
    ("app/smtp_grenzen.py", "Obergrenzen am Listener, Steuerzeichen in Adressen"),
    ("app/relay_hosts.py", "Geräteliste, Zähler, Abweisungen"),
    ("app/aenderungsprotokoll.py", "Änderungsprotokoll: Kern"),
    ("app/aenderungen_web.py", "Änderungsprotokoll: Middleware, Abfrage, CSV"),
    ("app/webui/templates/_aenderungen.html", "Änderungsprotokoll: Filter, Tabelle und Skript der Seite"),
    ("app/preview_marke.py", "Abzeichen „Preview“ und sein Hinweis"),
    ("app/secure_io.py", "Schreiben von Geheimnissen (600/700, atomar)"),
    ("app/os_inventar.py", "Betriebssystem des Docker-Hosts: Inventar gegen erprobten Stand (Anzeige)"),
    ("app/os_referenz/debian12-arm64.json", "Betriebssystem: erprobter Stand Debian 12 arm64"),
    ("app/os_referenz/debian13-arm64.json", "Betriebssystem: erprobter Stand Debian 13 arm64"),
    ("app/os_referenz/debian13-amd64.json", "Betriebssystem: erprobter Stand Debian 13 amd64"),
    ("app/os_inventar_host.py", "Betriebssystem-Inventar schreiben (läuft im Update-Dienst auf dem Host)"),
    ("app/smtp_rauschen.py", "abgebrochene Fremdverbindungen leiser"),
    ("app/mail_trace.py", "Trace-ID je Nachricht"),
    ("app/log_stufe.py", "Log-Stufe DEBUG nur vorübergehend"),
    ("app/runtime_state.py", "prozessweiter Laufzeitzustand"),
    ("app/netzfehler.py", "Netzfehler in Worten"),
    ("app/login_drossel.py", "Backoff nach Fehlversuchen"),
    ("app/acme_client.py", "ACME-v2-Client (Let's Encrypt für das TLS-Zertifikat)"),
    ("app/tls_stand.py", "welches TLS-Zertifikat die Oberfläche bedient, Neustart nötig?"),
    # Direktversand, DKIM, PROXY-Protokoll, Schleifenerkennung
    ("app/smtp_proxy.py", "PROXY-Protokoll hinter der Weiche (Geräteliste sieht die echte IP)"),
    ("app/loop_detector.py", "Schleifen erkennen"),
    ("app/dkim_signatur.py", "DKIM-Signatur ausgehender Mails"),
    ("app/direktversand.py", "Direktversand über den eigenen Postfix (nur Docker-Variante)"),
    ("app/azure_dns_app.py", "Azure DNS selbst einrichten"),
    ("app/azure_sicherung.py", "Azure als Ziel der automatischen Sicherung einrichten"),
    ("app/routing_kern.py", "Ziel je Empfänger aus DOMAIN_ROUTES und EXTERN_ROUTE (Anschluss direktweg.aufteilen)"),
    ("mta/Dockerfile", "Postfix-Container des Direktversands (nur Docker-Variante)"),
    ("mta/entrypoint.sh", "Postfix-Container: Konfiguration aus data/mta übernehmen, Status schreiben"),
    ("tools/hooks/begriffe_zentral", "Prüfung geschützter Begriffe vor dem Commit"),
    ("tools/hooks/begriffe_pruefen", "Kern dieser Prüfung"),
    ("tests/netz_sperre.py", "Netz-Sperre der Tests"),
    ("tests/netz_sperre.cjs", "Netz-Sperre der Tests, Node"),
    ("app/webui/static/common.js", "gemeinsame Frontend-Helfer"),
    ("app/webui/static/relay_kacheln.js", "Kacheln der Gerätepost (Dashboard hier, Relay-Seite dort)"),
    ("app/webui/static/style.css", "Stylesheet"),
    ("app/webui/static/dark-mode.css", "Dunkelmodus"),
    # DNS-01-Katalog: Quelle ist das Relay, das Gateway übernimmt den Ordner (LIESMICH.md)
    ("app/dns_provider/__init__.py", "DNS-01-Katalog"),
    ("app/dns_provider/__main__.py", "DNS-01-Katalog: Manifest schreiben/prüfen"),
    ("app/dns_provider/basis.py", "DNS-01-Katalog: Basisklasse"),
    ("app/dns_provider/ionos.py", "DNS-01-Katalog: IONOS"),
    ("app/dns_provider/azure.py", "DNS-01-Katalog: Azure DNS"),
    ("app/dns_provider/azure_einrichtung.py", "DNS-01-Katalog: Azure DNS selbst einrichten"),
    ("app/dns_provider/dnsabfrage.py", "DNS-01-Katalog: eigener DNS-Resolver"),
    ("app/dns_provider/KATALOG_VERSION", "DNS-01-Katalog: Fassung und Manifest"),
    ("app/dns_provider/FASSUNGEN", "DNS-01-Katalog: Register der Fassungen"),
    ("app/dns_provider/LIESMICH.md", "DNS-01-Katalog: Ablauf für Änderungen"),
    ("docs/azure-dns.md", "DNS-01-Katalog: Anleitung Azure DNS vorbereiten"),
]

# Mögliche Orte des Vergleichsbaums.
KANDIDATEN = (RELAY.parent / "EXO-Signature-Gateway", RELAY.parent, RELAY.parent.parent / "EXO-Signature-Gateway")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def gateway_finden(pfad: str | None) -> Path | None:
    if pfad:
        return Path(pfad)
    for k in KANDIDATEN:
        if (k / "app" / "smtp_relay.py").is_file() and (k / "app" / "handler.py").is_file() \
                and (k / "Dockerfile").is_file():
            return k
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gateway", help="Pfad zum EXO-Signature-Gateway-Baum")
    args = ap.parse_args()
    gw = gateway_finden(args.gateway)
    if gw is None:
        print("driftcheck: kein Gateway-Baum gefunden — Spiegelprüfung übersprungen "
              "(läuft beim Gateway-Lauf, wo beide Bäume vorliegen).")
        return 0
    probleme = 0
    for rel, zweck in MIRRORED:
        a, b = RELAY / rel, gw / rel
        if not a.is_file() or not b.is_file():
            print(f"FEHLT  {rel} — {'Relay' if not a.is_file() else 'Gateway'} ({zweck})")
            probleme += 1
            continue
        if _sha(a) != _sha(b):
            print(f"DRIFT  {rel} — {zweck}")
            probleme += 1
    if probleme:
        print(f"\n{probleme} Abweichung(en) gegenüber {gw}")
        return 1
    print(f"driftcheck: {len(MIRRORED)} gespiegelte Dateien inhaltsgleich mit {gw}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
