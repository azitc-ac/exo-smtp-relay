"""Jede Einstellung ist eingeordnet, und jede Einordnung hält, was sie zusagt.

Warum diese Prüfung: Unübersichtlichkeit entsteht nicht durch falschen Code,
sondern dadurch, dass niemand sehen kann, was es gibt — etwa Einstellungen, die
einen ganzen Zustellweg steuern, ohne dass Oberfläche, Erklärtexte oder
Changelog davon wissen.

Der Test hindert daran, dass so etwas UNBEMERKT hinzukommt. Er verlangt nicht,
dass alles bedienbar ist — er verlangt, dass jede Ausnahme benannt und gezählt
ist.
"""
import sys
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL / "app"))

import settings_store  # noqa: E402
from einstellungen_register import (  # noqa: E402
    GEHEIMNIS, NOTNAGEL, OFFEN, OPTION, REGISTER, STRUKTUR, ZUSTAND, nach_art,
)

VORLAGEN = WURZEL / "app" / "webui" / "templates"
_alle_vorlagen = "\n".join(p.read_text("utf-8") for p in VORLAGEN.glob("*.html"))

# Die Null ist der Sollzustand — wer eine Einstellung einführt, ohne sie bedienbar zu machen,
# soll das ausdrücklich als NOTNAGEL tun und begründen, nicht als OFFEN
# liegenlassen.
OFFENE_HOECHSTZAHL = 0


def test_jede_einstellung_ist_eingeordnet():
    fehlend = sorted(set(settings_store.DEFAULTS) - set(REGISTER))
    assert not fehlend, (
        f"Nicht eingeordnet: {fehlend}\n"
        "Jede neue Einstellung braucht einen Eintrag in "
        "app/einstellungen_register.py — mit art und, sofern OPTION, einem Ort."
    )


def test_kein_eintrag_ohne_einstellung():
    ueberzaehlig = sorted(set(REGISTER) - set(settings_store.DEFAULTS))
    assert not ueberzaehlig, (
        f"Eingetragen, aber nicht mehr vorhanden: {ueberzaehlig}\n"
        "Entfernte Einstellungen gehören aus dem Register heraus (und nach "
        "settings_store.OBSOLETE_KEYS)."
    )


@pytest.mark.parametrize("schluessel", nach_art(OPTION) + nach_art(STRUKTUR))
def test_bedienbares_hat_einen_ort(schluessel):
    ort = REGISTER[schluessel].ort
    assert ort, (
        f"{schluessel} ist als bedienbar eingetragen, hat aber keinen Ort.\n"
        "Entweder einen Ort eintragen, oder die Art auf NOTNAGEL ändern — dann "
        "aber mit Begründung."
    )


def _wird_gespeichert(schluessel: str, text: str) -> bool:
    """Der Schlüssel steht in der Vorlage an einer SPEICHERSTELLE, nicht nur in einer Anzeige: als
    Feld mit der Schlüssel-id, als Eintrag einer Speicherliste, in `data-wache`/`data-einstellung`
    oder im Speicher-Objekt."""
    import re
    k = re.escape(schluessel)
    muster = (rf"(?<![\w.]){k}\s*:", rf"['\"]{k}['\"]", rf'data-einstellung="{k}"',
              rf'data-wache(?:-label)?="[^"]*\b{k}\b', rf'\bid="{k}"')
    return any(re.search(m, text) for m in muster)


def test_ortspruefung_trennt_speichern_von_anzeigen():
    """Gegenprobe: Eine reine Anzeige ist kein Ort."""
    assert not _wird_gespeichert("EXO_PORT", "<span>{{ s.EXO_PORT }}</span>")
    assert _wird_gespeichert("EXO_PORT", "speichern('b', ['EXO_PORT'])")
    assert _wird_gespeichert("EXO_PORT", '<button data-wache="EXO_SMARTHOST,EXO_PORT">')
    assert _wird_gespeichert("LE_DOMAIN", '<input id="LE_DOMAIN">')


@pytest.mark.parametrize(
    "schluessel", nach_art(OPTION) + nach_art(STRUKTUR) + nach_art(GEHEIMNIS))
