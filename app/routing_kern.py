"""Routing-Kern: Ziel je Empfänger aus DOMAIN_ROUTES und EXTERN_ROUTE.

Gemeinsam für Gateway und Relay (gespiegelt). Der Kern liest nur
`settings_store` und rechnet; alles, was ein Produkt anders weiss, kommt als
Naht herein:

    gueltig(ziel_id)   kann Post jetzt an dieses Ziel gehen?
    waehlbar(ziel_id)  darf eine Route auf dieses Ziel gesetzt werden?
    intern(adresse)    liegt der Empfänger in der eigenen Organisation?
                       True / False, oder None = unbekannt (Postfachliste fehlt)
    vor_ort(adresse)   liegt der Empfänger wirklich beim Ziel der Domäne?
                       (None = keine Per-Empfänger-Entscheidung)

Rangfolge für einen Empfänger:

1. Eine ausdrückliche Domänen-Route gilt zuerst — auch die Route auf `exo`.
   Damit lässt sich eine externe Domäne gezielt über Exchange Online schicken,
   während alle übrigen externen Empfänger über die Externroute gehen.
2. Ohne Domänen-Route gilt für externe Empfänger die Externroute.
3. Sonst Exchange Online.

⚠️ Ausfallrichtung: Zeigt eine Route auf ein ungültiges Ziel, fällt sie auf
EXO zurück (Post geht über den Standardweg statt ins Leere). Ist unbekannt,
ob ein Empfänger intern ist, gilt er als intern — sonst ginge interne Post am
eigenen Exchange vorbei ins Internet.
"""

import logging
from collections.abc import Callable

import settings_store

log = logging.getLogger(__name__)

# Reservierte Ziel-ID für Exchange Online. Nie in RELAY_TARGETS.
EXO = "exo"
# Eingebautes Ziel: Direktversand über den mitgelieferten Postfix.
DIREKT = "direkt"


def domain(adresse: str) -> str:
    """Kleingeschriebene Domäne einer Adresse (leer, wenn kein '@')."""
    a = (adresse or "").strip().lower()
    return a.rsplit("@", 1)[-1] if "@" in a else ""


def routen() -> dict:
    """DOMAIN_ROUTES: Domäne → Ziel-ID (auch `exo`)."""
    r = settings_store.get("DOMAIN_ROUTES")
    return r if isinstance(r, dict) else {}


def extern_ziel() -> str:
    """Ziel für externe Empfänger ("" = keins, also EXO)."""
    return (settings_store.get("EXTERN_ROUTE") or "").strip().lower()


def _eintrag(d: str) -> str:
    return (routen().get((d or "").strip().lower()) or "").strip().lower()


def route_fuer(d: str, gueltig: Callable[[str], bool]) -> str:
    """Ziel-ID der Domänen-Route — `EXO`, wenn keine gültige Route greift."""
    ziel_id = _eintrag(d)
    if not ziel_id or ziel_id == EXO:
        return EXO
    if not gueltig(ziel_id):
        log.warning("Domänen-Route %s → %r zeigt auf ein unbekanntes oder "
                    "ausgeschaltetes Ziel — Rückfall auf EXO", d, ziel_id)
        return EXO
    return ziel_id


def route_fuer_extern(adresse: str, gueltig: Callable[[str], bool],
                      intern: Callable[[str], bool | None]) -> str:
    """Ziel für einen Empfänger ohne Domänen-Route: die Externroute, wenn er
    sicher extern ist; sonst EXO."""
    ziel = extern_ziel()
    if not ziel or ziel == EXO or not gueltig(ziel) or not domain(adresse):
        return EXO
    return ziel if intern(adresse) is False else EXO


def route_fuer_empfaenger(adresse: str, gueltig: Callable[[str], bool],
                          intern: Callable[[str], bool | None],
                          vor_ort: Callable[[str], bool] | None = None) -> str:
    """Ziel-ID für einen konkreten Empfänger (Rangfolge siehe Modulkopf)."""
    d = domain(adresse)
    if _eintrag(d) == EXO:
        return EXO                       # ausdrücklich über Exchange Online
    ziel = route_fuer(d, gueltig)
    if ziel == EXO:
        return route_fuer_extern(adresse, gueltig, intern)
    # DIREKT beherbergt keine Postfächer: Die Per-Empfänger-Entscheidung gilt
    # nur für Ziele mit Postfächern.
    if ziel == DIREKT or vor_ort is None:
        return ziel
    return ziel if vor_ort(adresse) else EXO


def gruppiere(rcpts: list[str], gueltig: Callable[[str], bool],
              intern: Callable[[str], bool | None],
              vor_ort: Callable[[str], bool] | None = None) -> dict[str, list[str]]:
    """Empfänger nach Ziel gruppieren (Reihenfolge bleibt erhalten)."""
    gruppen: dict[str, list[str]] = {}
    for r in rcpts:
        gruppen.setdefault(route_fuer_empfaenger(r, gueltig, intern, vor_ort), []).append(r)
    return gruppen


def setze_route(d: str, ziel_id: str, waehlbar: Callable[[str], bool]) -> None:
    """Domäne einem Ziel zuordnen. `ziel_id` leer entfernt die Route; `exo`
    legt eine ausdrückliche Route über Exchange Online an (Vorrang vor der
    Externroute)."""
    d = (d or "").strip().lower().lstrip("@")
    if not d or "." not in d:
        raise ValueError("Bitte eine gültige Domäne angeben (z. B. contoso.de)")
    ziel_id = (ziel_id or "").strip().lower()
    r = dict(routen())
    if not ziel_id:
        r.pop(d, None)
    else:
        if ziel_id != EXO and not waehlbar(ziel_id):
            raise ValueError(f"Ziel {ziel_id!r} gibt es nicht")
        r[d] = ziel_id
    settings_store.update({"DOMAIN_ROUTES": r})


def setze_extern_route(ziel_id: str, waehlbar: Callable[[str], bool]) -> None:
    """Ziel für externe Empfänger setzen; leer oder `exo` = wieder an EXO."""
    ziel_id = (ziel_id or "").strip().lower()
    if ziel_id and ziel_id != EXO and not waehlbar(ziel_id):
        raise ValueError(f"Ziel {ziel_id!r} gibt es nicht")
    settings_store.update({"EXTERN_ROUTE": "" if ziel_id == EXO else ziel_id})


def ohne_ziel(ziel_id: str) -> dict:
    """Einstellungsänderung, die ein entferntes Ziel aus DOMAIN_ROUTES und
    EXTERN_ROUTE nimmt (sonst zeigten Routen ins Leere). Schreibt nicht selbst —
    der Aufrufer fasst sie mit seinen übrigen Änderungen zu EINEM update()."""
    ziel_id = (ziel_id or "").strip().lower()
    aenderung = {"DOMAIN_ROUTES": {d: z for d, z in routen().items() if z != ziel_id}}
    if extern_ziel() == ziel_id:
        aenderung["EXTERN_ROUTE"] = ""
    return aenderung
