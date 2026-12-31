"""Automatische Sicherung: Verschlüsselung, Aufräumen, Zeitplan, Ziele. Netz nachgebaut, echte Läufe gibt es extra."""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import sicherung as s
import sicherung_ziele as z

UTC = timezone.utc
JETZT = datetime.now(UTC).replace(month=1, day=15, hour=3, minute=0, second=0, microsecond=0)   # mitten im Winter und im Monat
KENNWORT = "ein langes Kennwort"


def _name(t, geraet="hub"):
    return f"sicherung-{geraet}-{t:%Y%m%d-%H%M%S}.sicherung"


@pytest.fixture
def app(tmp_path, monkeypatch):
    daten, frei = tmp_path / "daten", tmp_path / "ziel"
    daten.mkdir(), frei.mkdir()
    zustand = {"ziel": "ordner", "ordner": str(frei), "geraet": "hub", "uhrzeit": "02:30", "kennwort": KENNWORT}

    def erstellen():
        p = daten / "klar.zip"
        p.write_bytes(b"geheimer Inhalt " * 1000)
        return p
    a = s.Anwendung("Test", daten, daten, erstellen, lambda: json.loads(json.dumps(zustand)), lambda neu: (zustand.clear(), zustand.update(neu)))
    # Im Test liegt alles auf einer Platte; die Prüfung darauf hat ihren eigenen Test.
    monkeypatch.setattr(z.Ordner, "pruefen", lambda self: self.ordner.mkdir(exist_ok=True))
    return a


# ── Verschlüsselung ──

def test_hin_und_zurueck_und_nichts_lesbares_dazwischen(tmp_path):
    klar, geheim, zurueck = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    klar.write_bytes(b"x" * (3 << 20) + b"ende")
    s.verschluesseln(klar, geheim, KENNWORT)
    assert b"xxxx" not in geheim.read_bytes()
    assert os.name == "nt" or geheim.stat().st_mode & 0o777 == 0o600   # Windows kennt keine Rechte 600
    s.entschluesseln(geheim, zurueck, KENNWORT)
    assert zurueck.read_bytes() == klar.read_bytes()


@pytest.mark.parametrize("stelle", [0, 20, 40, 200, -1])
def test_veraendert_abgeschnitten_oder_falsches_kennwort_ergibt_keine_datei(tmp_path, stelle):
    klar, geheim, zurueck = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    klar.write_bytes(b"inhalt" * 500)
    s.verschluesseln(klar, geheim, KENNWORT)
    gut = geheim.read_bytes()
    schlecht = bytearray(gut); schlecht[stelle] ^= 1
    for daten, wort in ((bytes(schlecht), KENNWORT), (gut[:-1], KENNWORT), (gut, "falsch falsch falsch")):
        geheim.write_bytes(daten)
        with pytest.raises(s.SicherungFehler):
            s.entschluesseln(geheim, zurueck, wort)
        assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "b"]


# ── Aufräumen ──

def test_dreissig_tage_und_zwoelf_monate_bleiben():
    alle = [_name(JETZT - timedelta(days=t, hours=h)) for t in range(500) for h in (0, 5)]
    weg = set(s.zu_loeschen(alle, "hub", JETZT))
    bleibt = [n for n in alle if n not in weg]
    tage = {s._zeit_aus(n, "hub").date() for n in bleibt if JETZT - s._zeit_aus(n, "hub") < timedelta(days=30)}
    monate = {(t.year, t.month) for n in bleibt if (t := s._zeit_aus(n, "hub"))}
    assert len(tage) >= 30 and len(monate) == 12 and len(bleibt) <= 30 + 12 + 1
    assert _name(JETZT) in bleibt


def test_fremde_dateien_und_andere_geraete_bleiben_unberuehrt():
    alt = JETZT - timedelta(days=900)
    fremd = ["Urlaub.jpg", _name(alt, "gateway"), _name(alt) + ".bak", "sicherung-hub-20229999-000000.sicherung"]
    assert s.zu_loeschen([*fremd, _name(alt), _name(JETZT)], "hub", JETZT) == [_name(alt)]


