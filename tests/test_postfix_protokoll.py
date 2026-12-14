"""Postfix-Protokoll des Direktversands: lesen, Seite, Aufbewahrung, Backup-Ausschluss, Container-Skript."""
import os
import re
import subprocess
import sys
from pathlib import Path, PurePath

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import postfix_protokoll as pp  # noqa: E402
from test_oberflaeche import _anmelden, client  # noqa: E402,F401  (Fixture)

WURZEL = Path(__file__).resolve().parent.parent
Z1 = "Dec 01 12:00:02 relay postfix/smtp[1698]: AAA111: to=<ziel@example.net>, status=sent (250 OK)"
Z2 = "Dec 01 12:10:31 relay postfix/smtp[1701]: BBB222: to=<spaet@example.net>, status=deferred (timeout)"
Z3 = "Dec 02 09:00:00 relay postfix/smtp[1702]: CCC333: to=<weg@example.net>, status=bounced (550 5.1.1)"


@pytest.fixture
def protokoll(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "mta_verzeichnis", lambda: tmp_path / "mta")
    d = tmp_path / "mta" / "log"
    d.mkdir(parents=True)
    (d / "postfix.log.20261201-000001").write_text(Z1 + "\n" + Z2 + "\n")
    os.utime(d / "postfix.log.20261201-000001", (1, 1))
    (d / "postfix.log").write_text(Z3 + "\n")
    (d / "fremd.txt").write_text("gehört nicht zum Protokoll\n")
    return d


def test_lesen_aeltestes_zuerst_aktuelle_datei_zuletzt_fremdes_ignoriert(protokoll):
    r = pp.lesen()
    assert r["zeilen"] == [Z1, Z2, Z3] and r["dateien"] == 2 and not r["gekuerzt"], r


def test_suche_und_begrenzung(protokoll):
    assert pp.lesen("STATUS=BOUNCED")["zeilen"] == [Z3]
    assert pp.lesen("spaet@example")["zeilen"] == [Z2]
    assert pp.lesen("gibt-es-nicht")["zeilen"] == []
    r = pp.lesen(max_zeilen=2)
    assert r["zeilen"] == [Z2, Z3] and r["gekuerzt"], "die jüngsten bleiben, ältere fallen weg"


def test_ohne_verzeichnis_leer(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "mta_verzeichnis", lambda: tmp_path / "nichts")
    assert pp.lesen() == {"zeilen": [], "dateien": 0, "gekuerzt": False, "unvollstaendig": False}


def test_aufbewahrung_geht_an_den_container_bei_start_und_beim_speichern(client, tmp_path, monkeypatch):
    import direktversand
    import settings_store
    monkeypatch.setattr(direktversand, "mta_verzeichnis", lambda: tmp_path / "mta")
    monkeypatch.setattr(pp, "mta_verzeichnis", lambda: tmp_path / "mta")
    settings_store.update({"LOG_RETENTION_DAYS": 12})
    direktversand.schreiben()
    assert (tmp_path / "mta" / "log_tage").read_text().strip() == "12", "beim Schreiben der Postfix-Konfiguration"
    _anmelden(client)
    r = client.post("/api/einstellungen", json={"LOG_RETENTION_DAYS": 45})
    assert r.status_code == 200, r.text
    assert (tmp_path / "mta" / "log_tage").read_text().strip() == "45", "beim Speichern der Einstellung"
    r = client.post("/api/einstellungen", json={"GATEWAY_NAME": "Relay Beispiel"})
    assert r.status_code == 200
    assert (tmp_path / "mta" / "log_tage").read_text().strip() == "45"


def test_zeitzone_geht_an_den_container_bei_start_und_beim_speichern(client, tmp_path, monkeypatch):
    """Der Postfix-Container schreibt in derselben Ortszeit wie das Protokoll der Anwendung (`LOG_TIMEZONE`)."""
    import direktversand
    import settings_store
    monkeypatch.setattr(direktversand, "mta_verzeichnis", lambda: tmp_path / "mta")
    monkeypatch.setattr(pp, "mta_verzeichnis", lambda: tmp_path / "mta")
    settings_store.update({"LOG_TIMEZONE": "Europe/Vienna"})
    direktversand.schreiben()
    assert (tmp_path / "mta" / "zeitzone").read_text().strip() == "Europe/Vienna", "beim Schreiben der Konfiguration"
    _anmelden(client)
    r = client.post("/api/einstellungen", json={"LOG_TIMEZONE": "America/New_York"})
    assert r.status_code == 200, r.text
    assert (tmp_path / "mta" / "zeitzone").read_text().strip() == "America/New_York", "beim Speichern der Einstellung"


