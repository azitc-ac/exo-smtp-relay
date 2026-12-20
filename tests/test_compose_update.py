"""Docker-Update: die Compose-Datei der Fassung kommt mit (ersetzt mit Sicherung bei Handänderung).

Der Host-Dienst läuft ECHT gegen das nachgebaute `docker` aus test_docker_update. Diese Tests MÜSSEN fehlschlagen, wenn:
  - der Dienst docker-compose.yml nicht ersetzt (Kopierschritt fehlt),
  - er eine Datei annimmt, deren Hash nicht zur signierten Zeile passt,
  - er eine handgeänderte Datei ohne Sicherung und ohne Meldung überschreibt,
  - er eine unveränderte (früher ausgelieferte) Datei als Handänderung meldet,
  - die Rücknahme bei fehlgeschlagenem Gesund-Test die alte Datei nicht zurücklegt,
  - eine Release-Compose-Datei nicht in tools/compose-hashen.txt steht,
  - COMPOSE-DIGEST ohne gültige Signatur gelesen würde.
"""
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from test_docker_update import AUFTRAG, host, schluessel, docker_anlage, _signiert, WURZEL  # noqa: F401,E402
from test_oberflaeche import client  # noqa: F401,E402
import update_paket as up  # noqa: E402

ALT_COMPOSE = b"services:\n  exo-smtp-relay:\n    ports:\n      - \"25:25\"\n"
NEU_COMPOSE = b"services:\n  exo-smtp-relay:\n    ports:\n      - \"25:25\"\n      - \"587:587\"\n"


def _h(b: bytes) -> str:
    return "sha256:" + hashlib.sha256(b).hexdigest()


def _einrichten(host, *, aktuell=ALT_COMPOSE, bekannt=(ALT_COMPOSE,), datei=NEU_COMPOSE, gemeldet=None):
    (host["ordner"] / "docker-compose.yml").write_bytes(aktuell)
    aus = f"compose {gemeldet or _h(datei)}\n" + "".join(f"bekannt {_h(b)}\n" for b in bekannt)
    (host["fake"] / "compose_aus").write_text(aus)
    (host["fake"] / "compose_datei").write_bytes(datei)


def _compose(host) -> bytes:
    return (host["ordner"] / "docker-compose.yml").read_bytes()


# ── a) unveränderte, früher ausgelieferte Datei: still ersetzt ────────────────

def test_unveraenderte_datei_wird_ersetzt_ohne_meldung(host):
    _einrichten(host)
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "success", st
    assert _compose(host) == NEU_COMPOSE
    assert not st.get("compose_sicherung") and not st.get("compose_diff")
    assert not list(host["ordner"].glob("docker-compose.yml.vor-*")), "nichts zu sichern"
    assert "durch die Datei dieser Fassung ersetzt" in st["log"]


# ── b) Handänderung: ersetzt + gesichert + Aufgabe mit dem Unterschied ───────

def test_handgeaenderte_datei_wird_gesichert_ersetzt_und_gemeldet(host):
    handgemacht = ALT_COMPOSE.replace(b'"25:25"', b'"2525:25"')
    _einrichten(host, aktuell=handgemacht)
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "success", st
    assert _compose(host) == NEU_COMPOSE
    sicherung = host["ordner"] / st["compose_sicherung"]
    assert st["compose_sicherung"] == f"docker-compose.yml.vor-0.3.10-beta" and sicherung.read_bytes() == handgemacht
    assert '-      - "2525:25"' in st["compose_diff"] and '+      - "587:587"' in st["compose_diff"]
    assert "wich von der ausgelieferten Fassung ab" in st["log"] and "docker-compose.override.yml" in st["log"]


def test_zweite_sicherung_ueberschreibt_die_erste_nicht(host):
    _einrichten(host, aktuell=b"von Hand 1\n")
    (host["ordner"] / "docker-compose.yml.vor-0.3.10-beta").write_bytes(b"aelteste\n")
    st, _ = host["lauf"](AUFTRAG)
    assert (host["ordner"] / "docker-compose.yml.vor-0.3.10-beta").read_bytes() == b"aelteste\n"
    assert st["compose_sicherung"] != "docker-compose.yml.vor-0.3.10-beta"
    assert (host["ordner"] / st["compose_sicherung"]).read_bytes() == b"von Hand 1\n"


# ── c) Hash passt nicht zur signierten Zeile: nichts ersetzt ─────────────────

def test_falscher_hash_ersetzt_nichts(host):
    _einrichten(host, gemeldet=_h(b"andere Datei"))
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "success", "das Image-Update läuft weiter"
    assert _compose(host) == ALT_COMPOSE
    assert "Prüfsumme der geholten Datei stimmt nicht" in st["log"]