def test_die_letzte_sicherung_bleibt_auch_wenn_sie_uralt_ist():
    alt = [_name(JETZT - timedelta(days=t)) for t in (800, 900)]
    assert s.zu_loeschen(alt, "hub", JETZT) == [alt[1]]


# ── Zeitplan ──

@pytest.mark.parametrize("ort, letzte, erwartet", [
    ("2027-01-15T02:29", "2027-01-14T02:31", False), ("2027-01-15T02:31", "2027-01-14T02:31", True),
    ("2027-01-15T02:31", "2027-01-15T02:30", False), ("2027-01-15T00:10", "2027-01-13T02:31", True),      # gestern ausgefallen
    ("2027-07-15T02:31", "2027-07-14T02:31", True), ("2027-01-15T14:00", None, True)])
def test_faellig_einmal_am_tag_nach_ortszeit(ort, letzte, erwartet):
    from zoneinfo import ZoneInfo
    def u(t): return datetime.fromisoformat(t).replace(tzinfo=ZoneInfo("Europe/Berlin")).astimezone(UTC)
    d = {"ein": True, "uhrzeit": "02:30", "letzte": {"zeit": u(letzte).isoformat()} if letzte else {}}
    assert s.faellig(d, u(ort), "Europe/Berlin") is erwartet
    assert s.faellig({**d, "ein": False}, u(ort), "Europe/Berlin") is False


def test_nach_einem_fehler_stuendlich_und_nicht_endlos(app, monkeypatch):
    app.speichern({**app.laden(), "ein": True})
    versuche = []
    monkeypatch.setattr(z.Ordner, "hochladen", lambda *a: versuche.append(1) or (_ for _ in ()).throw(z.Zielfehler("voll")))
    for minute in range(0, 22 * 60, 15):
        s.lauf(app, JETZT + timedelta(minutes=minute))
    assert len(versuche) == s.VERSUCHE_JE_TAG
    s.lauf(app, JETZT + timedelta(days=1))
    assert len(versuche) == s.VERSUCHE_JE_TAG + 1, "am nächsten Tag geht es weiter"
    assert s.stand(app, JETZT)["fehler"]["text"] == "voll"


# ── Ein Lauf ──

def test_einschalten_heisst_erst_sichern(app, monkeypatch):
    assert s.einschalten(app, {})["ein"] is True
    (datei,) = [f for f in (app.daten.parent / "ziel" / "hub").iterdir()]
    assert b"geheimer Inhalt" not in datei.read_bytes()
    assert list(app.daten.iterdir()) == [], "weder die offene noch die verschlüsselte Fassung bleibt liegen"
    app.speichern({**app.laden(), "ein": False})
    monkeypatch.setattr(z.Ordner, "hochladen", lambda *a: (_ for _ in ()).throw(z.Zielfehler("voll")))
    with pytest.raises(z.Zielfehler):
        s.einschalten(app, {})
    assert app.laden()["ein"] is False and list(app.daten.iterdir()) == []


@pytest.mark.parametrize("neu", [{"kennwort": "kurz"}, {"uhrzeit": "25:00"}, {"ziel": ""}, {"geraet": "../weg"}])
def test_einschalten_lehnt_unbrauchbares_ab(app, neu):
    with pytest.raises(s.SicherungFehler):
        s.einschalten(app, neu)
    assert not app.laden().get("ein")


def test_misslungene_aenderung_laesst_die_laufende_sicherung_an(app, monkeypatch):
    s.einschalten(app, {})
    vorher = app.laden()
    gut = z.Ordner.hochladen
    monkeypatch.setattr(z.Ordner, "hochladen", lambda *a: (_ for _ in ()).throw(z.Zielfehler("voll")))
    with pytest.raises(z.Zielfehler):
        s.einschalten(app, {"kennwort": "ein ganz anderes Kennwort", "uhrzeit": "05:00"})
    nachher = app.laden()
    assert nachher["ein"] is True and nachher["kennwort"] == KENNWORT and nachher["uhrzeit"] == vorher["uhrzeit"]
    monkeypatch.setattr(z.Ordner, "hochladen", gut)
    neu = app.daten.parent / "ziel2"; neu.mkdir()
    s.einschalten(app, {"ordner": str(neu)})
    assert s.stand(app, JETZT)["verschwunden"] == {}, "ein neues Ziel ist leer, dort ist nichts verschwunden"