def test_zeitzone_ungueltig_oder_mit_sonderzeichen_wird_utc(monkeypatch):
    import settings_store
    for wert in ("", "Nirgendwo/Gibtsnicht", "Europe/Berlin; rm -rf /", "../../tmp/x"):
        monkeypatch.setattr(settings_store, "get", lambda k, d=None, w=wert: w if k == "LOG_TIMEZONE" else d)
        assert pp.zone() == "UTC", wert


def test_seite_und_api_nur_mit_anmeldung_und_zeigen_zeilen(client, protokoll):
    for pfad in ("/log/postfix", "/api/log/postfix"):
        assert client.get(pfad, follow_redirects=False).status_code in (302, 401), pfad
    _anmelden(client)
    seite = client.get("/log/postfix")
    assert seite.status_code == 200 and "Postfix-Protokoll" in seite.text and "/log" in seite.text
    d = client.get("/api/log/postfix?q=bounced").json()
    assert d["zeilen"] == [Z3], d
    assert "Postfix-Protokoll" in client.get("/log").text, "Reiter auch auf der Live-Seite"


def test_backup_laesst_das_postfix_protokoll_weg_aber_nicht_die_konfiguration():
    import backup_manager as bm
    assert bm._ausgeschlossen(PurePath("mta/log/postfix.log"))
    assert bm._ausgeschlossen(PurePath("mta/log/postfix.log.20261201-000001"))
    assert not bm._ausgeschlossen(PurePath("mta/postconf.cf")), "gegenprobe: nur das Protokoll fällt weg"
    assert not bm._ausgeschlossen(PurePath("settings.json"))


# ── mta/entrypoint.sh (läuft nur im Container; hier die Shell-Logik) ─────────

def _skript() -> str:
    return (WURZEL / "mta" / "entrypoint.sh").read_text(encoding="utf-8")


def _tage(tmp_path, datei=None, umgebung=None):
    s = _skript()
    funktion = re.search(r"^tage_lesen\(\) \{.*?^\}", s, re.S | re.M).group(0)
    if datei is not None:
        (tmp_path / "log_tage").write_text(datei)
    env = {"PATH": os.environ["PATH"]}
    if umgebung is not None:
        env["POSTFIX_LOG_TAGE"] = umgebung
    r = subprocess.run(["sh", "-c", f'GW="{tmp_path}"\n{funktion}\ntage_lesen'], env=env,
                       capture_output=True, text=True, timeout=10)
    return r.stdout.strip()


def test_skript_tage_vorrang_datei_dann_umgebung_dann_30(tmp_path):
    assert _tage(tmp_path) == "30"
    assert _tage(tmp_path, umgebung="7") == "7"
    assert _tage(tmp_path, datei="12\n", umgebung="7") == "12", "die Datei des Relays gilt vor der Umgebung"
    assert _tage(tmp_path, datei="0\n") == "0", "0 bleibt 0 (nicht dauerhaft)"
    assert _tage(tmp_path, datei="müll\n", umgebung="x;rm") == "30", "Unbrauchbares fällt auf 30 zurück"


def test_skript_ohne_datei_schreibt_keine_fehlermeldung(tmp_path):
    """Fehlt log_tage, greift die Eingabeumleitung der Shell VOR `2>/dev/null` des Befehls: ohne Prüfung
    stünde „can't open … log_tage“ im Startprotokoll, obwohl auf 30 zurückgefallen wird."""
    funktion = re.search(r"^tage_lesen\(\) \{.*?^\}", _skript(), re.S | re.M).group(0)
    r = subprocess.run(["sh", "-c", f'GW="{tmp_path}"\n{funktion}\ntage_lesen'], env={"PATH": os.environ["PATH"]},
                       capture_output=True, text=True, timeout=10)
    assert r.stdout.strip() == "30" and r.stderr == ""
    alt = funktion.replace('[ -r "$GW/log_tage" ] && ', "")
    r = subprocess.run(["sh", "-c", f'GW="{tmp_path}"\n{alt}\ntage_lesen'], env={"PATH": os.environ["PATH"]},
                       capture_output=True, text=True, timeout=10)
    assert r.stderr != "", "Gegenprobe: ohne die Prüfung erscheint die Meldung"