def test_ohne_compose_im_release_bleibt_die_datei(host):
    _einrichten(host)
    (host["fake"] / "compose_fehler").write_text("Abgelehnt: COMPOSE-DIGEST von v0.3.11-beta nicht ladbar: 404")
    (host["fake"] / "run_fehler").write_text("Abgelehnt: COMPOSE-DIGEST von v0.3.11-beta nicht ladbar: 404")
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "success" and _compose(host) == ALT_COMPOSE
    assert "nicht aus dem Release übernommen" in st["log"]


def test_fremde_ausgabe_der_pruefung_wird_verworfen(host):
    _einrichten(host)
    (host["fake"] / "compose_aus").write_text(f"compose {_h(NEU_COMPOSE)}\nrm -rf /\n")
    st, _ = host["lauf"](AUFTRAG)
    assert _compose(host) == ALT_COMPOSE and "unerwartete Ausgabe" in st["log"]


# ── Ältere laufende Fassung: die Prüfung läuft im neuen Abbild ────────────────

def test_aeltere_laufende_fassung_holt_die_compose_datei_aus_dem_neuen_abbild(host):
    _einrichten(host)
    (host["fake"] / "exec_lehnt_ab").touch()
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "success", st
    assert _compose(host) == NEU_COMPOSE, "die Datei der neuen Fassung kommt trotz alter laufender Fassung mit"
    assert not st.get("compose_hinweis")
    lauf = [z for z in aufrufe.splitlines() if z.startswith("run ")]
    assert len(lauf) == 1 and "--von 0.3.10-beta" in lauf[0] and f"@sha256:{'a' * 64}" in lauf[0], lauf
    assert "/data:/app/data" in lauf[0] and "--entrypoint python" in lauf[0]
    assert aufrufe.index("pull ghcr.io") < aufrufe.index("run --rm"), "das Abbild ist vorher geladen"


def test_scheitert_auch_das_neue_abbild_sagt_die_seite_dass_die_datei_blieb(host, client, docker_anlage):  # noqa: F811
    import json
    from test_oberflaeche import _anmelden
    _einrichten(host)
    (host["fake"] / "exec_lehnt_ab").touch()
    (host["fake"] / "run_fehler").write_text("Abgelehnt: COMPOSE-DIGEST von v0.3.11-beta nicht ladbar: 404")
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "success" and _compose(host) == ALT_COMPOSE
    assert "docker-compose.yml der neuen Fassung konnte nicht übernommen werden" in st["compose_hinweis"]
    _anmelden(client)
    (docker_anlage / ".update-status").write_text(json.dumps(st))
    html = client.get("/aktualisierung").text
    assert 'id="compose-nicht-uebernommen"' in html and "blieb unverändert" in html
    st["compose_hinweis"] = ""
    (docker_anlage / ".update-status").write_text(json.dumps(st))
    assert 'id="compose-nicht-uebernommen"' not in client.get("/aktualisierung").text


