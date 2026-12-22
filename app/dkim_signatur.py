"""DKIM-Signatur für den Direktversand — in der Anwendung, nicht im Postfix.

Warum hier: EIN Ort für Schlüssel (`data/dkim/`, Rechte 600), dieselbe
Verwaltung wie für alle anderen Geheimnisse, und das Signieren ist in Python
testbar. Ein Milter im Postfix-Container wäre eine zweite Konfiguration und ein
zweiter Schlüsselort.

Wann signiert wird: NUR beim Direktversand (`reinject._relay_to_target` mit Ziel
`direkt`). Auf dem Weg über Exchange Online signiert Exchange selbst.

Mit welcher Domäne: mit der Domäne des `From:`-Kopfs, wenn für sie ein Schlüssel
hinterlegt ist. Das ist die Domäne, auf die DMARC die Signatur ausrichtet; eine
Signatur auf die Umschlag-Absenderdomäne hülfe DMARC nicht, wenn sie abweicht.
Ohne Schlüssel geht die Mail unsigniert hinaus — mit Warnung im Protokoll.

Schlüsselwechsel in zwei Schritten (`schluessel_wechseln` → `wechsel_abschliessen`):
Der neue Schlüssel liegt zunächst nur bereit (`DKIM_WECHSEL`), signiert wird weiter
mit dem bisherigen. Umgestellt wird erst, wenn `dns_abgleich` den neuen Eintrag im
öffentlichen DNS findet — per Knopf oder im Takt (`wechsel_takt`). So scheitert DKIM
beim Empfänger zu keinem Zeitpunkt. Den bisherigen Selektor merkt `DKIM_ALT`, damit
die Oberfläche sagt, ab wann sein Eintrag gelöscht werden kann.

⚠️ `signieren` liest NUR `DKIM_DOMAINS`. Ein bereitliegender Schlüssel darf nie
signieren, bevor sein Eintrag im DNS steht — das ist die Zusage des Wechsels.

⚠️ Verwaltung (`schluessel_erzeugen`, `schluessel_wechseln`, `wechsel_abschliessen`,
`wechsel_verwerfen`, `wechsel_takt`, `entfernen`) schreibt über
`settings_store.update()` — NUR aus dem Web-Prozess bzw. dessen Scheduler aufrufen.
"""
from __future__ import annotations

import base64
import email
import email.utils
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
import secure_io
import settings_store

log = logging.getLogger(__name__)

_DOMAENE = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_SELEKTOR = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

# Signierte Kopfzeilen: was ein Empfänger zur Darstellung und Zuordnung nutzt.
# `From` MUSS dabei sein (RFC 6376 §5.4). Fehlende Kopfzeilen sind unschädlich.
_KOPFZEILEN = [b"from", b"to", b"cc", b"subject", b"date", b"message-id",
               b"reply-to", b"in-reply-to", b"references", b"mime-version",
               b"content-type", b"content-transfer-encoding"]


# Den bisherigen TXT-Eintrag nach dem Umstellen noch so lange stehen lassen: Post,
# die vorher signiert wurde, kann verzögert ankommen (Warteschlangen halten bis zu
# fünf Tage) oder später erneut geprüft werden (Weiterleitung).
ALT_EINTRAG_TAGE = 7
# So lange zeigt die Oberfläche den Hinweis auf den bisherigen Eintrag.
ALT_HINWEIS_TAGE = 30


def schluessel_verzeichnis() -> Path:
    return Path(config.DATA_DIR) / "dkim"


def _domaenen() -> dict:
    d = settings_store.get("DKIM_DOMAINS")
    return d if isinstance(d, dict) else {}


def _wechsel() -> dict:
    """Bereitliegende Schlüssel: {domain: {"selektor", "seit"}} — signieren NICHT."""
    d = settings_store.get("DKIM_WECHSEL")
    return d if isinstance(d, dict) else {}


