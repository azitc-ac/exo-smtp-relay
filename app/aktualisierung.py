"""Aktualisierung aus fertigen Releases — Prüfen, Herunterladen, Auftrag.

Es kommen FERTIGE, signierte Release-Pakete von GitHub. Der Webprozess

  1. fragt die GitHub-Releases-API nach der jüngsten Fassung des gewählten
     Kanals (`pruefen`, von Hand oder im Zeitplaner),
  2. lädt beim Einspielen Paket, SHA256SUMS und SHA256SUMS.sig nach
     `data/update/`, prüft Signatur und Prüfsumme (`update_paket`) und schreibt
     erst DANN den Auftrag (`einspielen`),
  3. tauscht SELBST NICHTS aus. Das macht `update_tausch.py` mit den nötigen
     Rechten (Windows: Dienst-Wrapper; Linux: eigene systemd-Unit) und prüft
     dabei ein zweites Mal.

KANÄLE (es gibt nur Releases): `stable` nimmt nur Releases ohne Suffix, `beta` zusätzlich
Vorabfassungen mit `-beta[.N]` — jeweils die höchste Versionsnummer.

Docker tauscht sich nicht selbst aus. Mit dem Update-Dienst auf dem Host (linux/docker-update/)
legt der Knopf einen Auftrag in data/ ab (update_auftrag); der Dienst holt das Abbild nach dem
signierten Digest (docker_bild) und nimmt zurück, wenn es nicht gesund hochkommt. Ohne Dienst bzw.
im Selbstbau zeigt die Seite den passenden Befehl.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import config
import update_auftrag
import update_paket
import tls_vertrauen
import update_tausch

log = logging.getLogger(__name__)

REPO = "azitc-ac/exo-smtp-relay"
API_RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
IMAGE = f"ghcr.io/{REPO}"
KANAELE = ("stable", "beta")
INTERVALLE_H = (0, 6, 24, 168)          # 0 = keine planmässige Prüfung
MAX_DOWNLOAD = 200 * 1024 * 1024        # Offline-Paket: Python, Modul, Wheels
BETRIEBSARTEN = ("docker", "windows", "systemd", "manuell")

# Dienst neu starten, je Betriebsart — EINE Quelle für Oberfläche und Backup-README, damit
# keine Betriebsart fehlt. „manuell“: kein Dienst, kein Befehl.
NEUSTART_BEFEHL = {
    "windows": "Restart-Service ExoSmtpRelay",
    "systemd": "sudo systemctl restart exo-smtp-relay",
    "docker": "docker compose restart",
}
SYSTEMD_TAUSCHER = "exo-smtp-relay-update.path"
# Die Betriebsart „Linux (systemd)“ läuft aus: Wer sie betreibt, bekommt auf jeder Seite einen Hinweis auf
# den Umstieg auf Docker. Die Anleitung bleibt dauerhaft in der README.
UMSTIEG_SYSTEMD_ANKER = "https://github.com/azitc-ac/exo-smtp-relay#umstieg-von-systemd-auf-docker"


def systemd_auslauf() -> str:
    """Die Adresse der Umstiegsanleitung, wenn dieses Relay unter systemd läuft; sonst leer."""
    return UMSTIEG_SYSTEMD_ANKER if betriebsart() == "systemd" else ""


def _daten() -> Path:
    return Path(config.DATA_DIR)


def _bereich() -> Path:
    return update_tausch.bereich(_daten())


def _stand_pfad() -> Path:
    return _bereich() / "stand.json"


# ── HTTP (in Tests ersetzt) ──────────────────────────────────────────────────

def _laden(url: str, accept: str = "application/vnd.github+json",
           max_bytes: int = 2 * 1024 * 1024) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"EXO-SMTP-Relay/{config.VERSION}",
                                               "Accept": accept})
    # Nur https-Adressen aus der GitHub-API bzw. API_RELEASES.
    # Kontext mit Systemspeicher UND certifi — frisches Windows kennt die
    # GitHub-Wurzel sonst evtl. noch nicht (tls_vertrauen).
    ctx = tls_vertrauen.client_kontext()
    with urllib.request.urlopen(req, timeout=30, context=ctx) as r:     # nosec B310
        daten = r.read(max_bytes + 1)
    if len(daten) > max_bytes:
        raise ValueError(f"Antwort grösser als {max_bytes // (1024 * 1024)} MB")
    return daten


# ── Betriebsart ──────────────────────────────────────────────────────────────

def betriebsart() -> str:
    """docker | windows | systemd | manuell.

    Ausdrücklich gesetzt von Dockerfile, windows/service.py und der systemd-
    Unit (RELAY_BETRIEBSART). Rückfall für ältere Installationen: /.dockerenv
    bzw. die INVOCATION_ID, die systemd jedem Dienst mitgibt."""
    art = (os.environ.get("RELAY_BETRIEBSART") or "").strip().lower()
    if art in BETRIEBSARTEN:
        return art
    if Path("/.dockerenv").exists():
        return "docker"
    if sys.platform != "win32" and os.environ.get("INVOCATION_ID"):
        return "systemd"
    return "manuell"


# ── Docker: Installationsart ─────────────────────────────────────────────────
# ghcr       fertiges Abbild, RELAY_IMAGE in der .env nennt es → Knopf (mit Host-Dienst)
# ghcr-alt   fertiges Abbild, aber direkt in docker-compose.yml eingetragen (älterer Weg der
#            README) — RELAY_IMAGE fehlt, der Dienst könnte den Digest nicht setzen
# selbstbau  aus dem Quellcode gebaut (build: .) — einmaliger Umstieg auf ghcr, siehe README
INSTALLATIONSARTEN = ("ghcr", "ghcr-alt", "selbstbau")
UMSTIEG_ANKER = "https://github.com/azitc-ac/exo-smtp-relay#umstieg-vom-selbstbau-auf-das-fertige-abbild"
DOCKER_DIENST = "exo-smtp-relay-docker-update.service"


def installationsart() -> str:
    bild = (os.environ.get("RELAY_IMAGE") or "").strip()
    if bild.startswith(update_paket.ABBILD_RELAY + ":") or bild.startswith(update_paket.ABBILD_RELAY + "@"):
        return "ghcr"
    if (os.environ.get("RELAY_ABBILD") or "").strip() == "ghcr":
        return "ghcr-alt"
    return "selbstbau"


def docker_befehl(art: str, version: str = "") -> str:
    """Von Hand aktualisieren — je Installationsart der Befehl, der dort wirklich wirkt."""
    if art == "selbstbau":
        return (f"git fetch --tags && git checkout v{version or '<version>'} && "
                "docker compose up -d --build")
    return "docker compose pull && docker compose up -d"


def _docker_bereit() -> tuple[bool, str]:
    art = installationsart()
    if art == "selbstbau":
        return False, ("Selbst gebaut (build: .) — der Knopf braucht das fertige Abbild von ghcr.io. "
                       "Einmal umsteigen (README → Docker → „Umstieg vom Selbstbau auf das fertige Abbild“); "
                       "data/ und docker-compose.override.yml bleiben.")
    if art == "ghcr-alt":
        return False, ("Das Abbild steht direkt in docker-compose.yml. Für den Knopf es stattdessen in der "
                       ".env nennen (RELAY_IMAGE und MTA_IMAGE, README → Docker), dann "
                       "docker compose up -d.")
    if not update_auftrag.herzschlag_frisch(_daten()):
        return False, (f"Der Update-Dienst auf dem Host läuft nicht ({DOCKER_DIENST}). Einrichten: "
                       "sudo linux/docker-update/install.sh im Ordner mit docker-compose.yml (README → Docker).")
    return True, ""


def tauscher_bereit(art: str | None = None) -> tuple[bool, str]:
    """Kann der Tausch auf DIESER Maschine laufen? (bereit, Hinweis)"""
    art = art or betriebsart()
    if art == "docker":
        return _docker_bereit()
    if art == "manuell":
        return False, ("Das Relay läuft weder als Windows-Dienst noch unter systemd — "
                       "das Paket bitte von Hand einspielen.")
    if art == "windows":
        w = update_tausch.json_lesen(_bereich() / "waechter.json")
        if int(w.get("protokoll") or 0) >= update_tausch.PROTOKOLL:
            return True, ""
        return False, ("Der Dienst-Wrapper ist älter als der Updater. Einmal "
                       "`windows\\install.ps1` aus dem neuen Paket ausführen — danach "
                       "geht es über diesen Knopf.")
    try:
        import subprocess
        r = subprocess.run(["systemctl", "is-enabled", SYSTEMD_TAUSCHER],
                           capture_output=True, text=True, timeout=10)
        if r.stdout.strip() == "enabled":
            return True, ""
    except Exception:                                         # noqa: BLE001
        pass
    return False, (f"{SYSTEMD_TAUSCHER} ist nicht eingerichtet — siehe Kopf von "
                   "linux/exo-smtp-relay-update.service.")


WURZEL = Path(__file__).resolve().parent.parent


def offline_installiert(wurzel: Path | None = None) -> bool:
    """Mit dem Offline-Paket installiert (install.ps1 legte offline/inhalt.json und
    offline/wheels/ an)? Dann holt der Updater das Offline-Paket — mit Wheels, ohne PyPI."""
    return update_tausch.offline_wheels(wurzel or WURZEL) is not None


def paket_art(art: str | None = None, wurzel: Path | None = None) -> str:
    """windows | windows-offline | linux. Eine offline installierte Windows-Instanz lädt das
    Offline-Paket: dessen Wheels installiert update_tausch.phase_pip ohne Index."""
    if (art or betriebsart()) != "windows":
        return "linux"
    return "windows-offline" if offline_installiert(wurzel) else "windows"


# ── Prüfen ───────────────────────────────────────────────────────────────────

def _jetzt() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def neuestes_release(releases: list, kanal: str) -> dict | None:
    """Höchste Version des Kanals. Entwürfe, fremde Tags und Releases, deren
    Kanal nicht zum Tag passt, zählen nicht."""
    beste, beste_k = None, None
    for rel in releases or []:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "")
        if not tag.startswith("v"):
            continue
        version = tag[1:]
        k, rk = update_paket.version_schluessel(version), update_paket.kanal_von(version)
        if k is None or (kanal == "stable" and (rk != "stable" or rel.get("prerelease"))):
            continue
        if beste_k is None or k > beste_k:
            beste, beste_k = rel, k
    return beste


def pruefen(kanal: str | None = None) -> dict:
    """Jüngste Fassung des Kanals erfragen und in data/update/stand.json merken."""
    import settings_store
    kanal = kanal or settings_store.get("UPDATE_KANAL") or "stable"
    if kanal not in KANAELE:
        return {"ok": False, "error": f"Unbekannter Kanal {kanal!r}"}
    aktuell = config.VERSION
    stand: dict = {"ok": True, "kanal": kanal, "aktuell": aktuell, "geprueft": _jetzt()}
    try:
        releases = json.loads(_laden(API_RELEASES))
        rel = neuestes_release(releases, kanal)
        if rel is None:
            stand.update(neueste=None, verfuegbar=False, hinweis="Noch kein Release in diesem Kanal.")
        else:
            neueste = rel["tag_name"][1:]
            k_neu, k_akt = (update_paket.version_schluessel(neueste),
                            update_paket.version_schluessel(aktuell))
            stand.update(
                neueste=neueste, url=rel.get("html_url", ""),
                veroeffentlicht=rel.get("published_at", ""),
                verfuegbar=bool(k_akt is None or k_neu > k_akt),
                assets={a["name"]: a["browser_download_url"] for a in rel.get("assets") or []
                        if a.get("name") and a.get("browser_download_url")})
    except urllib.error.HTTPError as exc:
        stand = {"ok": False, "kanal": kanal, "aktuell": aktuell, "geprueft": _jetzt(),
                 "error": f"GitHub: HTTP {exc.code} {exc.reason}"}
    except Exception as exc:                                  # noqa: BLE001
        stand = {"ok": False, "kanal": kanal, "aktuell": aktuell, "geprueft": _jetzt(),
                 "error": f"GitHub nicht erreichbar: {exc}"}
    try:
        update_tausch.json_schreiben(_stand_pfad(), stand)
    except OSError as exc:
        log.warning("Aktualisierung: Stand nicht gespeichert: %s", exc)
    if stand.get("verfuegbar"):
        log.info("Aktualisierung: %s verfügbar (Kanal %s, laufend %s)",
                 stand["neueste"], kanal, aktuell)
    return stand


def stand() -> dict:
    """Letztes Prüfergebnis — ohne Netz. Gilt nur, solange es zur laufenden
    Fassung und zum eingestellten Kanal gehört."""
    import settings_store
    s = update_tausch.json_lesen(_stand_pfad())
    if s.get("aktuell") != config.VERSION or s.get("kanal") != (settings_store.get("UPDATE_KANAL") or "stable"):
        return {}
    return s


def verfuegbare_version() -> str | None:
    """Für das Band: die neuere Version, sonst None."""
    s = stand()
    return s.get("neueste") if s.get("ok") and s.get("verfuegbar") else None


def planmaessig_pruefen() -> bool:
    """Aus dem stündlichen Zeitplaner. True, wenn geprüft wurde."""
    import settings_store
    stunden = int(settings_store.get("UPDATE_PRUEF_STUNDEN") or 0)
    if stunden <= 0:
        return False
    zuletzt = update_tausch.json_lesen(_stand_pfad())
    try:
        alt = datetime.strptime(zuletzt.get("geprueft", ""), "%Y-%m-%dT%H:%M:%SZ") \
            .replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - alt).total_seconds() < stunden * 3600 - 300 \
                and zuletzt.get("aktuell") == config.VERSION \
                and zuletzt.get("kanal") == settings_store.get("UPDATE_KANAL"):
            return False
    except ValueError:
        pass
    pruefen()
    return True


# ── Einspielen ───────────────────────────────────────────────────────────────

def _docker_status() -> dict:
    """Stand des Host-Dienstes in der Form, die die Seite für alle Betriebsarten liest
    (zustand: ruhe | wartet | laeuft | ok | fehler | zurueckgerollt)."""
    d = _daten()
    st = update_auftrag.status_lesen(d)
    state, log_text = st.get("state"), str(st.get("log") or "").strip()
    letzte = log_text.splitlines()[-1] if log_text else ""
    aus = {"zeit": st.get("finished") or st.get("started") or "", "von": st.get("version_before", ""),
           "nach": st.get("version_after") or st.get("target_version") or "", "log": log_text}
    if state == "running":
        if update_auftrag.haengt(d):
            return {**aus, "zustand": "fehler",
                    "text": "Der Update-Dienst gibt mitten im Lauf kein Lebenszeichen mehr — auf dem Host "
                            f"nachsehen: journalctl -u {DOCKER_DIENST}"}
        return {**aus, "zustand": "laeuft", "text": letzte or "läuft"}
    if (d / update_auftrag.TRIGGER).exists():
        return {**aus, "zustand": "wartet", "text": "Auftrag an den Update-Dienst übergeben"}
    if state == "success":
        return {**aus, "zustand": "ok", "text": letzte or "abgeschlossen"}
    if state == "error":
        return {**aus, "zustand": "zurueckgerollt" if st.get("rolled_back") else "fehler",
                "text": letzte or "fehlgeschlagen"}
    return {"zustand": "ruhe"}


def status() -> dict:
    if betriebsart() == "docker":
        return _docker_status()
    # Ein nicht geschriebener End-Status (status.json gesperrt) wird hier nachgetragen bzw. gilt
    # vorrangig. Unlesbar ist nicht „ruhe“.
    update_tausch.status_nachtragen(_daten())
    try:
        s = (update_tausch.json_lesen_streng(update_tausch.status_ausstehend_pfad(_daten()))
             or update_tausch.json_lesen_streng(update_tausch.status_pfad(_daten())) or {"zustand": "ruhe"})
    except update_tausch.JsonUnlesbar as exc:
        return {"zustand": "fehler", "text": f"Status der Aktualisierung unlesbar: {exc}"}
    return _neustart_unbestaetigt(s)


NEUSTART_FRIST_S = 300


def _neustart_unbestaetigt(s: dict) -> dict:
    """Ein angeforderter Wrapper-Neustart, den der neue Wrapper nach NEUSTART_FRIST_S nicht
    bestätigt hat, ist eine WARNUNG mit Befehl — nicht dauerhaft „Neustart …“."""
    n = update_tausch.json_lesen(_bereich() / update_tausch.WRAPPER_NEUSTART)
    if not n:
        return s
    try:
        alter = (datetime.now(timezone.utc) - datetime.strptime(n.get("zeit", ""), "%Y-%m-%dT%H:%M:%SZ")
                 .replace(tzinfo=timezone.utc)).total_seconds()
    except ValueError:
        alter = NEUSTART_FRIST_S + 1
    if alter <= NEUSTART_FRIST_S:
        return s
    return {**s, "text": f"{s.get('text', '')}; WARNUNG: Neustart des Dienst-Wrappers seit {int(alter // 60)} min "
                         "unbestätigt — von Hand: Restart-Service ExoSmtpRelay".lstrip("; ")}




NACHBEREITUNG_VERZOEGERUNG_S = 90     # nach dem Start; ein älterer Tauscher ist bis dahin fertig


def nachbereitung_anfordern() -> bool:
    """Beim ersten Start einer Fassung (main.py, verzögert): Hat ein ÄLTERER Updater getauscht, fehlen
    Units, data\\-Rechte und Wrapper-Neustart. Dann einen Auftrag „nachbereiten“ in den bestehenden
    Auftragsweg legen — ausgeführt mit dem NEUEN update_tausch.py (Wrapper bzw. systemd-Update-Service).
    Verzögert, damit ein laufender alter Tausch fertig ist (sonst läse er den Auftrag als „unvollständig“).
    True, wenn angefordert."""
    art = betriebsart()
    if art not in ("windows", "systemd"):
        return False
    if not update_tausch.nachbereitung_noetig(_daten(), config.VERSION):
        return False
    if update_tausch.auftrag_pfad(_daten()).exists() or not tauscher_bereit(art)[0]:
        return False
    update_tausch.json_schreiben(update_tausch.auftrag_pfad(_daten()), {
        "nachbereiten": True, "angefordert_von": f"Fassung {config.VERSION} (erster Start)",
        "zeit": _jetzt(), "protokoll": update_tausch.PROTOKOLL})
    log.info("Aktualisierung: Nachbereitung für %s angefordert (%s)", config.VERSION, art)
    return True


def ruecknahme_offen() -> bool:
    return update_tausch.ruecknahme_offen_pfad(_daten()).exists()


def einspielen(angefordert_von: str) -> dict:
    """Paket laden, prüfen, Auftrag schreiben. Tauscht selbst nichts aus."""
    art = betriebsart()
    bereit, hinweis = tauscher_bereit(art)
    if not bereit:
        return {"ok": False, "error": hinweis}
    if not update_paket.RELEASE_SCHLUESSEL:
        return {"ok": False, "error": "Kein Prüfschlüssel eingebaut — Einspielen gesperrt."}
    if art == "docker":
        return _docker_einspielen(angefordert_von)
    if status().get("zustand") in ("wartet", "laeuft") and update_tausch.auftrag_pfad(_daten()).exists():
        return {"ok": False, "error": "Eine Aktualisierung läuft bereits."}
    if ruecknahme_offen():
        # Bei offener Rücknahme beauftragt der Knopf das Nachholen, statt mit „Keine neuere Fassung
        # bekannt“ abzulehnen (409) — sonst bliebe unter systemd nur ein Befehl von Hand. Der Tauscher
        # macht nichts anderes, bis es gelang.
        update_tausch.status_setzen(_daten(), "wartet", "Rücknahme nachholen — an den Tauscher übergeben",
                                    angefordert_von=angefordert_von)
        update_tausch.json_schreiben(update_tausch.auftrag_pfad(_daten()), {
            "nachholen": True, "angefordert_von": angefordert_von, "zeit": _jetzt(),
            "protokoll": update_tausch.PROTOKOLL})
        log.warning("Rücknahme nachholen durch %s angefordert (%s)", angefordert_von, art)
        return {"ok": True, "nachholen": True}
    s = stand()
    if not (s.get("ok") and s.get("verfuegbar") and s.get("neueste")):
        return {"ok": False, "error": "Keine neuere Fassung bekannt — bitte zuerst prüfen."}
    version = s["neueste"]
    paket = update_paket.paket_name(version, paket_art(art))
    assets = s.get("assets") or {}
    fehlend = [n for n in (paket, update_paket.SUMMEN, update_paket.SIGNATUR) if n not in assets]
    if fehlend:
        return {"ok": False, "error": "Im Release fehlt: " + ", ".join(fehlend)
                + (" — ohne Signatur wird nichts eingespielt." if update_paket.SIGNATUR in fehlend else "")}

    b = _bereich()
    b.mkdir(parents=True, exist_ok=True)
    geladen = []
    try:
        for name, grenze in ((update_paket.SUMMEN, 64 * 1024), (update_paket.SIGNATUR, 4096),
                             (paket, MAX_DOWNLOAD)):
            inhalt = _laden(assets[name], accept="application/octet-stream", max_bytes=grenze)
            (b / name).write_bytes(inhalt)
            geladen.append(b / name)
        update_paket.paket_pruefen(b / paket, (b / update_paket.SUMMEN).read_bytes(),
                                   (b / update_paket.SIGNATUR).read_bytes())
    except update_paket.PaketFehler as exc:
        for p in geladen:
            p.unlink(missing_ok=True)
        log.error("Aktualisierung auf %s abgelehnt: %s", version, exc)
        update_tausch.status_setzen(_daten(), "fehler", f"Abgelehnt: {exc}",
                                    von=config.VERSION, nach=version)
        return {"ok": False, "error": str(exc)}
    except Exception as exc:                                  # noqa: BLE001
        for p in geladen:
            p.unlink(missing_ok=True)
        return {"ok": False, "error": f"Herunterladen fehlgeschlagen: {exc}"}

    update_tausch.status_setzen(_daten(), "wartet", "Auftrag an den Tauscher übergeben",
                                von=config.VERSION, nach=version,
                                angefordert_von=angefordert_von)
    update_tausch.json_schreiben(update_tausch.auftrag_pfad(_daten()), {
        "version": version, "paket": paket, "angefordert_von": angefordert_von,
        "zeit": _jetzt(), "protokoll": update_tausch.PROTOKOLL})
    log.warning("Aktualisierung auf %s durch %s angefordert (%s)", version, angefordert_von, art)
    return {"ok": True, "version": version}


def _docker_einspielen(angefordert_von: str) -> dict:
    """Auftrag an den Host-Dienst. Geprüft wird dort — im laufenden Container (docker_bild) —,
    hier nur, ob es eine neuere Fassung gibt. Ein Downgrade gibt es auf diesem Weg nie."""
    import settings_store
    s = stand()
    if not (s.get("ok") and s.get("verfuegbar") and s.get("neueste")):
        return {"ok": False, "error": "Keine neuere Fassung bekannt — bitte zuerst prüfen."}
    version = s["neueste"]
    if update_paket.BILDER not in (s.get("assets") or {}):
        return {"ok": False, "error": f"Im Release v{version} fehlt {update_paket.BILDER} — ohne signierte "
                                      "Abbild-Digests holt der Update-Dienst nichts."}
    try:
        update_auftrag.auftrag_schreiben(_daten(), angefordert_von=angefordert_von, aktuell=config.VERSION,
                                         kanal=settings_store.get("UPDATE_KANAL") or "stable",
                                         zielversion=version)
    except update_auftrag.AuftragAbgelehnt as exc:
        return {"ok": False, "error": str(exc)}
    log.warning("Aktualisierung auf %s durch %s angefordert (docker)", version, angefordert_von)
    return {"ok": True, "version": version}


def quittiert() -> str:
    """Fassung des zuletzt bestätigten Abschluss-Dialogs — nicht die Zeit des Stands, denn die wechselt
    nach dem Dialog noch, und der Dialog käme erneut.
    Solange ein erfolgreicher Vorgang nicht bestätigt ist, zeigt die Seite den Dialog auch nach
    einem Neuladen oder einem Wechsel der Adresse (Neustart mit neuem Zertifikat)."""
    return str(update_tausch.json_lesen(_bereich() / "quittiert.json").get("zeit") or "")


def quittieren(zeit: str) -> None:
    _bereich().mkdir(parents=True, exist_ok=True)
    update_tausch.json_schreiben(_bereich() / "quittiert.json", {"zeit": str(zeit or "")[:40]})


def _docker_zustand(kanal: str) -> dict:
    inst = installationsart()
    return {"installationsart": inst, "image": f"{IMAGE}:{kanal}", "mta_image": f"{update_paket.ABBILD_MTA}:{kanal}",
            "befehl": docker_befehl(inst, stand().get("neueste") or ""),
            "dienst": update_auftrag.herzschlag_frisch(_daten()), "umstieg": UMSTIEG_ANKER,
            "laufendes_bild": (os.environ.get("RELAY_IMAGE") or "").strip()}


def zustand() -> dict:
    """Alles für die Seite /aktualisierung."""
    import settings_store
    art = betriebsart()
    bereit, hinweis = tauscher_bereit(art)
    kanal = settings_store.get("UPDATE_KANAL") or "stable"
    return {"ok": True, "aktuell": config.VERSION, "betriebsart": art,
            "bereit": bereit, "hinweis": hinweis,
            "offline": art == "windows" and offline_installiert(),
            "ruecknahme_offen": ruecknahme_offen(),
            # Echter Name der angebotenen Fassung, kein Platzhalter.
            "paket": (update_paket.paket_name(stand().get("neueste") or "", paket_art(art))
                      if art != "docker" and stand().get("neueste") else ""),
            "schluessel": bool(update_paket.RELEASE_SCHLUESSEL),
            "kanal": kanal, "intervall": int(settings_store.get("UPDATE_PRUEF_STUNDEN") or 0),
            "stand": stand(), "status": status(), "quittiert": quittiert(),
            "docker": _docker_zustand(kanal) if art == "docker" else {},
            "umstieg": systemd_auslauf(),
            "zeit": time.time()}