def test_scheitert_der_lauf_wird_nichts_aufgeraeumt(app, monkeypatch):
    s.sichern(app, JETZT - timedelta(days=800)); s.sichern(app, JETZT - timedelta(days=700))
    ordner = app.daten.parent / "ziel" / "hub"
    vorher = sorted(f.name for f in ordner.iterdir())
    monkeypatch.setattr(z.Ordner, "hochladen", lambda *a: (_ for _ in ()).throw(z.Zielfehler("voll")))
    with pytest.raises(z.Zielfehler):
        s.sichern(app, JETZT)
    assert sorted(f.name for f in ordner.iterdir()) == vorher


def test_verschwundene_sicherung_faellt_auf_selbst_aufgeraeumte_nicht(app):
    s.sichern(app, JETZT - timedelta(days=800)); s.sichern(app, JETZT - timedelta(days=1)); s.sichern(app, JETZT)
    assert s.stand(app, JETZT)["verschwunden"] == {}, "die uralte hat der Lauf selbst gelöscht"
    (app.daten.parent / "ziel" / "hub" / _name(JETZT - timedelta(days=1))).unlink()
    s.sichern(app, JETZT + timedelta(days=1))
    assert s.stand(app, JETZT)["verschwunden"]["namen"] == [_name(JETZT - timedelta(days=1))]


def test_stand_verraet_weder_kennwort_noch_zugang(app):
    app.speichern({**app.laden(), "zugang": "dauer-geheim", "ein": True})
    text = json.dumps(s.stand(app, JETZT))
    assert KENNWORT not in text and "dauer-geheim" not in text and s.stand(app, JETZT)["lage"] == "ueberfaellig"


def test_probe_mit_eingetipptem_kennwort(app):
    s.sichern(app, JETZT)
    gesehen = []
    assert s.probe(app, KENNWORT, lambda p: gesehen.append(p.read_bytes()) or [])["name"] == _name(JETZT)
    assert gesehen[0].startswith(b"geheimer Inhalt")
    for wort, maengel in (("falsch falsch falsch", []), (KENNWORT, ["Kundendatei fehlt."])):
        with pytest.raises(s.SicherungFehler):
            s.probe(app, wort, lambda p, m=maengel: m)
    assert list(app.daten.iterdir()) == []


# ── Ziele ──

def test_ordner_auf_derselben_platte_und_fehlender_ordner_werden_abgelehnt(tmp_path):
    with pytest.raises(z.Zielfehler, match="derselben Platte"):
        z.Ordner(str(tmp_path), "hub", tmp_path).pruefen()
    with pytest.raises(z.Zielfehler, match="gibt es nicht"):
        z.Ordner(str(tmp_path / "fehlt"), "hub", tmp_path).pruefen()


def test_code_aus_adresse_oder_direkt():
    assert z.code_aus("  abc-1 ") == "abc-1"
    assert z.code_aus("https://login.microsoftonline.com/common/oauth2/nativeclient?code=M.C5%2Bx&session_state=1") == "M.C5+x"
    assert z.code_aus("https://exogateway.zarenko.net/verbunden#code=M.C5%2Bx&session_state=1") == "M.C5+x"
    adresse, _ = z.anmeldung_beginnen("onedrive")
    assert "response_mode=fragment" in adresse and "nativeclient" not in adresse, "der Code erreicht keinen Server"
    with pytest.raises(z.Zielfehler):
        z.code_aus("https://login.microsoftonline.com/common/oauth2/nativeclient?error=access_denied")


def test_anmeldung_traegt_nur_die_ableitung_nie_den_pruefwert():
    for art in z.ANBIETER:
        adresse, pruefwert = z.anmeldung_beginnen(art)
        assert pruefwert not in adresse and "S256" in adresse and "secret" not in adresse and 43 <= len(pruefwert) <= 128