def test_der_ort_existiert(schluessel):
    """Ein Ort, den es nicht gibt, ist schlimmer als keiner — er beruhigt.

    Bei einer Vorlage genügt es NICHT, dass sie den Schlüssel erwähnt: Ein
    Erklärtext, der den eingestellten Wert anzeigt (`{{ s.EXO_PORT }}`), sieht
    für eine reine Textsuche wie eine Bedienung aus — ein Scheinort für eine
    Einstellung, die womöglich nirgends einstellbar ist. Verlangt wird deshalb, dass der Schlüssel dort auch
    GESPEICHERT wird — als Feld im Speicher-Objekt.
    """
    import re
    ort = REGISTER[schluessel].ort
    if not ort:
        return                      # bei GEHEIMNIS erlaubt, siehe eigener Test
    if ort.endswith(".html"):
        pfad = VORLAGEN / ort
        assert pfad.exists(), (
            f"{schluessel} verweist auf die Vorlage {ort}, die es nicht gibt.")
        assert _wird_gespeichert(schluessel, pfad.read_text("utf-8")), (
            f"{schluessel} verweist auf {ort}, wird dort aber nicht gespeichert.\n"
            "Angezeigt zu werden genügt nicht — gesucht wird eine Speicherstelle: Feld mit der "
            "Schlüssel-id, Eintrag einer Speicherliste, data-wache oder das Speicher-Objekt. Führt der "
            "Weg über einen eigenen Endpunkt, gehört dessen Pfad als Ort ins Register.")
    else:
        stamm = ort.split("{")[0].rstrip("/")
        assert stamm and stamm in _alle_vorlagen, (
            f"{schluessel} verweist auf den Endpunkt {ort}, den keine Vorlage "
            "aufruft. Dann ist die Einstellung nicht bedienbar.")


@pytest.mark.parametrize("schluessel", nach_art(NOTNAGEL) + nach_art(OFFEN))
def test_ausnahme_ist_begruendet(schluessel):
    grund = REGISTER[schluessel].grund
    assert len(grund) > 40, (
        f"{schluessel} ist als Ausnahme eingetragen, aber die Begründung fehlt "
        f"oder ist zu knapp ({len(grund)} Zeichen).\n"
        "Ohne Begründung ist es kein Notnagel, sondern ein Versehen, das "
        "niemand mehr einordnen kann."
    )


def test_zustand_wird_nicht_bedient():
    """Ein Zustand entsteht — wer ihn einstellbar macht, hat ihn falsch eingeordnet."""
    mit_ort = [s for s in nach_art(ZUSTAND) if REGISTER[s].ort]
    assert not mit_ort, (
        f"Als ZUSTAND eingetragen, aber mit Bedienort: {mit_ort}\n"
        "Wenn man es einstellen kann, ist es eine OPTION.")


def test_offene_zahl_steigt_nicht():
    offen = nach_art(OFFEN)
    assert len(offen) <= OFFENE_HOECHSTZAHL, (
        f"{len(offen)} offene Einstellungen, erlaubt sind {OFFENE_HOECHSTZAHL}:\n"
        + "\n".join(f"  - {s}" for s in offen) + "\n\n"
        "Eine neue Einstellung ohne Bedienung ist genau das, was dieses "
        "Register verhindern soll. Bedienbar machen, oder als NOTNAGEL "
        "eintragen und begründen.")
    if len(offen) < OFFENE_HOECHSTZAHL:
        pytest.fail(
            f"Erfreulich: nur noch {len(offen)} offen statt "
            f"{OFFENE_HOECHSTZAHL}. Bitte OFFENE_HOECHSTZAHL in dieser Datei "
            "auf den neuen Stand setzen, damit der Rückschritt gedeckelt bleibt.")


def _benutzte_schluessel() -> dict[str, list[str]]:
    """Jeder Schlüssel, den irgendwer liest oder speichert — samt Fundort.

    Gesucht wird die Code-FORM, nicht ein Name: der Zugriff im Python-Code,
    der Kontextzugriff in der Vorlage und der Schlüssel im Speicher-Objekt
    des JavaScript. Ein Schalter fällt sonst nur an einer der drei Stellen
    auf, und die anderen beiden sehen weiter gesund aus.
    """
    import re
    app = WURZEL / "app"
    funde: dict[str, list[str]] = {}

    for p in app.rglob("*.py"):
        if p.name == "settings_store.py":
            continue
        # Kommentarzeilen zählen nicht: Ein erklärender Kommentar über einen
        # entfernten Zugriff ist kein Zugriff.
        code = "\n".join(z for z in p.read_text("utf-8").splitlines()
                         if not z.lstrip().startswith("#"))
        # Führender Unterstrich zählt mit: Laufzeitzustand wie
        # `_ADDIN_VERFASSEN_STAND` stünde sonst außerhalb jeder Prüfung (ohne
        # Eintrag in INTERNAL_KEYS fiele er erst als Warnung beim Start auf).
        for m in re.finditer(
                r'settings_store\.(?:get|get_bool|update|force_update)\(\s*'
                r'[{"\']*(_?[A-Z][A-Z0-9_]{3,})["\']', code):
            funde.setdefault(m.group(1), []).append(str(p.relative_to(WURZEL)))
        # Schlüssel, die als Argument an `_manifest_version` gehen und dort
        # per force_update geschrieben werden.
        for m in re.finditer(r'_manifest_version\([^;]*?["\'](_[A-Z][A-Z0-9_]{3,})["\']', code, re.S):
            funde.setdefault(m.group(1), []).append(str(p.relative_to(WURZEL)))

    for p in (app / "webui" / "templates").glob("*.html"):
        text = p.read_text("utf-8")
        for m in re.finditer(r"\bs\.([A-Z][A-Z0-9_]{3,})\b", text):
            funde.setdefault(m.group(1), []).append(f"{p.name} (Vorlage)")
        for m in re.finditer(r"^\s{2,}([A-Z][A-Z0-9_]{3,}):\s", text, re.M):
            funde.setdefault(m.group(1), []).append(f"{p.name} (Speicher-Objekt)")

    return funde


