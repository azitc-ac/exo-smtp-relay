"""Datenwege: ein Schreibweg, idempotente Migrationen.

Jede Stelle in app/, die eine Datei selbst beschreibt (write_text/write_bytes/open(…, "w")), steht mit Grund in
ERLAUBT. Eine neue ohne Eintrag macht den Test rot: Zustand gehört über secure_io (atomar, 600, serialisiert)
oder settings_store geschrieben; wer anders schreiben will, begründet es hier."""
import re
import sqlite3
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent

ERLAUBT = {
    "relay_sicherung.py": "hochgeladene Sicherung in einem Ordner mit 700 unter temp, der gleich wieder verschwindet",
    "sicherung.py": "Zwischendateien im eigenen Arbeitsordner (700), nichts in data/",
    "sicherung_ziele.py": "schreibt verschlüsselte Sicherungen ans Ziel, nichts in data/",
    "config.py": "powershell.config.json: feste Vorlage, keine Geheimnisse, bei Abweichung neu geschrieben",
    "startmenue.py": "Windows-Startmenü-Link außerhalb von data/",
    "aktualisierung.py": "entpackt die neue Fassung in ein Arbeitsverzeichnis",
    "update_paket.py": "entpackt das Update-Archiv in ein Arbeitsverzeichnis",
    "update_tausch.py": "Austausch der Programmdateien mit eigener Zwischendatei und os.replace",
    "update_auftrag.py": "Auftragsdatei: Zwischendatei + os.replace",
    "backup_manager.py": "SQLite-Wiederherstellung über die Backup-Schnittstelle",
    "dns_provider/__init__.py": "Entwicklerwerkzeug: Manifest des Katalogs neu schreiben",
    "docker_bild.py": "legt die geprüfte Compose-Datei des Releases als data/.update-compose ab (Zwischendatei + replace), vom Host-Dienst abgeholt; keine Geheimnisse",
    "os_inventar_host.py": "läuft als root im Update-Dienst auf dem Host, nur Standardbibliothek: schreibt data/.os-inventar.json (Zwischendatei + os.replace, 644, keine Geheimnisse)",
    "secure_io.py": "der eine Schreibweg selbst",
}
MUSTER = re.compile(r"os\.fdopen\(|\.write_text\(|\.write_bytes\(|open\([^)]*[\"'][wa]b?[\"']")


def _schreiber(wurzel: Path) -> set[str]:
    treffer = set()
    for datei in (wurzel / "app").rglob("*.py"):
        rel = datei.relative_to(wurzel / "app").as_posix()
        if rel.startswith("webui/static"):
            continue
        for zeile in datei.read_text(encoding="utf-8").splitlines():
            if MUSTER.search(zeile) and not zeile.lstrip().startswith(("#", '"', "`")):
                treffer.add(rel)
    return treffer


def test_jeder_direkte_schreibzugriff_ist_begruendet():
    ungeklaert = _schreiber(WURZEL) - set(ERLAUBT)
    assert not ungeklaert, ("Schreibzugriff außerhalb von secure_io/settings_store ohne Eintrag in ERLAUBT: "
                            f"{sorted(ungeklaert)} — über secure_io.write_secret_* schreiben oder hier begründen")
    veraltet = set(ERLAUBT) - _schreiber(WURZEL)
    assert not veraltet, f"Eintrag ohne Schreibzugriff, bitte streichen: {sorted(veraltet)}"


def test_gegenprobe_neue_schreibstelle_wird_gefunden(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "neu.py").write_text("def f(p):\n    p.write_text('x')\n")
    assert _schreiber(tmp_path) == {"neu.py"}


# ── Migrationen: zweimal ausgeführt = einmal, Bestand bleibt ─────────────────

def test_relay_hosts_alte_datenbank_wird_nachgeruestet_und_ist_idempotent(tmp_path, monkeypatch):
    import relay_hosts
    db = tmp_path / "relay_hosts.db"
    monkeypatch.setattr(relay_hosts, "DB_PATH", db)
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE hosts (ip TEXT PRIMARY KEY, dns TEXT NOT NULL DEFAULT '', "
              "kommentar TEXT NOT NULL DEFAULT '', ansprechpartner TEXT NOT NULL DEFAULT '', "
              "extern INTEGER NOT NULL DEFAULT 0, gelernt INTEGER NOT NULL DEFAULT 0, "
              "erstellt TEXT NOT NULL DEFAULT '', letzte_mail TEXT NOT NULL DEFAULT '')")   # Stand vor den drei Spalten
    c.execute("INSERT INTO hosts (ip, kommentar) VALUES ('10.0.0.5', 'Drucker')")
    assert "gesperrt" not in {z[1] for z in c.execute("PRAGMA table_info(hosts)")}
    c.commit()
    c.close()
    spalten = []
    for _ in range(2):
        k = relay_hosts._oeffnen()
        spalten.append(sorted(z["name"] for z in k.execute("PRAGMA table_info(hosts)")))
        k.close()
    assert spalten[0] == spalten[1] and {"gesperrt", "letzte_tls", "gateway"} <= set(spalten[0])
    assert [(g["ip"], g["kommentar"]) for g in relay_hosts.liste()] == [("10.0.0.5", "Drucker")]


def test_mail_audit_alte_datenbank_wird_nachgeruestet_und_ist_idempotent(tmp_path, monkeypatch):
    import mail_audit
    db = tmp_path / "mail_audit.db"
    monkeypatch.setattr(mail_audit, "DB_PATH", db)
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE mail_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, sender TEXT, "
              "recipients TEXT, subject TEXT, message_id TEXT, action TEXT, size_bytes INTEGER, "
              "processing_ms INTEGER, error TEXT, quelle TEXT)")
    c.execute("INSERT INTO mail_log (ts, sender, action) VALUES ('2026-01-01T00:00:00Z', 's@firma.at', 'relay')")
    c.commit()
    c.close()
    for _ in range(2):
        mail_audit.init_db()
    k = sqlite3.connect(str(db))
    spalten = {z[1] for z in k.execute("PRAGMA table_info(mail_log)")}
    zeilen = k.execute("SELECT sender, tls, extern FROM mail_log").fetchall()
    k.close()
    assert {"tls", "extern"} <= spalten and zeilen == [("s@firma.at", 0, 0)]


def test_gegenprobe_ohne_nachruesten_fehlt_die_spalte(tmp_path):
    """Die alte Datenbank hat die Spalten wirklich nicht — sonst bewiese der Test oben nichts."""
    db = tmp_path / "alt.db"
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE hosts (ip TEXT PRIMARY KEY)")
    assert "gesperrt" not in {z[1] for z in c.execute("PRAGMA table_info(hosts)")}
    c.close()