def _alt() -> dict:
    """Bisherige Selektoren nach dem Umstellen: {domain: {"selektor", "umgestellt"}}."""
    d = settings_store.get("DKIM_ALT")
    return d if isinstance(d, dict) else {}


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def _zeit(wert: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(wert)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _anzeige_zeit(wert: str) -> str:
    """Zeitpunkt für den Betreiber in der Anzeige-Zeitzone (Einstellungen → Betrieb): dieselbe Funktion
    `settings_store.ortszeit` wie überall, ohne Ausweichweg. Unlesbar oder leer → ""."""
    return settings_store.ortszeit(wert)


def _schluesselpfad(domain: str, selektor: str) -> Path:
    return schluessel_verzeichnis() / f"{domain}.{selektor}.pem"


def _normalisieren(domain: str) -> str:
    domain = (domain or "").strip().lower().lstrip("@").rstrip(".")
    if not _DOMAENE.match(domain):
        raise ValueError("Bitte eine gültige Domäne angeben (z. B. example.com)")
    return domain


def _oeffentlich_b64(privat_pem: bytes) -> str:
    from cryptography.hazmat.primitives import serialization
    schluessel = serialization.load_pem_private_key(privat_pem, password=None)
    der = schluessel.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return base64.b64encode(der).decode("ascii")


def dns_eintrag(domain: str) -> dict | None:
    """Der DNS-Eintrag des Schlüssels, mit dem für eine Domäne signiert wird."""
    domain = (domain or "").strip().lower()
    return _eintrag(domain, _domaenen().get(domain))


def wechsel_eintrag(domain: str) -> dict | None:
    """Der DNS-Eintrag des bereitliegenden Schlüssels (signiert noch nicht)."""
    domain = (domain or "").strip().lower()
    return _eintrag(domain, (_wechsel().get(domain) or {}).get("selektor"))


def _eintrag(domain: str, selektor: str | None) -> dict | None:
    if not selektor:
        return None
    try:
        pem = _schluesselpfad(domain, selektor).read_bytes()
    except OSError:
        return None
    return {"domain": domain, "selektor": selektor,
            "name": f"{selektor}._domainkey.{domain}",
            "wert": f"v=DKIM1; k=rsa; p={_oeffentlich_b64(pem)}"}


def liste() -> list[dict]:
    """Alle Domänen mit Schlüssel — für die Oberfläche (ohne privaten Schlüssel).
    Je Domäne zusätzlich `wechsel` (bereitliegender Schlüssel: Name, Wert, seit) und
    `alt` (bisheriger Selektor: Name, `loeschen_ab` als TT.MM.JJJJ)."""
    out = []
    wechsel, alt = _wechsel(), _alt()
    for domain in sorted(_domaenen()):
        eintrag = dns_eintrag(domain) or {"domain": domain, "selektor": _domaenen()[domain],
                                          "name": "", "wert": "", "fehlt": True}
        neu = wechsel_eintrag(domain)
        if neu:
            eintrag["wechsel"] = {**neu, "seit": _anzeige_zeit((wechsel.get(domain) or {}).get("seit", ""))}
        a = alt.get(domain) or {}
        umgestellt = _zeit(a.get("umgestellt", ""))
        if a.get("selektor") and umgestellt:
            eintrag["alt"] = {"selektor": a["selektor"],
                              "name": f"{a['selektor']}._domainkey.{domain}",
                              "loeschen_ab": settings_store.ortsdatum(
                                  umgestellt + timedelta(days=ALT_EINTRAG_TAGE))}
        out.append(eintrag)
    return out


def schluessel_erzeugen(domain: str, selektor: str = "") -> dict:
    """Neuen RSA-2048-Schlüssel für eine Domäne anlegen (Selektor-Vorgabe
    `gwJJJJMM`).

    Signiert wird ab sofort mit diesem Schlüssel. Hat die Domäne schon einen,
    wird abgelehnt: Ein stiller Wechsel signierte sofort mit einem Schlüssel,
    der noch nicht im DNS steht — jede Mail fiele bis dahin durch DKIM.
    Gewechselt wird mit `schluessel_wechseln` (neuer Schlüssel liegt bereit) und
    `wechsel_abschliessen` (Umstellung, sobald sein Eintrag im DNS steht).
    """
    domain = _normalisieren(domain)
    if domain in _domaenen():
        raise ValueError(f"Für {domain} gibt es schon einen Schlüssel. Zum Wechsel "
                         "„Neuer Schlüssel“ verwenden")
    selektor = (selektor or "").strip().lower() or \
        "gw" + datetime.now(timezone.utc).strftime("%Y%m")
    return _anlegen(domain, selektor)


def _schreiben(domain: str, selektor: str) -> Path:
    """Neuen RSA-2048-Schlüssel unter `selektor` ablegen (600) — stellt nichts um."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    if not _SELEKTOR.match(selektor):
        raise ValueError("Selektor: a–z, 0–9 und -, höchstens 63 Zeichen")
    schluessel = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = schluessel.private_bytes(serialization.Encoding.PEM,
                                   serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption())
    secure_io.ensure_dir(schluessel_verzeichnis())
    ziel = _schluesselpfad(domain, selektor)
    secure_io.write_secret_bytes(ziel, pem)
    return ziel


def _aufraeumen(domain: str, behalten: Path) -> None:
    for alt in schluessel_verzeichnis().glob(f"{domain}.*.pem"):
        if alt != behalten:
            try:
                alt.unlink()
            except OSError as exc:
                log.warning("Alter DKIM-Schlüssel %s ließ sich nicht löschen: %s", alt.name, exc)


def _ohne(d: dict, domain: str) -> dict:
    return {k: v for k, v in d.items() if k != domain}


def _anlegen(domain: str, selektor: str) -> dict:
    """Schlüssel unter `selektor` schreiben, DANN die Domäne sofort darauf umstellen
    (ein bereitliegender Wechsel entfällt), DANN die übrigen Schlüsseldateien der
    Domäne löschen. In dieser Reihenfolge zeigt `DKIM_DOMAINS` zu keinem Zeitpunkt
    auf eine fehlende Datei."""
    ziel = _schreiben(domain, selektor)
    settings_store.update({"DKIM_DOMAINS": {**_domaenen(), domain: selektor},
                           "DKIM_WECHSEL": _ohne(_wechsel(), domain)})
    _aufraeumen(domain, ziel)
    return dns_eintrag(domain) or {}


def neuer_selektor(alt: str, jetzt: datetime | None = None) -> str:
    """Selektor für einen Schlüsselwechsel, verschieden vom bisherigen: Unter einem
    neuen Namen gibt es bei den Empfängern keinen zwischengespeicherten alten Eintrag."""
    jetzt = jetzt or datetime.now(timezone.utc)
    monat, tag = "gw" + jetzt.strftime("%Y%m"), "gw" + jetzt.strftime("%Y%m%d")
    return monat if monat != alt else tag


def schluessel_wechseln(domain: str) -> dict:
    """Neuen Schlüssel für eine Domäne, die schon einen hat — Schritt 1 des Wechsels.

    Liegt die Schlüsseldatei vor: neuer Schlüssel unter einem NEUEN Selektor
    (`neuer_selektor`), der nur BEREITLIEGT (`DKIM_WECHSEL`). Signiert wird weiter
    mit dem bisherigen, bis `wechsel_abschliessen` den neuen Eintrag im DNS findet.
    Liegt schon einer bereit, bleibt es bei ihm (sein Eintrag steht womöglich schon
    im DNS); einen anderen gibt es erst nach `wechsel_verwerfen`.

    Fehlt die Datei (z. B. nach einer Wiederherstellung ohne `data/dkim/`): neuer
    Schlüssel SOFORT unter dem BISHERIGEN Selektor — signiert wird dann ohnehin
    nicht, und unter dem Selektor steht der Eintrag im DNS schon; er muss nur
    aktualisiert werden.
    → der DNS-Eintrag, ohne privaten Schlüssel; `wartet` = True, solange er nur
    bereitliegt.
    """
    domain = _normalisieren(domain)
    bisher = _domaenen().get(domain)
    if not bisher:
        raise ValueError(f"Für {domain} gibt es noch keinen Schlüssel")
    if dns_eintrag(domain) is None:
        return _anlegen(domain, bisher)
    bereit = wechsel_eintrag(domain)
    if bereit:
        return {**bereit, "wartet": True}
    selektor = neuer_selektor(bisher)
    _schreiben(domain, selektor)
    settings_store.update({"DKIM_WECHSEL": {**_wechsel(), domain: {
        "selektor": selektor, "seit": _jetzt().isoformat(timespec="seconds")}}})
    log.info("DKIM: neuer Schlüssel für %s liegt bereit (Selektor %s) — signiert wird "
             "weiter mit %s, bis der neue Eintrag im DNS steht", domain, selektor, bisher)
    return {**(wechsel_eintrag(domain) or {}), "wartet": True}


def wechsel_abschliessen(domain: str) -> dict:
    """Schritt 2: auf den bereitliegenden Schlüssel umstellen — NUR, wenn sein Eintrag
    im öffentlichen DNS steht und passt (`dns_abgleich`). Sonst ValueError, und es
    bleibt beim bisherigen Schlüssel. Danach wird der bisherige Schlüssel gelöscht;
    sein Selektor bleibt in `DKIM_ALT` für den Hinweis, wann der alte Eintrag weg darf.
    """
    domain = (domain or "").strip().lower()
    neu = wechsel_eintrag(domain)
    if not neu:
        raise ValueError(f"Für {domain} liegt kein neuer Schlüssel bereit")
    abgleich = _abgleich(neu)
    if not abgleich["passt"]:
        grund = "weicht ab" if abgleich["gefunden"] else "ist noch nicht zu finden"
        raise ValueError(f"Der Eintrag {neu['name']} {grund} — umgestellt wird erst, "
                         "wenn er im DNS steht. Bis dahin wird weiter mit dem bisherigen "
                         "Schlüssel signiert.")
    bisher = _domaenen().get(domain, "")
    settings_store.update({
        "DKIM_DOMAINS": {**_domaenen(), domain: neu["selektor"]},
        "DKIM_WECHSEL": _ohne(_wechsel(), domain),
        "DKIM_ALT": {**_alt(), domain: {"selektor": bisher,
                                        "umgestellt": _jetzt().isoformat(timespec="seconds")}},
    })
    _aufraeumen(domain, _schluesselpfad(domain, neu["selektor"]))
    log.info("DKIM: %s signiert jetzt mit Selektor %s (bisher %s)", domain, neu["selektor"], bisher)
    return neu


def wechsel_verwerfen(domain: str) -> bool:
    """Bereitliegenden Schlüssel löschen; signiert wird unverändert weiter."""
    domain = (domain or "").strip().lower()
    bereit = (_wechsel().get(domain) or {}).get("selektor")
    if not bereit:
        return False
    settings_store.update({"DKIM_WECHSEL": _ohne(_wechsel(), domain)})
    if bereit != _domaenen().get(domain):
        try:
            _schluesselpfad(domain, bereit).unlink()
        except OSError:
            pass
    return True


def wechsel_takt() -> list[str]:
    """Für den Scheduler: jeden bereitliegenden Wechsel abschließen, dessen Eintrag
    im DNS steht; abgelaufene Hinweise auf alte Einträge austragen.
    → die umgestellten Domänen."""
    umgestellt = []
    for domain in sorted(_wechsel()):
        if domain not in _domaenen():
            wechsel_verwerfen(domain)
            continue
        try:
            wechsel_abschliessen(domain)
            umgestellt.append(domain)
        except ValueError:
            pass
    grenze = _jetzt() - timedelta(days=ALT_HINWEIS_TAGE)
    alt = _alt()
    bleibt = {d: a for d, a in alt.items()
              if d in _domaenen() and (_zeit((a or {}).get("umgestellt", "")) or grenze) > grenze}
    if bleibt != alt:
        settings_store.update({"DKIM_ALT": bleibt})
    return umgestellt


def entfernen(domain: str) -> bool:
    """Domäne aus der Signatur nehmen und ALLE ihre Schlüsseldateien löschen."""
    domain = (domain or "").strip().lower()
    d = dict(_domaenen())
    if domain not in d:
        return False
    del d[domain]
    settings_store.update({"DKIM_DOMAINS": d, "DKIM_WECHSEL": _ohne(_wechsel(), domain),
                           "DKIM_ALT": _ohne(_alt(), domain)})
    for p in schluessel_verzeichnis().glob(f"{domain}.*.pem"):
        try:
            p.unlink()
        except OSError as exc:
            log.warning("DKIM-Schlüssel %s ließ sich nicht löschen: %s", p.name, exc)
    return True


def _p_wert(wert: str) -> str:
    """Der `p=`-Teil eines DKIM-Eintrags ohne Leerzeichen — lange TXT-Werte
    stehen oft in Stücken, die mit Leerzeichen zusammengesetzt werden."""
    teile = dict(x.strip().split("=", 1) for x in (wert or "").split(";") if "=" in x)
    return teile.get("p", "").replace(" ", "")


def dns_abgleich(domain: str) -> dict:
    """Soll (aus dem eigenen Schlüssel) gegen das öffentliche DNS.
    → {name, soll, gefunden, passt}; ohne Schlüssel name/soll leer, passt False.

    Die EINE Vergleichsstelle (`_abgleich`) für `dkim_pruefen`,
    `direktversand.dns_pruefen` und `wechsel_abschliessen`.
    """
    return _abgleich(dns_eintrag(domain))


def _abgleich(soll: dict | None) -> dict:
    import direktversand
    gefunden = direktversand._txt(soll["name"]) if soll else []
    passt = bool(soll) and any(_p_wert(x) == _p_wert(soll["wert"]) for x in gefunden)
    return {"name": soll["name"] if soll else "", "soll": soll["wert"] if soll else "",
            "gefunden": gefunden, "passt": passt}


def dkim_pruefen(domain: str) -> dict:
    """Steht der TXT-Eintrag im öffentlichen DNS, und passt er zum eigenen Schlüssel?
    `zustand`: passt | fehlt (kein TXT unter dem Namen) | abweichend | kein_schluessel."""
    domain = (domain or "").strip().lower()
    if dns_eintrag(domain) is None:
        return {"domain": domain, "zustand": "kein_schluessel", "name": "", "gefunden": []}
    dk = dns_abgleich(domain)
    zustand = "passt" if dk["passt"] else ("abweichend" if dk["gefunden"] else "fehlt")
    return {"domain": domain, "zustand": zustand, "name": dk["name"], "gefunden": dk["gefunden"]}

def _from_domain(content: bytes) -> str:
    msg = email.message_from_bytes(content)
    adr = email.utils.parseaddr(msg.get("From", ""))[1].strip().lower()
    return adr.rsplit("@", 1)[-1] if "@" in adr else ""


def signieren(content: bytes) -> tuple[bytes, str]:
    """Mail signieren, wenn für die From-Domäne ein Schlüssel da ist.

    Rückgabe (Inhalt, Ergebnis) mit Ergebnis `signiert:<domain>`, `ohne_schluessel`
    oder `fehler`. Scheitert das Signieren, geht die Mail UNSIGNIERT weiter:
    Zustellen ohne Signatur ist besser als gar nicht — sichtbar gemacht wird es
    über das Ergebnis und das Protokoll.
    """
    import dkim
    domain = _from_domain(content)
    selektor = _domaenen().get(domain)
    if not selektor:
        log.warning("Direktversand ohne DKIM: für die Absenderdomäne %r ist kein "
                    "Schlüssel hinterlegt", domain or "(leer)")
        return content, "ohne_schluessel"
    try:
        pem = _schluesselpfad(domain, selektor).read_bytes()
        kopf = dkim.sign(content, selektor.encode(), domain.encode(), pem,
                         canonicalize=(b"relaxed", b"relaxed"),
                         include_headers=_KOPFZEILEN)
    except Exception as exc:                                  # noqa: BLE001
        log.error("DKIM-Signatur für %s fehlgeschlagen — Mail geht unsigniert: %s",
                  domain, exc)
        return content, "fehler"
    return kopf + content, f"signiert:{domain}"