def test_kein_schalter_ohne_vorgabe():
    """Was benutzt wird, muss in DEFAULTS stehen — sonst verwirft update() es still.

    `update()` nimmt nur an, was es kennt. Fehlt ein Schlüssel in DEFAULTS,
    lässt sich der Schalter bedienen, der Endpunkt meldet Erfolg, gespeichert
    wird nichts.

    Funktionstests fangen das nicht: Jeder prüft eine Funktion, keiner, ob das
    Bedienelement daneben denselben Schlüssel meint.
    """
    erlaubt = set(settings_store.DEFAULTS) | set(getattr(settings_store, "INTERNAL_KEYS", ()))
    unbekannt = {k: v for k, v in _benutzte_schluessel().items() if k not in erlaubt}
    assert not unbekannt, (
        "Diese Schlüssel werden benutzt, stehen aber nicht in DEFAULTS:\n"
        + "\n".join(f"  {k:<26} {', '.join(sorted(set(v))[:3])}"
                    for k, v in sorted(unbekannt.items()))
        + "\n\nsettings_store.update() verwirft sie stillschweigend — die "
          "Bedienung wirkt, tut aber nichts.\n"
        "Entweder in DEFAULTS aufnehmen (mit der Vorgabe, die die Lesestelle "
        "heute als Ersatz einsetzt, damit sich am Verhalten nichts ändert), "
        "oder — bei Laufzeitzustand — in INTERNAL_KEYS deklarieren.")


def test_geheimnisse_stimmen_mit_dem_speicher_ueberein():
    """SECRET_KEYS ist die eine Quelle — das Register darf nicht davon abweichen."""
    im_register = set(nach_art(GEHEIMNIS))
    im_speicher = set(settings_store.SECRET_KEYS)
    assert im_register == im_speicher, (
        f"Nur im Register: {sorted(im_register - im_speicher)}\n"
        f"Nur in SECRET_KEYS: {sorted(im_speicher - im_register)}\n"
        "Beide müssen übereinstimmen, sonst wird ein Geheimnis irgendwann "
        "angezeigt oder exportiert.")


def test_geheimnis_ohne_ort_ist_begruendet():
    """Ein Geheimnis, das über keinen Weg der Oberfläche gesetzt wird, braucht die Begründung dafür."""
    ohne = [s for s in nach_art(GEHEIMNIS) if not REGISTER[s].ort and len(REGISTER[s].grund) <= 40]
    assert not ohne, f"Geheimnis ohne Ort und ohne Begründung: {ohne}"


def test_feste_schluessel_sind_nicht_als_bedienbar_eingetragen():
    """settings_store.FIXED_KEYS lässt keine Änderung zu — im Register sind sie Notnagel oder Zustand."""
    bedienbar = [k for k in settings_store.FIXED_KEYS if REGISTER[k].art in (OPTION, STRUKTUR, GEHEIMNIS)]
    assert not bedienbar, f"Fest, aber als bedienbar eingetragen: {bedienbar}"


def test_ort_pruefung_schlaegt_bei_falscher_vorlage_an():
    """Gegenprobe: Ein Ort, in dem der Schlüssel nicht gespeichert wird, wird erkannt."""
    text = (VORLAGEN / "backup.html").read_text("utf-8")
    assert not _wird_gespeichert("GATEWAY_NAME", text)
    assert _wird_gespeichert("GATEWAY_NAME", (VORLAGEN / "einstellungen.html").read_text("utf-8"))