def test_skript_schreibt_dauerhaft_und_loescht_nach_tagen():
    s = _skript()
    assert 'LOGDIR="$GW/log"' in s and 'LOG="$LOGDIR/postfix.log"' in s
    assert "maillog_file = $LOG" in s and "maillog_file_permissions = 0644" in s
    assert '-mtime +"$LOG_TAGE"' in s
    assert "/var/log/postfix.log.*" not in s, "kein fester Pfad außerhalb des Bind-Mounts mehr"
    assert subprocess.run(["sh", "-n", str(WURZEL / "mta" / "entrypoint.sh")]).returncode == 0


def test_speichern_ausserhalb_von_docker_legt_kein_mta_verzeichnis_an(client, tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "mta_verzeichnis", lambda: tmp_path / "gibt-es-nicht")
    _anmelden(client)
    assert client.post("/api/einstellungen", json={"LOG_RETENTION_DAYS": 20}).status_code == 200
    assert not (tmp_path / "gibt-es-nicht").exists()


def _vor_der_reiterleiste(html):
    kopf = html.split('<ul class="nav-sub-tabs"', 1)[0]
    kopf = kopf.split("<main", 1)[1].split(">", 1)[1]
    kopf = re.sub(r"<style.*?</style>|<!--.*?-->", "", kopf, flags=re.S)
    return re.sub(r"\s+", " ", kopf).strip()


def test_reiterleiste_steht_auf_beiden_reitern_an_derselben_stelle(client, protokoll):
    """Beide Reiter haben über der Leiste dasselbe (die Überschrift), sonst springt sie beim Wechsel."""
    _anmelden(client)
    live, postfix = (_vor_der_reiterleiste(client.get(p).text) for p in ("/log", "/log/postfix"))
    assert live == postfix == "<h1>Protokolle</h1>"


def test_gegenprobe_ohne_ueberschrift_waere_ungleich():
    ohne = "<html><main class='weit'>\n<ul class=\"nav-sub-tabs\"></ul>"
    mit = "<html><main class='weit'>\n<h1>Protokolle</h1>\n<ul class=\"nav-sub-tabs\"></ul>"
    assert _vor_der_reiterleiste(ohne) != _vor_der_reiterleiste(mit)