def test_docker_bild_compose_mit_von_prueft_gegen_die_angegebene_fassung(schluessel, tmp_path, monkeypatch, capsys):
    import docker_bild
    text, sig = _signiert(schluessel, up.compose_schreiben(NEU_COMPOSE, [_h(ALT_COMPOSE)]))
    inhalt = {"COMPOSE-DIGEST": text, "COMPOSE-DIGEST.sig": sig, "docker-compose.yml": NEU_COMPOSE}
    monkeypatch.setattr(docker_bild, "_laden", lambda url, max_bytes: inhalt[url.rsplit("/", 1)[1]])
    monkeypatch.setattr(docker_bild.config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(docker_bild.config, "VERSION", "0.5.4-beta")          # das neue Abbild kennt nur sich selbst
    assert docker_bild.main(["0.5.4-beta", "compose"]) == 1, "ohne --von gilt es als nicht neuer"
    assert docker_bild.main(["0.5.4-beta", "compose", "--von", "0.5.3-beta"]) == 0
    assert f"compose {_h(NEU_COMPOSE)}" in capsys.readouterr().out
    assert docker_bild.main(["0.5.4-beta", "compose", "--von", "0.5.4-beta"]) == 1, "nie rückwärts oder gleich"


# ── d) Gesund-Test schlägt fehl: alte Datei zurück ───────────────────────────

def test_ruecknahme_legt_die_alte_datei_zurueck_und_meldet_nichts_als_ersetzt(host):
    handgemacht = b"von Hand\n"
    _einrichten(host, aktuell=handgemacht)
    (host["fake"] / "start_fehler").touch()
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and st["rolled_back"] is True, st
    assert _compose(host) == handgemacht, "die Handänderung ist wieder da"
    assert not st.get("compose_sicherung") and not st.get("compose_diff")
    assert "docker-compose.yml der vorigen Fassung zurückgelegt" in st["log"]


# ── Release: Signatur, Hash, Liste ───────────────────────────────────────────

def test_compose_digest_rundlauf_und_strenges_lesen(schluessel):
    text = up.compose_schreiben(NEU_COMPOSE, [_h(ALT_COMPOSE)])
    t, sig = _signiert(schluessel, text)
    neu, bekannt = up.compose_pruefen(t, sig, NEU_COMPOSE)
    assert neu == _h(NEU_COMPOSE) and bekannt == {_h(ALT_COMPOSE)}
    with pytest.raises(up.PaketFehler, match="stimmt nicht"):
        up.compose_pruefen(t, sig, NEU_COMPOSE + b"#")                 # andere Datei
    with pytest.raises(up.PaketFehler, match="Signatur"):
        up.compose_pruefen(t.replace(b"bekannt", b"bekannt "), sig, NEU_COMPOSE)    # Text verändert
    for kaputt in (text + "sha256:" + "a" * 64 + "  fremd\n", text + text.splitlines()[0] + "\n", "\n"):
        with pytest.raises(up.PaketFehler):
            up.compose_lesen(kaputt)


def test_image_digests_bleiben_fuer_aeltere_relays_unveraendert():
    """IMAGE-DIGESTS bekommt keine neue Zeile: ein laufendes älteres Relay liest die Datei streng."""
    text = up.bilder_schreiben("0.5.4-beta", {"relay": "sha256:" + "a" * 64, "mta": "sha256:" + "b" * 64})
    assert len(text.splitlines()) == 2 and "compose" not in text


def test_jede_ausgelieferte_compose_datei_steht_in_der_hashliste():
    liste = (WURZEL / "tools" / "compose-hashen.txt").read_text(encoding="utf-8")
    h = _h((WURZEL / "docker-compose.yml").read_bytes().replace(b"\r\n", b"\n"))   # Windows-Checkout: CRLF
    assert h in liste, ("docker-compose.yml hat sich geändert: den Hash in tools/compose-hashen.txt ergänzen "
                        f"({h} <Fassung>), sonst gilt sie beim Betreiber als Handänderung")


def test_release_werkzeug_schreibt_und_prueft_die_compose_datei(tmp_path, schluessel, monkeypatch):
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
    sys.path.insert(0, str(WURZEL / "tools"))
    import release
    monkeypatch.setenv("RELEASE_SIGNING_KEY", schluessel.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode())
    assert release.compose(str(tmp_path)) == 0
    assert (tmp_path / "docker-compose.yml").read_bytes() == (WURZEL / "docker-compose.yml").read_bytes()
    assert release.signieren(str(tmp_path / "COMPOSE-DIGEST")) == 0
    assert (tmp_path / "COMPOSE-DIGEST.sig").exists()
    assert release.compose_pruefen(str(tmp_path)) == 0
    (tmp_path / "docker-compose.yml").write_bytes(b"manipuliert\n")
    assert release.compose_pruefen(str(tmp_path)) == 1


def test_release_workflow_veroeffentlicht_die_compose_datei_signiert():
    wf = (WURZEL / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "release.py compose dist-bilder" in wf and "signieren dist-bilder/COMPOSE-DIGEST" in wf
    assert "release.py compose-pruefen dist-bilder" in wf


# ── docker_bild compose (im Container) ───────────────────────────────────────

def test_docker_bild_compose_legt_die_datei_nur_nach_pruefung_ab(schluessel, tmp_path, monkeypatch):
    import docker_bild
    text, sig = _signiert(schluessel, up.compose_schreiben(NEU_COMPOSE, [_h(ALT_COMPOSE)]))
    inhalt = {"COMPOSE-DIGEST": text, "COMPOSE-DIGEST.sig": sig, "docker-compose.yml": NEU_COMPOSE}
    monkeypatch.setattr(docker_bild, "_laden", lambda url, max_bytes: inhalt[url.rsplit("/", 1)[1]])
    ziel = tmp_path / ".update-compose"
    neu, bekannt = docker_bild.compose("0.5.4-beta", ziel, aktuell="0.5.3-beta")
    assert neu == _h(NEU_COMPOSE) and ziel.read_bytes() == NEU_COMPOSE and bekannt == {_h(ALT_COMPOSE)}
    ziel.unlink()
    inhalt["docker-compose.yml"] = b"unterschoben\n"
    with pytest.raises(up.PaketFehler):
        docker_bild.compose("0.5.4-beta", ziel, aktuell="0.5.3-beta")
    assert not ziel.exists(), "eine nicht geprüfte Datei wird nie abgelegt"
    with pytest.raises(up.PaketFehler, match="nicht neuer"):
        docker_bild.compose("0.5.3-beta", ziel, aktuell="0.5.4-beta")


# ── Oberfläche: die Meldung, dass ersetzt wurde ──────────────────────────────

def test_seite_meldet_die_ersetzte_compose_datei_mit_dem_unterschied(client, docker_anlage):  # noqa: F811
    import json
    from test_oberflaeche import _anmelden
    _anmelden(client)
    st = {"state": "success", "version_before": "0.3.10-beta", "version_after": "0.3.11-beta", "target_version": "0.3.11-beta",
          "finished": "2026-12-18T20:00:00Z", "log": "fertig", "rolled_back": False}
    (docker_anlage / ".update-status").write_text(json.dumps(st))
    assert 'id="compose-ersetzt"' not in client.get("/aktualisierung").text, "ohne Ersetzen keine Meldung"
    st.update(compose_sicherung="docker-compose.yml.vor-0.3.10-beta", compose_diff='-      - "2525:25"\n+      - "<587>:587"')
    (docker_anlage / ".update-status").write_text(json.dumps(st))
    html = client.get("/aktualisierung").text
    assert 'id="compose-ersetzt"' in html and "docker-compose.yml.vor-0.3.10-beta" in html
    assert "docker-compose.override.yml" in html and "2525:25" in html
    assert "&lt;587&gt;" in html, "der Unterschied ist maskiert"


def test_install_skript_startet_den_dienst_neu():
    """Ein schon laufender Dienst würde sonst mit der alten Fassung des Skripts weiterarbeiten (kein Ersetzen der Compose-Datei)."""
    text = (WURZEL / "linux" / "docker-update" / "install.sh").read_text(encoding="utf-8")
    assert "systemctl restart exo-smtp-relay-docker-update.service" in text
    assert "enable --now" not in text


# ── Portkonflikt beim Start: Rücknahme ───────────────────────────────────────

def _lauf_mit_skript(host, skript: Path):
    """Den Host-Dienst aus einer anderen Skriptdatei einmal laufen lassen (für Gegenproben)."""
    import json
    import os
    import subprocess as sp
    (host["ordner"] / "data" / ".update-trigger").write_text(json.dumps(AUFTRAG))
    env = {**os.environ, "PATH": f"{host['ordner'].parent / 'bin'}:{os.environ['PATH']}", "FAKE": str(host["fake"]),
           "ORDNER": str(host["ordner"]), "EINMAL": "1", "TAKT_S": "0", "HEALTH_FRIST_S": "1", "HEALTH_TAKT_S": "0"}
    r = sp.run(["bash", str(skript), str(host["ordner"])], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads((host["ordner"] / "data" / ".update-status").read_text())


def test_portkonflikt_nach_dem_ersetzen_wird_zurueckgenommen(host):
    """Belegt ein anderer Dienst Port 587, startet das Relay mit der neuen Compose-Datei nicht. Der Update-Dienst legt
    dann die alte Datei und die alten Abbilder zurück, und die vorige Fassung läuft wieder."""
    _einrichten(host)
    (host["fake"] / "port_konflikt").touch()
    env_vorher = host["env"]()
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and st["rolled_back"] is True, st
    assert _compose(host) == ALT_COMPOSE, "die alte Compose-Datei ist zurück"
    assert sorted(host["env"]().splitlines()) == sorted(env_vorher.splitlines()), "die alten Abbilder sind zurück"
    assert "docker-compose.yml der vorigen Fassung zurückgelegt" in st["log"]
    assert "Vorige Fassung v0.3.10-beta läuft wieder" in st["log"]
    assert aufrufe.count("compose up -d") == 2
    assert st["version_after"] == "0.3.10-beta"


def test_portkonflikt_gegenprobe_ohne_ruecknahme_bleibt_das_relay_unten(host):
    """Gegenprobe: Ohne das Zurücklegen der Compose-Datei scheitert auch der zweite Start; der Test oben erkennt das."""
    skript = WURZEL / "linux" / "docker-update" / "exo-smtp-relay-docker-update.sh"
    text = skript.read_text(encoding="utf-8")
    assert "  compose_zuruecknehmen\n" in text
    kaputt = host["ordner"].parent / "ohne-ruecknahme.sh"
    kaputt.write_text(text.replace("  compose_zuruecknehmen\n", "  true\n", 1), encoding="utf-8")
    _einrichten(host)
    (host["fake"] / "port_konflikt").touch()
    st = _lauf_mit_skript(host, kaputt)
    assert _compose(host) == NEU_COMPOSE, "ohne Rücknahme bleibt die neue Datei liegen"
    assert "WARNUNG: Auch die vorige Fassung meldet sich nicht gesund" in st["log"]