@pytest.fixture
def netz(monkeypatch):
    """Dropbox und OneDrive im Kleinen, samt Störungen: `fehler` ist eine Liste von Statuscodes, die zuerst kommen."""
    w = {"dateien": {}, "sitzung": b"", "fehler": [], "rufe": [], "drehen": True, "n": 0, "verfaelschen": False}
    monkeypatch.setattr(z.time, "sleep", lambda t: None)

    def antwort(request):
        url, kopf = str(request.url), request.headers
        w["rufe"].append((request.method, url))
        if url.startswith(tuple(a["token"] for a in z.ANBIETER.values())):
            w["n"] += 1
            return httpx.Response(200, json={"access_token": f"kurz{w['n']}", "expires_in": 3600, "refresh_token": f"dauer{w['n']}" if w["drehen"] else None})
        if w["fehler"]:
            return httpx.Response(w["fehler"].pop(0), headers={"Retry-After": "1"}, text="x")
        if "hochladen.example" in url:
            assert "authorization" not in kopf, "Microsoft lehnt die Anmeldung an dieser Adresse ab"
            ab, bis = kopf["Content-Range"].split(" ")[1].split("/")[0].split("-")
            assert int(ab) == len(w["sitzung"]) and int(bis) - int(ab) + 1 == len(request.content)
            w["sitzung"] += request.content
            fertig = len(w["sitzung"]) == int(kopf["Content-Range"].split("/")[1])
            if fertig:
                w["dateien"][w["name"]] = w["sitzung"]
            return httpx.Response(201 if fertig else 202, json={"size": len(w["sitzung"])} if fertig else {})
        assert kopf["authorization"].startswith("Bearer kurz")
        arg = json.loads(kopf.get("dropbox-api-arg") or "{}")
        if url.endswith("/start"):
            w["sitzung"] = b""; return httpx.Response(200, json={"session_id": "s"})
        if url.endswith("/append_v2"):
            assert arg["cursor"]["offset"] == len(w["sitzung"]); w["sitzung"] += request.content; return httpx.Response(200, json=None)
        if url.endswith("/finish"):
            assert arg["cursor"]["offset"] == len(w["sitzung"])
            w["dateien"][arg["commit"]["path"].rsplit("/", 1)[1]] = w["sitzung"]
            h = hashlib.sha256(b"".join(hashlib.sha256(w["sitzung"][i:i + 4194304]).digest() for i in range(0, len(w["sitzung"]), 4194304))).hexdigest()
            return httpx.Response(200, json={"content_hash": "falsch" if w["verfaelschen"] else h})
        if url.endswith("/get_space_usage"):
            return httpx.Response(200, json={"used": 0, "allocation": {"allocated": w.get("platz", 10**9)}})
        if url.endswith("/list_folder"):
            return httpx.Response(200, json={"entries": [{".tag": "file", "name": n, "size": len(b)} for n, b in w["dateien"].items()], "has_more": False})
        if url.endswith("/download"):
            return httpx.Response(200, content=w["dateien"][arg["path"].rsplit("/", 1)[1]])
        if url.endswith("/delete_v2"):
            w["dateien"].pop(json.loads(request.content)["path"].rsplit("/", 1)[1]); return httpx.Response(200, json={})
        if url.endswith("/createUploadSession"):
            w["sitzung"], w["name"] = b"", url.split(":/hub/")[1].split(":")[0]
            return httpx.Response(200, json={"uploadUrl": "https://hochladen.example/1"})
        if "/children" in url:
            return httpx.Response(200, json={"value": [{"name": n, "size": len(b), "file": {}} for n, b in w["dateien"].items()] + [{"name": "ordner"}]})
        if url.endswith("/content"):
            b = w["dateien"][url.split(":/hub/")[1].split(":")[0]]
            return httpx.Response(200, content=b[:-1] + b"?" if w["verfaelschen"] else b)
        if request.method == "DELETE":
            w["dateien"].pop(url.split(":/hub/")[1]); return httpx.Response(204)
        return httpx.Response(200, json={})
    client = httpx.Client(transport=httpx.MockTransport(antwort))
    pruefer = object()                                     # jeder Ruf nimmt die Prüfung der Anwendung, keiner geht daran vorbei
    monkeypatch.setattr(z, "tls_pruefung", lambda: pruefer)

    def mit_pruefung(ruf):
        def f(*a, verify=None, **k):
            assert verify is pruefer
            return ruf(*a, **k)
        return f
    monkeypatch.setattr(z.httpx, "request", mit_pruefung(client.request))
    monkeypatch.setattr(z.httpx, "post", mit_pruefung(client.post))
    monkeypatch.setattr(z.httpx, "stream", mit_pruefung(client.stream))
    return w