def _packen(tmp_path, funktion, alt_tage=3):
    """Lässt die Funktion log_packen aus dem Skript in einem Ordner laufen; → (Dateien, mtime der Quelle)."""
    import gzip as _gz
    log = tmp_path / "log"
    log.mkdir()
    quelle = log / "postfix.log.20261209"
    quelle.write_bytes(b"Dec 09 12:00:00 relay postfix/smtp[1]: AAA: status=sent\n" * 50)
    heute = log / "postfix.log"
    heute.write_text("neu\n")
    alt = 1_700_000_000
    os.utime(quelle, (alt, alt))
    os.utime(heute, None)
    r = subprocess.run(["sh", "-c", f'LOGDIR="{log}"\n{funktion}\nlog_packen'], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return log, alt, _gz


def test_log_packen_uebernimmt_die_aenderungszeit_und_hinterlaesst_nichts(tmp_path):
    funktion = re.search(r"^log_packen\(\) \{.*?^\}", _skript(), re.S | re.M).group(0)
    log, alt, gz = _packen(tmp_path, funktion)
    namen = sorted(p.name for p in log.iterdir())
    assert namen == ["postfix.log", "postfix.log.20261209.gz"], namen          # Quelle weg, keine .tmp, heutige unberührt
    packed = log / "postfix.log.20261209.gz"
    assert int(packed.stat().st_mtime) == alt, "die Aufbewahrung zählt ab dem Tag der Datei, nicht ab dem Packen"
    assert gz.open(packed, "rb").read().count(b"status=sent") == 50


def test_gegenprobe_ohne_touch_waere_die_mtime_falsch(tmp_path):
    funktion = re.search(r"^log_packen\(\) \{.*?^\}", _skript(), re.S | re.M).group(0)
    ohne = funktion.replace('touch -r "$f" "$f.gz.tmp" && ', "")
    assert ohne != funktion
    log, alt, _ = _packen(tmp_path, ohne)
    assert int((log / "postfix.log.20261209.gz").stat().st_mtime) != alt


def test_log_packen_wird_beim_tageswechsel_nach_der_rotation_gerufen():
    s = _skript()
    assert s.index("postfix logrotate") < s.index("\n        log_packen\n") < s.index('-mtime +"$LOG_TAGE"')


# ── Pfad des Zustellprotokolls im Container ──────────────────────────────────

def _anwenden(tmp_path, postconf_cf=None, skript=None):
    """Führt `anwenden()` des Entrypoints mit einem nachgebauten `postconf` aus (kein Postfix nötig) und liefert
    (Einstellungen am Ende, Reihenfolge der Aufrufe)."""
    if sys.platform == "win32":
        pytest.skip("Der Entrypoint läuft nur im Linux-Container; Laufwerkspfade und PATH mit „:“ passen nicht zur Shell")
    skript = skript if skript is not None else _skript()
    funktion = re.search(r"^anwenden\(\) \{.*?^\}", skript, re.S | re.M).group(0)
    funktion = funktion.replace("/etc/postfix/", f"{tmp_path}/etc/")
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "main.cf.orig").write_text("", encoding="utf-8")
    gw = tmp_path / "gw"
    gw.mkdir()
    if postconf_cf is not None:
        (gw / "postconf.cf").write_text(postconf_cf, encoding="utf-8")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "postconf").write_text(
        '#!/bin/sh\n[ "$1" = "-e" ] && shift\nfor z in "$@"; do\n  echo "$z" >> "$FAKE_LOG"\n'
        '  k=${z%% =*}; { grep -v "^$k = " "$FAKE_CF" 2>/dev/null; echo "$z"; } > "$FAKE_CF.n"; mv "$FAKE_CF.n" "$FAKE_CF"\n'
        'done\n', encoding="utf-8")
    (bin_ / "postfix").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for f in bin_.iterdir():
        f.chmod(0o755)
    env = {"PATH": f"{bin_}:{os.environ['PATH']}", "FAKE_CF": str(tmp_path / "cf"), "FAKE_LOG": str(tmp_path / "log")}
    (tmp_path / "cf").write_text("", encoding="utf-8")
    r = subprocess.run(["sh", "-c", f'GW="{gw}"\nLOG="{gw}/log/postfix.log"\n{funktion}\nanwenden'], env=env,
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    einst = dict(z.split(" = ", 1) for z in (tmp_path / "cf").read_text(encoding="utf-8").splitlines() if " = " in z)
    folge = (tmp_path / "log").read_text(encoding="utf-8").splitlines()
    return einst, folge, str(gw)


ALTE_POSTCONF = "myhostname = localhost.localdomain\nmaillog_file = /var/log/postfix.log\nsmtp_tls_loglevel = 1\n"


def test_zustellprotokoll_landet_im_dauerhaften_verzeichnis_auch_mit_alter_postconf_datei(tmp_path):
    """Eine ältere Datei des Gateways kann `maillog_file = /var/log/postfix.log` enthalten; sie darf den Pfad des
    Entrypoints nicht überschreiben, sonst bleibt das dauerhafte Protokoll leer."""
    einst, folge, gw = _anwenden(tmp_path, ALTE_POSTCONF)
    assert einst["maillog_file"] == f"{gw}/log/postfix.log"
    assert einst["smtp_tls_loglevel"] == "1", "die übrigen Zeilen der Datei gelten weiter"
    assert gw + "/log" in einst["maillog_file_prefixes"]


def test_praefix_steht_vor_jedem_pfad_so_dass_der_erste_start_ohne_datei_nicht_abbricht(tmp_path):
    einst, folge, gw = _anwenden(tmp_path, None)
    erste_pfadzeile = next(i for i, z in enumerate(folge) if z.startswith("maillog_file = "))
    assert folge[0].startswith("maillog_file_prefixes = "), folge[:2]
    assert next(i for i, z in enumerate(folge) if z.startswith("maillog_file_prefixes")) < erste_pfadzeile
    assert einst["maillog_file"] == f"{gw}/log/postfix.log"


def test_gegenprobe_pfad_vor_der_datei_wuerde_von_der_alten_zeile_ueberschrieben(tmp_path):
    """Setzt man den Pfad wie früher VOR die Datei des Gateways, gewinnt deren alte Zeile."""
    alt = _skript().replace('    postconf -e "maillog_file = $LOG"\n', "")
    alt = alt.replace('"maillog_file_permissions = 0644"', '"maillog_file = $LOG" "maillog_file_permissions = 0644"')
    einst, _, gw = _anwenden(tmp_path, ALTE_POSTCONF, skript=alt)
    assert einst["maillog_file"] == "/var/log/postfix.log"


def test_das_relay_schreibt_keinen_pfad_des_zustellprotokolls_mehr():
    import direktversand
    for e in ({"aktiv": False}, {"aktiv": True, "modus": "mx"}):
        zeilen = direktversand.postconf_zeilen(e, "relay.example.com")
        assert not [z for z in zeilen if z.startswith("maillog_file")], zeilen


# ── Zeitzone des Postfix-Containers ──────────────────────────────────────────

def _zone_lesen(tmp_path, inhalt, vorhandene=("Europe/Vienna", "UTC"), skript=None):
    """Führt `zone_lesen()` des Entrypoints gegen ein nachgebautes Zonenverzeichnis aus und liefert den Namen."""
    if sys.platform == "win32":
        pytest.skip("Der Entrypoint läuft nur im Linux-Container; Laufwerkspfade passen nicht zur Shell")
    skript = skript if skript is not None else _skript()
    funktion = re.search(r"^zone_lesen\(\) \{.*?^\}", skript, re.S | re.M).group(0)
    zonen, gw = tmp_path / "zonen", tmp_path / "gw"
    for name in vorhandene:
        (zonen / name).parent.mkdir(parents=True, exist_ok=True)
        (zonen / name).write_text("x", encoding="utf-8")
    gw.mkdir()
    if inhalt is not None:
        (gw / "zeitzone").write_text(inhalt, encoding="utf-8")
    r = subprocess.run(["sh", "-c", f'GW="{gw}"\nZONENVERZEICHNIS="{zonen}"\n{funktion}\nzone_lesen'],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize("inhalt, erwartet", [
    ("Europe/Vienna\n", "Europe/Vienna"),
    ("UTC\n", "UTC"),
    (None, "UTC"),                              # Datei fehlt: wie bisher UTC
    ("", "UTC"),
    ("Nirgendwo/Gibtsnicht\n", "UTC"),          # Zone, die es im Container nicht gibt
    ("Europe/../../etc/hostname\n", "UTC"),     # Pfadtricks
    ("/etc/hostname\n", "UTC"),
    ("Europe/Vienna; touch x\n", "UTC"),        # Sonderzeichen werden verworfen, der Rest ist keine Zone
])
def test_skript_zone_aus_der_datei_streng_und_sonst_utc(tmp_path, inhalt, erwartet):
    assert _zone_lesen(tmp_path, inhalt) == erwartet


def test_skript_zone_gegenprobe_ohne_pruefung_der_zonendatei_gewaenne_der_unbekannte_name(tmp_path):
    alt = _skript().replace('[ -f "$ZONENVERZEICHNIS/$z" ]', "true")
    assert _zone_lesen(tmp_path, "Nirgendwo/Gibtsnicht\n", skript=alt) == "Nirgendwo/Gibtsnicht"


def test_skript_setzt_tz_vor_dem_start_von_postfix_und_startet_bei_aenderung_neu():
    s = _skript()
    assert s.index('export TZ="$ZONE"') < s.index("postfix start-fg &"), "Postfix erbt TZ nur, wenn sie vor dem Start steht"
    schleife = s[s.index("while kill -0"):]
    assert re.search(r'if \[ "\$\(zone_lesen\)" != "\$ZONE" \]; then.*?postfix stop.*?break', schleife, re.S), \
        "Änderung der Zeitzone beendet den Container, Docker startet ihn neu"


def test_mta_abbild_hat_die_zonendaten_und_compose_startet_es_neu():
    assert re.search(r"apk add[^\n]*\btzdata\b", (WURZEL / "mta" / "Dockerfile").read_text(encoding="utf-8"))
    c = (WURZEL / "docker-compose.yml").read_text(encoding="utf-8")
    mta = c[c.index("  mta:"):c.index("\nvolumes:", c.index("  mta:"))]
    assert "restart: unless-stopped" in mta and "mta-spool:/var/spool/postfix" in mta
