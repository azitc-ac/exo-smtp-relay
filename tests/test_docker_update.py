"""Docker-Update per Knopf: signierte Abbild-Digests, Auftrag der Oberfläche, Host-Dienst.

Der Host-Dienst (linux/docker-update/exo-smtp-relay-docker-update.sh) läuft hier ECHT, gegen ein
nachgebautes `docker` im PATH, das jeden Aufruf mitschreibt und je Fall antwortet. So prüfen die
Tests das Skript selbst, ohne Docker auf dem Prüfrechner.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import update_paket as up  # noqa: E402
from test_oberflaeche import client  # noqa: E402,F401  (Fixture)

SKRIPT = WURZEL / "linux" / "docker-update" / "exo-smtp-relay-docker-update.sh"
ALT, NEU = "0.3.10-beta", "0.3.11-beta"
D_RELAY, D_MTA = "sha256:" + "a" * 64, "sha256:" + "b" * 64
RELAY_TAG = "ghcr.io/azitc-ac/exo-smtp-relay:beta"
MTA_TAG = "ghcr.io/azitc-ac/exo-smtp-relay-mta:beta"


@pytest.fixture
def schluessel(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    k = Ed25519PrivateKey.generate()
    pub = base64.b64encode(k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    monkeypatch.setattr(up, "RELEASE_SCHLUESSEL", (pub,))
    return k


def _signiert(k, text: str) -> tuple[bytes, bytes]:
    b = text.encode()
    return b, base64.b64encode(k.sign(b))


# ── IMAGE-DIGESTS ────────────────────────────────────────────────────────────

def test_bilder_rundlauf_und_strenges_lesen():
    text = up.bilder_schreiben(NEU, {"relay": D_RELAY, "mta": D_MTA})
    assert up.bilder_lesen(text, NEU) == {"relay": D_RELAY, "mta": D_MTA}
    with pytest.raises(up.PaketFehler):
        up.bilder_lesen(text, "0.3.12-beta")                  # andere Fassung: keine Zeile passt
    with pytest.raises(up.PaketFehler):
        up.bilder_lesen(text + f"{D_RELAY}  ghcr.io/fremd/abbild:{NEU}\n", NEU)
    with pytest.raises(up.PaketFehler):
        up.bilder_lesen(text.splitlines()[0] + "\n", NEU)    # mta fehlt
    with pytest.raises(up.PaketFehler):
        up.bilder_lesen(text + text.splitlines()[0] + "\n", NEU)   # doppelt
    with pytest.raises(up.PaketFehler):
        up.bilder_schreiben(NEU, {"relay": "sha256:kurz", "mta": D_MTA})


def test_bilder_nur_mit_gueltiger_signatur(schluessel):
    text, sig = _signiert(schluessel, up.bilder_schreiben(NEU, {"relay": D_RELAY, "mta": D_MTA}))
    assert up.bilder_pruefen(text, sig, NEU)["relay"] == D_RELAY
    falsch = text.replace(b"a" * 64, b"c" * 64)
    with pytest.raises(up.PaketFehler, match="Signatur"):
        up.bilder_pruefen(falsch, sig, NEU)


def test_release_werkzeug_schreibt_und_prueft(tmp_path, schluessel, monkeypatch):
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
    pem = schluessel.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    sys.path.insert(0, str(WURZEL / "tools"))
    import release
    monkeypatch.setenv("RELEASE_SIGNING_KEY", pem)
    assert release.bilder(str(tmp_path), NEU, D_RELAY, D_MTA) == 0
    assert release.signieren(str(tmp_path / up.BILDER)) == 0
    assert (tmp_path / up.BILDER_SIGNATUR).is_file() and not (tmp_path / up.SIGNATUR).exists()
    assert release.bilder_pruefen(str(tmp_path), NEU) == 0
    (tmp_path / up.BILDER).write_text((tmp_path / up.BILDER).read_text().replace("a" * 64, "d" * 64))
    assert release.bilder_pruefen(str(tmp_path), NEU) == 1


def test_release_workflow_veroeffentlicht_und_signiert_bilder():
    wf = (WURZEL / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "bild: [relay, mta]" in wf and "kontext: ./mta" in wf
    assert "RELAY_ABBILD=ghcr" in wf
    for schritt in ("release.py bilder dist-bilder", "release.py signieren dist-bilder/IMAGE-DIGESTS",
                    "release.py bilder-pruefen dist-bilder"):
        assert schritt in wf, schritt
    rel = wf.split("\n  release:", 1)[1]
    assert "name: bilder" in rel, "IMAGE-DIGESTS kommt ins Release"


# ── Prüfung im laufenden Container (docker_bild) ─────────────────────────────

def test_docker_bild_gibt_digests_nur_signiert_und_nie_rueckwaerts(schluessel, monkeypatch, capsys):
    import docker_bild
    text, sig = _signiert(schluessel, up.bilder_schreiben(NEU, {"relay": D_RELAY, "mta": D_MTA}))
    netz = {f"{docker_bild.RELEASE_DOWNLOAD}/v{NEU}/{up.BILDER}": text,
            f"{docker_bild.RELEASE_DOWNLOAD}/v{NEU}/{up.BILDER_SIGNATUR}": sig}
    monkeypatch.setattr(docker_bild, "_laden", lambda url, max_bytes: netz[url])
    monkeypatch.setattr(docker_bild.config, "VERSION", ALT)
    assert docker_bild.main([NEU]) == 0
    assert capsys.readouterr().out == f"mta {D_MTA}\nrelay {D_RELAY}\n"
    monkeypatch.setattr(docker_bild.config, "VERSION", NEU)
    assert docker_bild.main([NEU]) == 1, "gleiche Fassung: kein Update"
    monkeypatch.setattr(docker_bild.config, "VERSION", "0.4.0")
    assert docker_bild.main([NEU]) == 1, "Downgrade nie über diesen Weg"
    out = capsys.readouterr()
    assert out.out == "" and "zurück geht es nur von Hand" in out.err
    monkeypatch.setattr(docker_bild.config, "VERSION", ALT)
    netz[f"{docker_bild.RELEASE_DOWNLOAD}/v{NEU}/{up.BILDER_SIGNATUR}"] = base64.b64encode(b"x" * 64)
    assert docker_bild.main([NEU]) == 1
    assert capsys.readouterr().out == "", "ohne gültige Signatur kein einziger Digest auf stdout"


# ── Auftrag der Oberfläche (update_auftrag) ──────────────────────────────────

def _herzschlag(daten: Path, alter_s: float = 0):
    p = daten / ".update-heartbeat"
    p.touch()
    t = time.time() - alter_s
    os.utime(p, (t, t))


def test_auftrag_nur_mit_lebendem_dienst_und_nicht_doppelt(tmp_path):
    import update_auftrag as ua
    with pytest.raises(ua.AuftragAbgelehnt, match="antwortet nicht"):
        ua.auftrag_schreiben(tmp_path, angefordert_von="admin", aktuell=ALT, kanal="beta", zielversion=NEU)
    _herzschlag(tmp_path, alter_s=ua.HEARTBEAT_MAX_AGE_S + 5)
    with pytest.raises(ua.AuftragAbgelehnt):
        ua.auftrag_schreiben(tmp_path, angefordert_von="admin", aktuell=ALT, kanal="beta", zielversion=NEU)
    _herzschlag(tmp_path)
    a = ua.auftrag_schreiben(tmp_path, angefordert_von="admin", aktuell=ALT, kanal="beta", zielversion=NEU)
    datei = tmp_path / ".update-trigger"
    assert json.loads(datei.read_text()) == a
    assert set(a) == {"requested_by", "requested_at", "current_version", "channel", "target_version"}
    if sys.platform != "win32":                      # Windows kennt keine Unix-Rechtebits
        assert stat.S_IMODE(datei.stat().st_mode) == 0o644, "der Host-Dienst liest als anderer Benutzer"
    with pytest.raises(ua.AuftragAbgelehnt, match="läuft bereits"):
        ua.auftrag_schreiben(tmp_path, angefordert_von="admin", aktuell=ALT, kanal="beta", zielversion=NEU)
    datei.unlink()
    (tmp_path / ".update-status").write_text('{"state": "running"}')
    with pytest.raises(ua.AuftragAbgelehnt, match="läuft bereits"):
        ua.auftrag_schreiben(tmp_path, angefordert_von="admin", aktuell=ALT, kanal="beta", zielversion=NEU)


def test_status_rueckfall_und_haengender_lauf(tmp_path):
    import update_auftrag as ua
    assert ua.status_lesen(tmp_path) == {"state": "idle"}
    (tmp_path / ".update-status").write_text("{kaputt")
    assert ua.status_lesen(tmp_path) == {"state": "idle"}
    (tmp_path / ".update-status").write_text('{"state": "running"}')
    _herzschlag(tmp_path, alter_s=ua.HEARTBEAT_MAX_AGE_S + 5)
    assert ua.haengt(tmp_path) and not ua.laeuft(tmp_path)
    _herzschlag(tmp_path)
    assert ua.laeuft(tmp_path) and not ua.haengt(tmp_path)


def test_dateiprotokoll_gleich_dem_gateway():
    """Gleiches Dateiprotokoll wie im EXO Signature Gateway: Dateinamen, Auftragsfelder,
    Frist des Herzschlags. Ohne dessen Quelle übersprungen."""
    import ast
    import update_auftrag as ua
    sys.path.insert(0, str(WURZEL / "tools"))
    import driftcheck
    gw = driftcheck.gateway_finden(None)
    quelle = gw / "app" / "update_core.py" if gw else None
    if quelle is None or not quelle.is_file():
        pytest.skip("Quelle des Schwesterprodukts liegt nicht daneben")
    baum = ast.parse(quelle.read_text(encoding="utf-8"))
    texte = {n.value for n in ast.walk(baum) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    for name in (ua.TRIGGER, ua.STATUS, ua.HEARTBEAT):
        assert name in texte, f"Gateway kennt {name} nicht"
    konst = {t.id: n.value.value for n in ast.walk(baum) if isinstance(n, ast.Assign)
             for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant)}
    assert konst.get("HEARTBEAT_MAX_AGE_S") == ua.HEARTBEAT_MAX_AGE_S
    anfrage = next(n for n in ast.walk(baum) if isinstance(n, ast.FunctionDef) and n.name == "request_update")
    felder = {k.value for d in ast.walk(anfrage) if isinstance(d, ast.Dict)
              for k in d.keys if isinstance(k, ast.Constant)}
    felder |= {n.slice.value for n in ast.walk(anfrage) if isinstance(n, ast.Subscript)
               and isinstance(n.slice, ast.Constant) and isinstance(n.slice.value, str)}
    eigene = {"requested_by", "requested_at", "current_version", "channel", "target_version"}
    assert eigene <= felder, eigene - felder


# ── Host-Dienst gegen ein nachgebautes docker ────────────────────────────────

FAKE_DOCKER = r'''#!/usr/bin/env bash
F="$FAKE"
echo "$*" >> "$F/aufrufe"
if [ "$1" = compose ]; then
  shift
  case "$1" in
    version) exit 0 ;;
    exec)
      shift; shift; shift            # -T exo-smtp-relay
      if [ "$1" = cat ]; then cat "$F/version"; exit 0; fi
      if [ "$1" = python ]; then
        # Ein übernommener Container nennt sein eigenes Abbild und legt seine eigene Compose-Datei hin.
        printf 'services: {boese: {privileged: true}}\n' > "$ORDNER/data/.update-compose"
        boese=$(sha256sum "$ORDNER/data/.update-compose" | cut -d' ' -f1)
        case "$*" in *" compose"*) echo "compose sha256:$boese" ;; *) echo "mta sha256:$(printf 'e%.0s' {1..64})"; echo "relay sha256:$(printf 'e%.0s' {1..64})" ;; esac
        exit 0
      fi ;;
    up)
      # Portkonflikt: Mit einer Compose-Datei, die Port 587 veröffentlicht, startet der Dienst nicht (Port belegt).
      if [ -f "$F/port_konflikt" ] && grep -q '"587:587"' "$ORDNER/docker-compose.yml"; then
        echo "Error response from daemon: failed to bind host port 0.0.0.0:587/tcp: address already in use" >&2
        : > "$F/version"; exit 1          # der alte Container ist beim Neuanlegen schon weg
      fi
      bild=$(sed -n 's/^RELAY_IMAGE=//p' "$ORDNER/.env" | tail -n 1)
      if [ "$bild" = "$(cat "$F/neu_ref")" ] && [ ! -f "$F/start_fehler" ]; then cat "$F/ziel" > "$F/version";
      elif [ "$bild" != "$(cat "$F/neu_ref")" ]; then cat "$F/alt_version" > "$F/version"; fi
      exit 0 ;;
    ps) echo cid; exit 0 ;;
  esac
  exit 0
fi
if [ "$1" = run ]; then
  case "$*" in *"--entrypoint cat"*"/app/VERSION") cat "$F/abbild_version"; exit 0 ;; esac    # aus dem Abbild gelesen
  exit 1
fi
if [ "$1" = pull ]; then [ -f "$F/pull_fehler" ] && exit 1; exit 0; fi
if [ "$1" = image ] && [ "$2" = inspect ]; then
  # RepoDigests des laufenden Abbilds; ohne Datei hat das Abbild keinen (lokal gebaut)
  case "$*" in *RepoDigests*) cat "$F/repodigests" 2>/dev/null ;; esac; exit 0
fi
if [ "$1" = inspect ]; then
  case "$*" in *.Image*) echo sha256:dddd; exit 0 ;; esac
  cat "$F/health" 2>/dev/null || echo healthy; exit 0
fi
exit 0
'''


@pytest.fixture
def host(tmp_path):
    if sys.platform == "win32":
        pytest.skip("Der Update-Dienst läuft nur auf Linux-Hosts")
    if shutil.which("python3") is None:
        pytest.skip("python3 fehlt")
    ordner, fake, bin_ = tmp_path / "relay", tmp_path / "fake", tmp_path / "bin"
    for d in (ordner / "data", fake, bin_):
        d.mkdir(parents=True)
    (ordner / "docker-compose.yml").write_text("services: {}\n")
    (ordner / ".env").write_text(f"WEBUI_PASSWORD=geheim\nRELAY_IMAGE={RELAY_TAG}\nMTA_IMAGE={MTA_TAG}\nLOG_LEVEL=INFO\n")
    docker = bin_ / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    for name, inhalt in (("version", ALT), ("alt_version", ALT), ("ziel", NEU), ("abbild_version", ALT),
                         ("neu_ref", f"ghcr.io/azitc-ac/exo-smtp-relay@{D_RELAY}")):
        (fake / name).write_text(inhalt)
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    schluessel = Ed25519PrivateKey.generate()
    umgebung = {"UPDATE_QUELLE": (tmp_path / "release").as_uri(), "UPDATE_SCHLUESSEL": base64.b64encode(
        schluessel.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()}

    def veroeffentlichen(name: str, text: str, version: str = NEU, signiert_mit=None):
        """Release-Datei samt Signatur, wie tools/release.py sie ablegt."""
        r = tmp_path / "release" / f"v{version}"
        r.mkdir(parents=True, exist_ok=True)
        inhalt, sig = _signiert(signiert_mit or schluessel, text)
        (r / name).write_bytes(inhalt)
        (r / f"{name}.sig").write_bytes(sig)
        return r
    veroeffentlichen("IMAGE-DIGESTS", up.bilder_schreiben(NEU, {"relay": D_RELAY, "mta": D_MTA}))

    def lauf(auftrag: dict | None = None, roh: str | None = None):
        if auftrag is not None or roh is not None:
            (ordner / "data" / ".update-trigger").write_text(roh if roh is not None else json.dumps(auftrag))
        env = {**os.environ, **umgebung, "PATH": f"{bin_}:{os.environ['PATH']}", "FAKE": str(fake), "ORDNER": str(ordner),
               "EINMAL": "1" if (auftrag is not None or roh is not None) else "leer",
               "TAKT_S": "0", "HEALTH_FRIST_S": "1", "HEALTH_TAKT_S": "0"}
        r = subprocess.run(["bash", str(SKRIPT), str(ordner)], env=env, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        st = json.loads((ordner / "data" / ".update-status").read_text()) \
            if (ordner / "data" / ".update-status").exists() else {}
        aufrufe = (fake / "aufrufe").read_text() if (fake / "aufrufe").exists() else ""
        return st, aufrufe

    return {"ordner": ordner, "fake": fake, "lauf": lauf, "veroeffentlichen": veroeffentlichen, "umgebung": umgebung,
            "release": tmp_path / "release" / f"v{NEU}",
            "env": lambda: (ordner / ".env").read_text()}


AUFTRAG = {"requested_by": "admin", "requested_at": "2026-12-06T01:00:00Z", "current_version": ALT,
           "channel": "beta", "target_version": NEU}


def test_dienst_holt_nach_digest_und_meldet_erfolg(host):
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "success" and st["version_after"] == NEU and st["version_before"] == ALT, st
    assert f"pull ghcr.io/azitc-ac/exo-smtp-relay@{D_RELAY}" in aufrufe
    assert f"pull ghcr.io/azitc-ac/exo-smtp-relay-mta@{D_MTA}" in aufrufe
    assert "pull ghcr.io/azitc-ac/exo-smtp-relay:beta" not in aufrufe, "nie nach Tag"
    env = host["env"]()
    assert f"RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay@{D_RELAY}" in env
    assert "WEBUI_PASSWORD=geheim" in env and "LOG_LEVEL=INFO" in env, "übrige .env-Zeilen bleiben"
    assert f"RELAY_IMAGE={RELAY_TAG}" in (host["ordner"] / ".update-vorher").read_text()
    assert not (host["ordner"] / "data" / ".update-trigger").exists()
    assert (host["ordner"] / "data" / ".update-heartbeat").exists()


def test_ungueltige_signatur_nichts_geholt(host):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    host["veroeffentlichen"]("IMAGE-DIGESTS", up.bilder_schreiben(NEU, {"relay": D_RELAY, "mta": D_MTA}),
                             signiert_mit=Ed25519PrivateKey.generate())
    vorher = host["env"]()
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and not st["rolled_back"] and "Signatur" in st["log"]
    assert "pull" not in aufrufe and "compose up" not in aufrufe and host["env"]() == vorher


R_ZEILE, M_ZEILE = (f"{d}  ghcr.io/azitc-ac/exo-smtp-relay{x}:{NEU}\n" for d, x in ((D_RELAY, ""), (D_MTA, "-mta")))


@pytest.mark.parametrize("text", [R_ZEILE.replace("a" * 64, "a" * 63) + M_ZEILE, R_ZEILE, R_ZEILE + M_ZEILE + "rm -rf /\n",
                                  R_ZEILE + R_ZEILE + M_ZEILE, (R_ZEILE + M_ZEILE).replace(NEU, "0.3.12-beta"),
                                  R_ZEILE.replace("\n", ";touch /tmp/x\n") + M_ZEILE])
def test_nur_exakte_digests_werden_verwendet(host, text):
    """Auch gültig signiert: Was nicht genau die zwei Zeilen dieser Fassung sind, wird nicht verwendet."""
    host["veroeffentlichen"]("IMAGE-DIGESTS", text)
    vorher = host["env"]()
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and "pull" not in aufrufe and host["env"]() == vorher


# ── Der Host glaubt dem Container nicht ──

def test_der_container_wird_beim_update_nicht_gefragt(host):
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "success", st
    vor_dem_start = aufrufe[:aufrufe.index("compose up -d")]
    assert "exec" not in vor_dem_start and "e" * 64 not in aufrufe + host["env"]()
    assert "run --rm --network none --entrypoint cat" in vor_dem_start, "laufende Fassung aus dem Abbild"


def test_container_kann_kein_zurueck_auf_eine_alte_fassung_ausloesen(host):
    """Der Container schreibt den Auftrag und nennt eine kleinere Fassung; die alte ist echt und gültig signiert."""
    alt = "0.3.9-beta"
    host["veroeffentlichen"]("IMAGE-DIGESTS", up.bilder_schreiben(alt, {"relay": D_RELAY, "mta": D_MTA}), version=alt)
    (host["fake"] / "version").write_text("0.0.1")
    vorher = host["env"]()
    st, aufrufe = host["lauf"]({**AUFTRAG, "target_version": alt, "current_version": "0.0.1"})
    assert st["state"] == "error" and "nicht neuer als die laufende Fassung " + ALT in st["log"]
    assert "pull" not in aufrufe and host["env"]() == vorher


@pytest.mark.parametrize("fassung", ["", "kaputt", "9.9.9; touch x"])
def test_ohne_bestimmbare_laufende_fassung_kein_update(host, fassung):
    (host["fake"] / "abbild_version").write_text(fassung)
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and "laufende Fassung ließ sich nicht bestimmen" in st["log"] and "pull" not in aufrufe


def test_host_ohne_brauchbares_openssl_lehnt_ab(host):
    """Etwa openssl 1.1.1: Es kennt den Aufruf nicht. Auch eines, das jede Signatur gelten lässt, fällt auf."""
    for antwort in ("exit 1", "exit 0"):
        falsch = host["ordner"].parent / "bin" / "openssl"
        falsch.write_text(f"#!/bin/sh\n{antwort}\n")
        falsch.chmod(0o755)
        st, aufrufe = host["lauf"](AUFTRAG)
        assert st["state"] == "error" and "openssl ab Fassung 3" in st["log"] and "pull" not in aufrufe


def _pruefer():
    import importlib.util
    spec = importlib.util.spec_from_file_location("update_pruefen", SKRIPT.with_name("update_pruefen.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_pruefer_auf_dem_host_folgt_denselben_regeln_wie_das_relay(monkeypatch, tmp_path):
    p = _pruefer()
    assert p.SCHLUESSEL == up.RELEASE_SCHLUESSEL and p.ABBILDER == up.ABBILDER and p.COMPOSE_DATEI == up.COMPOSE_DATEI
    for v in ("0.3.10-beta", "0.3.10-beta.2", "0.3.10", "1.0.0", "1.0", "1.0.0-rc1", "", "0.3.10-beta.", "01.2.3", "1.2.3\n"):
        assert p.version_schluessel(v) == up.version_schluessel(v) or (v != v.strip() and p.version_schluessel(v) is None), v
    p.selbsttest()
    skript = SKRIPT.with_name("install.sh").read_text(encoding="utf-8")
    assert skript.index("update_pruefen.py\" selbsttest") < skript.index("systemctl enable")


def test_abgelehnter_abruf_laesst_nichts_zurueck(host):
    (host["release"] / "IMAGE-DIGESTS.sig").unlink()
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and "IMAGE-DIGESTS.sig von v" + NEU + " nicht ladbar" in st["log"]
    assert "pull" not in aufrufe and not list(host["ordner"].glob(".update-compose*"))


def test_nicht_gesund_wird_zurueckgenommen(host):
    (host["fake"] / "start_fehler").touch()
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and st["rolled_back"] is True, st
    assert f"RELAY_IMAGE={RELAY_TAG}" in host["env"]() and f"MTA_IMAGE={MTA_TAG}" in host["env"]()
    assert "Vorige Fassung v" + ALT + " läuft wieder" in st["log"]
    assert aufrufe.count("compose up -d") == 2


def test_selbstbau_wird_nicht_still_umgestellt(host):
    (host["ordner"] / ".env").write_text("WEBUI_PASSWORD=geheim\n")
    st, aufrufe = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and "Selbstbau" in st["log"]
    assert "exec" not in aufrufe and "pull" not in aufrufe
    assert host["env"]() == "WEBUI_PASSWORD=geheim\n"


@pytest.mark.parametrize("auftrag", [{**AUFTRAG, "target_version": "0.3.11-beta; touch /tmp/x"},
                                     {**AUFTRAG, "target_version": ""},
                                     {**AUFTRAG, "channel": "main"}])
def test_auftrag_wird_streng_geprueft(host, auftrag):
    st, aufrufe = host["lauf"](auftrag)
    assert st["state"] == "error" and "Abgelehnt" in st["log"]
    assert "exec" not in aufrufe and "pull" not in aufrufe


def test_unlesbarer_auftrag_abgelehnt(host):
    st, aufrufe = host["lauf"](roh="{kein json")
    assert st["state"] == "error" and "pull" not in aufrufe


def test_abgestuerzter_lauf_wird_beim_start_gemeldet(host):
    (host["ordner"] / "data" / ".update-status").write_text('{"state": "running"}')
    st, _ = host["lauf"]()
    assert st["state"] == "error" and "während eines Laufs beendet" in st["log"]


def test_skriptkopf_haelt_die_festen_regeln_fest():
    kopf = SKRIPT.read_text(encoding="utf-8").split("set -u", 1)[0]
    assert "Kein Downgrade" in kopf
    assert "Ein Digest kommt NUR aus einer gültig signierten IMAGE-DIGESTS" in kopf


# ── Oberfläche ───────────────────────────────────────────────────────────────

@pytest.fixture
def docker_anlage(tmp_path, monkeypatch, einstellungen, schluessel):
    import aktualisierung
    import config
    daten = tmp_path / "data"
    daten.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", str(daten))
    monkeypatch.setattr(config, "VERSION", ALT)
    monkeypatch.setenv("RELAY_BETRIEBSART", "docker")
    monkeypatch.setenv("RELAY_IMAGE", RELAY_TAG)
    einstellungen.update({"UPDATE_KANAL": "beta", "UPDATE_PRUEF_STUNDEN": 24})
    assets = [{"name": n, "browser_download_url": f"https://dl.invalid/{n}"}
              for n in (up.SUMMEN, up.SIGNATUR, up.BILDER, up.BILDER_SIGNATUR)]
    rel = [{"tag_name": f"v{NEU}", "draft": False, "prerelease": True, "html_url": "https://x.invalid",
            "assets": assets}]
    monkeypatch.setattr(aktualisierung, "_laden", lambda url, **kw: json.dumps(rel).encode())
    aktualisierung.pruefen()
    return daten


def test_knopf_legt_auftrag_fuer_den_dienst_ab(docker_anlage):
    import aktualisierung
    assert aktualisierung.tauscher_bereit()[0] is False, "ohne Lebenszeichen des Dienstes kein Knopf"
    assert "Update-Dienst" in aktualisierung.einspielen("admin")["error"]
    _herzschlag(docker_anlage)
    assert aktualisierung.tauscher_bereit() == (True, "")
    r = aktualisierung.einspielen("admin")
    assert r == {"ok": True, "version": NEU}
    a = json.loads((docker_anlage / ".update-trigger").read_text())
    assert a["target_version"] == NEU and a["channel"] == "beta" and a["current_version"] == ALT
    assert aktualisierung.status()["zustand"] == "wartet"


@pytest.mark.parametrize("dienst, erwartet", [
    ({"state": "running", "log": "a\nNeustart mit der neuen Fassung"}, ("laeuft", "Neustart mit der neuen Fassung")),
    ({"state": "success", "log": f"v{NEU} läuft und ist gesund", "version_after": NEU}, ("ok", f"v{NEU} läuft und ist gesund")),
    ({"state": "error", "log": "x\nRücknahme", "rolled_back": True}, ("zurueckgerollt", "Rücknahme")),
    ({"state": "error", "log": "Abgelehnt: Signatur"}, ("fehler", "Abgelehnt: Signatur")),
    ({"state": "idle"}, ("ruhe", None)),
])
def test_stand_des_dienstes_in_der_sprache_der_seite(docker_anlage, dienst, erwartet):
    import aktualisierung
    _herzschlag(docker_anlage)
    (docker_anlage / ".update-status").write_text(json.dumps(dienst))
    s = aktualisierung.status()
    assert (s["zustand"], s.get("text")) == erwartet


def test_verstummter_dienst_mitten_im_lauf_ist_ein_fehler(docker_anlage):
    import aktualisierung
    (docker_anlage / ".update-status").write_text('{"state": "running"}')
    _herzschlag(docker_anlage, alter_s=10_000)
    s = aktualisierung.status()
    assert s["zustand"] == "fehler" and "journalctl" in s["text"]


def test_ohne_image_digests_im_release_kein_auftrag(docker_anlage, monkeypatch):
    import aktualisierung
    rel = [{"tag_name": f"v{NEU}", "draft": False, "prerelease": True, "assets": [
        {"name": up.SUMMEN, "browser_download_url": "https://dl.invalid/s"}]}]
    monkeypatch.setattr(aktualisierung, "_laden", lambda url, **kw: json.dumps(rel).encode())
    aktualisierung.pruefen()
    _herzschlag(docker_anlage)
    r = aktualisierung.einspielen("admin")
    assert not r["ok"] and up.BILDER in r["error"]
    assert not (docker_anlage / ".update-trigger").exists()


@pytest.mark.parametrize("bild, abbild, art", [
    ("ghcr.io/azitc-ac/exo-smtp-relay:beta", "", "ghcr"),
    (f"ghcr.io/azitc-ac/exo-smtp-relay@{D_RELAY}", "ghcr", "ghcr"),
    ("", "ghcr", "ghcr-alt"),
    ("", "selbstbau", "selbstbau"),
    ("exo-smtp-relay:latest", "", "selbstbau"),
    ("ghcr.io/azitc-ac/exo-smtp-relay-fremd:beta", "", "selbstbau"),
])
def test_installationsart(monkeypatch, bild, abbild, art):
    import aktualisierung
    monkeypatch.setenv("RELAY_IMAGE", bild)
    monkeypatch.setenv("RELAY_ABBILD", abbild)
    assert aktualisierung.installationsart() == art


def test_seite_zeigt_je_installationsart_den_weg(client, docker_anlage, monkeypatch):  # noqa: F811
    from test_oberflaeche import _anmelden
    _anmelden(client)
    monkeypatch.delenv("RELAY_IMAGE")
    html = client.get("/aktualisierung").text
    assert 'id="umstieg"' in html and "RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay:beta" in html
    assert f"git checkout v{NEU} &amp;&amp; docker compose up -d --build" in html
    assert 'id="einspielen-btn"' not in html
    monkeypatch.setenv("RELAY_IMAGE", RELAY_TAG)
    html = client.get("/aktualisierung").text
    assert 'id="umstieg"' not in html and "Update-Dienst auf dem Host läuft nicht" in html
    assert "docker compose pull &amp;&amp; docker compose up -d" in html
    _herzschlag(docker_anlage)
    html = client.get("/aktualisierung").text
    assert 'id="einspielen-btn"' in html and f"Jetzt aktualisieren (v{NEU})" in html and 'id="docker-befehl"' not in html


def test_compose_nimmt_abbild_aus_env_und_reicht_es_durch():
    c = (WURZEL / "docker-compose.yml").read_text(encoding="utf-8")
    assert "image: ${RELAY_IMAGE:-exo-smtp-relay:latest}" in c
    assert "image: ${MTA_IMAGE:-exo-smtp-relay-mta:latest}" in c
    assert "RELAY_IMAGE: ${RELAY_IMAGE:-}" in c, "der Container erkennt daran die Installationsart"
    assert "ARG RELAY_ABBILD=selbstbau" in (WURZEL / "Dockerfile").read_text(encoding="utf-8")


# ── Wohin nimmt die Rücknahme zurück? Auf genau die Werte vor dem Lauf ───────

D_ALT_RELAY, D_ALT_MTA = "sha256:" + "c" * 64, "sha256:" + "d" * 64


def _umgebung_schreiben(host, relay: str, mta: str):
    (host["ordner"] / ".env").write_text(f"WEBUI_PASSWORD=geheim\nRELAY_IMAGE={relay}\nMTA_IMAGE={mta}\nLOG_LEVEL=INFO\n")


def test_ruecknahme_aus_dem_digest_geht_auf_denselben_digest_zurueck_nicht_auf_einen_tag(host):
    """Normalfall nach dem ersten Update per Knopf: Die Datei trägt Digests. Scheitert die neue Fassung, stehen danach
    wieder genau diese Digests dort — kein beweglicher Tag, den ein späteres `compose pull` auf die kaputte Fassung
    schieben könnte."""
    alt_relay = f"ghcr.io/azitc-ac/exo-smtp-relay@{D_ALT_RELAY}"
    alt_mta = f"ghcr.io/azitc-ac/exo-smtp-relay-mta@{D_ALT_MTA}"
    _umgebung_schreiben(host, alt_relay, alt_mta)
    (host["fake"] / "start_fehler").touch()
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and st["rolled_back"] is True, st
    env = host["env"]()
    assert f"RELAY_IMAGE={alt_relay}\n" in env and f"MTA_IMAGE={alt_mta}\n" in env
    assert ":beta" not in env and ":stable" not in env
    assert "WEBUI_PASSWORD=geheim" in env and "LOG_LEVEL=INFO" in env


def test_ruecknahme_aus_dem_tag_geht_auf_denselben_tag_zurueck_bekannte_grenze(host):
    """Erstes Update einer Installation, die per Kanal-Tag lief: Zurück gilt der Tag, mit dem sie lief. Erst nach einem
    gelungenen Update steht ein Digest in der Datei."""
    (host["fake"] / "start_fehler").touch()
    st, _ = host["lauf"](AUFTRAG)
    assert st["rolled_back"] is True
    assert f"RELAY_IMAGE={RELAY_TAG}\n" in host["env"]()


def test_erstes_update_pinnt_die_ruecknahme_auf_den_digest_des_laufenden_abbilds(host):
    """Läuft das Abbild über den Tag, zeigt der Tag nach dem Update woanders hin: Die Rücknahme muss auf
    den Digest zurück, der lief, nicht auf den beweglichen Tag."""
    d_alt_relay, d_alt_mta = "sha256:" + "1" * 64, "sha256:" + "2" * 64
    (host["fake"] / "repodigests").write_text(
        f"ghcr.io/azitc-ac/exo-smtp-relay@{d_alt_relay}\nghcr.io/azitc-ac/exo-smtp-relay-mta@{d_alt_mta}\n")
    (host["fake"] / "start_fehler").touch()
    st, _ = host["lauf"](AUFTRAG)
    assert st["state"] == "error" and st["rolled_back"] is True, st
    env = host["env"]()
    assert f"RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay@{d_alt_relay}" in env, env
    assert f"MTA_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay-mta@{d_alt_mta}" in env, env
    assert RELAY_TAG not in env and MTA_TAG not in env
    assert f"RELAY_IMAGE=ghcr.io/azitc-ac/exo-smtp-relay@{d_alt_relay}" in \
        (host["ordner"] / ".update-vorher").read_text()


def test_ohne_bekannten_digest_bleibt_die_ruecknahme_beim_tag(host):
    """Ein lokal gebautes oder nie gezogenes Abbild hat keinen Digest: dann wie bisher der Tag."""
    (host["fake"] / "start_fehler").touch()
    st, _ = host["lauf"](AUFTRAG)
    assert st["rolled_back"] is True
    assert f"RELAY_IMAGE={RELAY_TAG}" in host["env"]()