@pytest.mark.parametrize("klasse", [z.Dropbox, z.OneDrive])
def test_online_ziele_vollstaendig(netz, tmp_path, klasse, monkeypatch):
    monkeypatch.setattr(z, "STUECK", 1 << 20)
    datei, zurueck, gemerkt = tmp_path / "a", tmp_path / "b", []
    datei.write_bytes(bytes(range(256)) * 20000)                      # gut fünf Stücke
    ziel = klasse("dauer0", "hub", gemerkt.append)
    netz["fehler"] = [503, 429]
    ziel.hochladen(datei, "x.sicherung")
    assert ziel.liste() == {"x.sicherung": datei.stat().st_size}
    ziel.holen("x.sicherung", zurueck)
    assert zurueck.read_bytes() == datei.read_bytes()
    ziel.loeschen("x.sicherung")
    assert netz["dateien"] == {} and gemerkt == ["dauer1"], "der neue Dauerzugang wird gemerkt, der alte gilt womöglich nicht mehr"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "b"]


@pytest.mark.parametrize("klasse", [z.Dropbox, z.OneDrive])
def test_kommt_etwas_anderes_an_gilt_die_sicherung_nicht(netz, tmp_path, klasse):
    datei = tmp_path / "a"
    datei.write_bytes(b"inhalt" * 100)
    netz["verfaelschen"] = True
    with pytest.raises(z.Zielfehler, match="nicht unversehrt"):
        klasse("dauer0", "hub").hochladen(datei, "x.sicherung")


def test_dropbox_ohne_platz_laedt_gar_nicht_erst(netz, tmp_path):
    datei = tmp_path / "a"
    datei.write_bytes(b"x" * 1000)
    netz["platz"] = 999
    with pytest.raises(z.Zielfehler, match="frei"):
        z.Dropbox("dauer0", "hub").hochladen(datei, "x")
    assert not any("upload_session" in u for _, u in netz["rufe"])


def test_ablehnung_steht_mit_grund_im_protokoll_aber_ohne_code(monkeypatch, caplog):
    monkeypatch.setattr(z.httpx, "post", lambda *a, **k: httpx.Response(400, json={
        "error": "invalid_grant", "error_description": "AADSTS70008: abgelaufen.\r\nTrace ID: x"}))
    with pytest.raises(z.Zielfehler):
        z.anmeldung_abschliessen("onedrive", "geheimer-code", "geheimer-pruefwert")
    assert "invalid_grant: AADSTS70008: abgelaufen." in caplog.text and "Trace" not in caplog.text and "geheimer" not in caplog.text


def test_zugang_weg_heisst_neu_verbinden(monkeypatch):
    monkeypatch.setattr(z.httpx, "post", lambda *a, **k: httpx.Response(400, json={"error": "invalid_grant"}))
    with pytest.raises(z.Zielfehler) as e:
        z.OneDrive("alt", "hub").pruefen()
    assert e.value.neu_verbinden and "Verbinde das Ziel neu" in str(e.value)
    monkeypatch.setattr(z.httpx, "post", lambda *a, **k: httpx.Response(503))
    with pytest.raises(z.Zielfehler) as e:
        z.OneDrive("alt", "hub").pruefen()
    assert not e.value.neu_verbinden, "eine Störung beim Anbieter ist kein verlorener Zugang"


def test_abspeichern_ohne_fchmod_wie_unter_windows(tmp_path, monkeypatch):
    """Windows hat kein os.fchmod. Das Holen vom Online-Ziel darf daran nicht scheitern."""
    monkeypatch.delattr(z.os, "fchmod", raising=False)
    ziel = tmp_path / "geholt"
    z._abspeichern(None, httpx.Response(200, content=b"inhalt"), ziel)
    assert ziel.read_bytes() == b"inhalt"
