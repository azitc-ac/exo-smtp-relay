"""Der Mailpfad: annehmen, prüfen, weiterreichen — nichts sonst.

Der Relay-Zweig ist hier der ganze Weg:

    Quelle in der Geräteliste (oder im Lernlauf)?   → sonst 554
    Absenderdomäne eigen, Ziel zulässig?            → sonst 550 / 451
    An Exchange übergeben                            → sonst 451
    Zählen, protokollieren                          → 250

Die Regeln selbst stehen in `smtp_relay.py`. Diese Datei ist nur die Verdrahtung —
und trägt die gefährlichere Invariante: Es gibt KEINEN zweiten Weg an der
Geräteliste vorbei. Kein Exchange-Adressbereich, keine Zusatzliste.

⚠️ GEZÄHLT WIRD ZUGESTELLTE POST, also erst nach der Zustellung. Ein Gerät, dessen Post am Smarthost scheitert, soll in der Übersicht
nicht als „rege" erscheinen — es kommt ja nichts an.
"""
from __future__ import annotations

import asyncio
import email
import email.header
import email.utils
import logging
import time

import arbeiter_pool
import bilanz
import direktweg
import mail_audit
import mail_trace
import relay_hosts
import settings_store
import smarthost
import smtp_acl
import smtp_relay
import testmail

log = logging.getLogger(__name__)


def betreff_lesbar(msg) -> str:
    """Betreff als Text, immer `str`. Alte Kopierer schreiben Umlaute roh in die Kopfzeile: Python liefert dafür ein
    Header-Objekt statt Text, das sich nicht kürzen lässt. Roh gilt erst UTF-8, sonst Latin-1."""
    try:
        roh = next((v for k, v in msg.raw_items() if k.lower() == "subject"), "")
        if isinstance(roh, str) and any("\udc80" <= z <= "\udcff" for z in roh):
            b = roh.encode("utf-8", "surrogateescape")
            try:
                roh = b.decode("utf-8")
            except UnicodeDecodeError:
                roh = b.decode("latin-1")
        return " ".join(str(_decode_subject(str(roh))).split())
    except Exception:                                         # noqa: BLE001 — ein Betreff ist nie ein Grund, Post abzulehnen
        return ""


def _decode_subject(raw: str) -> str:
    try:
        teile = email.header.decode_header(raw or "")
        return "".join(t.decode(enc or "utf-8", errors="replace") if isinstance(t, bytes) else t
                       for t, enc in teile)
    except Exception:                                         # noqa: BLE001
        return raw or ""


def _identitaet(session) -> dict | None:
    """Die Sende-Identität, mit deren Login sich die Verbindung angemeldet hat (Einlieferung auf 587), sonst None.
    Eine angemeldete Verbindung ersetzt die Prüfung der Quelladresse: Wer ein gültiges Login hat, liefert aus jedem
    Netz ein; was er senden darf, entscheidet `sende_identitaeten.pruefe`."""
    daten = getattr(session, "auth_data", None) if getattr(session, "authenticated", False) else None
    return daten if isinstance(daten, dict) and daten.get("login") else None


def _received_header(peer_ip: str, tls: bool) -> bytes:
    """Eine `Received:`-Zeile, wie sie jedes Relay setzt — damit im Kopf der
    Nachricht steht, von welchem Gerät sie kam. Exchange hängt seine eigenen
    darüber; diese hier ist die einzige, die das Gerät nennt."""
    eigen = (settings_store.get("PUBLIC_HOSTNAME") or "exo-smtp-relay").strip()
    proto = "ESMTPS" if tls else "ESMTP"
    zeile = (f"Received: from [{peer_ip}] by {eigen} (EXO SMTP Relay) with {proto}; "
             f"{email.utils.format_datetime(email.utils.localtime())}\r\n")
    return zeile.encode("ascii", errors="replace")


def _abweisung_grund(ip: str) -> str:
    if not settings_store.get("SMTP_RELAY_ENABLED"):
        return "das Relay ist ausgeschaltet"
    return "das Gerät ist gesperrt" if (relay_hosts.host(ip) or {}).get("gesperrt") else "nicht in der Geräteliste"


def abweisung_geraet(ip: str) -> str:
    """Die Antwort an ein nicht freigegebenes Gerät — mit Adresse und Weg zur Freigabe.
    Ein bloßes „554 5.7.1 Access denied“ oder (ohne STARTTLS) „Must issue a STARTTLS command
    first“ ließe den Betreiber den Fehler am Zertifikat suchen."""
    if not settings_store.get("SMTP_RELAY_ENABLED"):
        return "554 5.7.1 Das Relay ist ausgeschaltet — in der Oberfläche unter Einstellungen einschalten"
    if (relay_hosts.host(ip) or {}).get("gesperrt"):
        return f"554 5.7.1 Gerät {ip} ist gesperrt — in der Oberfläche des Relays unter Geräte entsperren"
    return (f"554 5.7.1 Gerät {ip or '?'} nicht freigegeben — in der Oberfläche des Relays "
            "unter Geräte eintragen")


def _ohne_doppelte(adressen) -> list[str]:
    """Adressen ohne Doppelte, Groß-/Kleinschreibung egal; die erste Schreibweise bleibt, die Reihenfolge auch.
    Ein Absender darf dieselbe Adresse mehrfach nennen (RCPT TO x, RCPT TO X): Sie bekommt EIN Ergebnis in der Bilanz
    (bilanz.py rechnet ohne Groß-/Kleinschreibung) und geht EINMAL in die Übergabe."""
    gesehen: dict[str, str] = {}
    for a in adressen:
        gesehen.setdefault(a.strip().lower(), a)
    return list(gesehen.values())


class RelayHandler:
    async def handle_PROXY(self, server, session, envelope, proxy_data):
        """PROXY-Vorspann einer eingetragenen Weiche (smtp_proxy.py).

        Nur gerufen, wenn der Listener den Vorspann verlangt hat — also nur für Verbindungen von
        eingetragenen Adressen. Ab hier gilt für die ganze Sitzung die Ursprungsadresse:
        Geräteliste, Zähler und Protokoll sehen das Gerät, nicht die Weiche. False schließt die
        Verbindung (aiosmtpd), etwa beim v2-Befehl LOCAL ohne Ursprungsadresse."""
        import smtp_proxy
        ueber = (session.peer or ("",))[0]
        quelle = smtp_proxy.echte_quelle(proxy_data)
        if quelle is None:
            log.warning("SMTP: PROXY-Vorspann von %s ohne verwertbare Ursprungsadresse "
                        "— Verbindung geschlossen", ueber)
            return False
        session.peer = quelle
        server._echte_quelle = quelle       # überlebt STARTTLS (main._LenientSMTP)
        log.info("SMTP: Verbindung über vorgeschaltete Firewall %s, Ursprung %s", ueber, quelle[0])
        return True

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        """Nicht freigegebene Geräte schon hier abweisen, mit klarem Grund — ohne STARTTLS-
        Pflicht (main._LenientSMTP): Vor DATA wird nichts angenommen, und es gibt keine
        Anmeldedaten, die im Klartext liefen. Eigene Adressen des Servers entscheidet DATA
        (Testmail mit Einmal-Kennung, testmail.py)."""
        try:
            peer_ip = (session.peer or ("",))[0]
        except Exception:                                     # noqa: BLE001
            peer_ip = ""
        if _identitaet(session):
            # Angemeldete Einlieferung (587): Absender und Ziele prüft DATA gegen die Grenzen der Identität.
            envelope.rcpt_tos.append(address)
            envelope.rcpt_options.extend(rcpt_options)
            return "250 OK"
        import exo_quelle
        if exo_quelle.quelle_exo(session):
            # Exchange Online (Annahme eingeschaltet, Zertifikat von Exchange): weder Netzvorfilter noch Geräteliste
            # — die Entscheidung fällt in handle_DATA (Mandant, Absender, Ziele).
            envelope.rcpt_tos.append(address)
            envelope.rcpt_options.extend(rcpt_options)
            return "250 OK"
        if not smtp_acl.erlaubt(peer_ip):
            # Vorfilter vor der Geräteliste (Netze der Geräte, im Zweifel nein). In die Abweisungsliste kommen nur
            # private Adressen: ein vergessenes Gerät im Haus. Scanner aus dem Internet sollen sie nicht füllen.
            if not getattr(session, "netz_abweisung_gemerkt", False):
                session.netz_abweisung_gemerkt = True
                log.info("SMTP: %s abgewiesen — Netz nicht zugelassen", peer_ip or "?")
                if smtp_acl.privat(peer_ip) and settings_store.get("SMTP_RELAY_ENABLED"):
                    relay_hosts.merke_abweisung(peer_ip, envelope.mail_from or "", [address],
                                                "Netz nicht unter „Erlaubte Netze“ eingetragen")
            return smtp_acl.abweisung(peer_ip)
        if peer_ip and peer_ip not in testmail.eigene_quellen() and not smtp_relay.ist_relay_quelle(peer_ip):
            if not getattr(session, "relay_abweisung_gemerkt", False):
                session.relay_abweisung_gemerkt = True
                log.warning("SMTP: %s abgewiesen — %s", peer_ip, _abweisung_grund(peer_ip))
                if settings_store.get("SMTP_RELAY_ENABLED"):
                    relay_hosts.merke_abweisung(peer_ip, envelope.mail_from or "", [address],
                                                _abweisung_grund(peer_ip))
            return abweisung_geraet(peer_ip)
        envelope.rcpt_tos.append(address)
        envelope.rcpt_options.extend(rcpt_options)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        sender = envelope.mail_from or ""
        if sender.strip() == "<>":
            sender = ""
        schluessel = direktweg.nachricht_schluessel(sender, list(envelope.rcpt_tos or []), envelope.content or b"")
        grund = arbeiter_pool.zulassen(schluessel)
        if grund == arbeiter_pool.VOLL:
            log.warning("Relay ausgelastet (%d gleichzeitige Übergaben): Nachricht von %s vorübergehend abgelehnt",
                        arbeiter_pool.zaehler()["groesse"], (session.peer or ("?",))[0])
            bilanz.zaehlen("ueberlast")
            return "451 4.3.2 Das Relay ist ausgelastet, bitte erneut versuchen"
        if grund == arbeiter_pool.IN_ARBEIT:
            log.info("Wiederholung einer Nachricht, die noch bearbeitet wird: vorübergehend abgelehnt")
            return "451 4.3.2 Diese Nachricht wird gerade bearbeitet, bitte später erneut versuchen"
        try:
            return await self._handle_data(server, session, envelope)
        except Exception as exc:                              # noqa: BLE001
            # Ein Fehler im Relay selbst: aiosmtpd antwortete „500“, das Gerät gäbe auf, und die Übersicht zeigte nichts.
            # Was schon übergeben ist, ist vermerkt und geht bei der Wiederholung nicht noch einmal hinaus.
            log.exception("Interner Fehler bei der Bearbeitung einer Nachricht")
            try:
                mail_audit.log_event(sender=sender, recipients=_ohne_doppelte(envelope.rcpt_tos or []), subject="", message_id="",
                                     action="relay_fehler", size_bytes=len(envelope.content or b""),
                                     error=f"Interner Fehler im Relay ({type(exc).__name__}), Einzelheiten unter Protokolle",
                                     quelle=(session.peer or ("",))[0])
            except Exception as exc2:                         # noqa: BLE001
                log.warning("mail_audit: interner Fehler nicht protokolliert: %s", exc2)
            return "451 4.3.0 Interner Fehler im Relay, bitte erneut versuchen"
        finally:
            arbeiter_pool.freigeben(schluessel)

    async def _handle_data(self, server, session, envelope):
        mail_trace.new_trace()
        peer_ip = ""
        try:
            peer_ip = (session.peer or ("",))[0]
        except Exception:                                     # noqa: BLE001
            pass
        sender = envelope.mail_from or ""
        if sender.strip() == "<>":                           # leerer Umschlag-Absender: aiosmtpd reicht ihn als „<>“ durch
            sender = ""
        recipients = _ohne_doppelte(envelope.rcpt_tos or [])   # RCPT TO x, RCPT TO X: eine Adresse, die erste Schreibweise bleibt
        raw: bytes = envelope.content or b""
        tls = bool(getattr(session, "ssl", None))
        t0 = time.monotonic()
        import exo_quelle
        exo = exo_quelle.quelle_exo(session)               # Post aus Exchange Online (Zertifikat, Einstellung)
        ident = _identitaet(session) if not exo else None   # angemeldete Einlieferung auf 587
        test = None

        def quelle() -> str:
            return ("exo" if exo else f"587:{ident['login']}" if ident
                    else mail_audit.testmail_quelle(test["geraet"]) if test else peer_ip)

        def _audit(action: str, *, subject: str = "", mid: str = "", error: str | None = None,
                   extern: bool = False) -> None:
            try:
                mail_audit.log_event(sender=sender, recipients=recipients, subject=subject,
                                     message_id=mid, action=action, size_bytes=len(raw),
                                     processing_ms=int((time.monotonic() - t0) * 1000),
                                     error=error, quelle=quelle(),
                                     tls=tls, extern=extern)
            except Exception as exc:                          # noqa: BLE001
                log.warning("mail_audit: %s nicht protokolliert: %s", action, exc)

        # ── 1. Quelle ────────────────────────────────────────────────────────
        # Testmail aus der Oberfläche (testmail.py): Einmal-Kennung statt Geräteliste,
        # geprüft im Namen des gewählten Geräts. Sonst wie jede Einlieferung.
        test = testmail.einloesen(raw, peer_ip) if peer_ip and not exo and not ident else None
        aus_relay_netz = exo or bool(ident) or bool(test) or (smtp_relay.ist_relay_quelle(peer_ip) if peer_ip else False)
        if not aus_relay_netz:
            log.warning("SMTP: %s abgewiesen — %s", peer_ip or "?", _abweisung_grund(peer_ip))
            # Nur bei eingeschaltetem Relay merken: Sonst sammelte die Liste
            # jeden Scanner, der je bis DATA kam, und das eine neue Gerät
            # wäre darin nicht mehr zu finden.
            if peer_ip and settings_store.get("SMTP_RELAY_ENABLED"):
                relay_hosts.merke_abweisung(peer_ip, sender, recipients, _abweisung_grund(peer_ip))
            return abweisung_geraet(peer_ip)

        # ── 2. Absender und Ziel ─────────────────────────────────────────────
        if ident:
            import sende_identitaeten
            erlaubt, grund, antwort = sende_identitaeten.pruefe(ident, sender, recipients)
        elif exo:
            # Mandantengate, im Zweifel zu: Der Kopf X-MS-Exchange-CrossTenant-Id muss der eigenen Mandanten-ID
            # entsprechen. Fehlt er, ist er ungültig oder wirft die Prüfung, wird abgewiesen — nie durchgelassen.
            try:
                mandant_ok = exo_quelle.mandant_passt(raw)
            except Exception:                                 # noqa: BLE001
                mandant_ok = False
            if not mandant_ok:
                import bilanz
                bilanz.zaehlen("exo_abgewiesen")
                log.warning("Exchange-Annahme: Post von %s trägt nicht die Kennung des eigenen Mandanten — abgewiesen",
                            peer_ip or "?")
                _audit("relay_abgelehnt", error="Mandanten-Kennung fehlt oder weicht ab")
                antwort = "550 5.7.1 Mandant nicht zugelassen"
                return antwort
            erlaubt, grund, antwort = exo_quelle.pruefe(sender, recipients, mandant_ok=True)
        else:
            erlaubt, grund, antwort = smtp_relay.pruefe(sender, recipients, test["geraet"] if test else peer_ip)
            if erlaubt:
                # Von-Kopfzeile und Listen je Gerät (geraete_regeln): erst nach den Grenzen des Umschlags.
                import geraete_regeln
                erlaubt, grund, antwort = geraete_regeln.pruefen(raw, sender, recipients,
                                                                 test["geraet"] if test else peer_ip)
        if not erlaubt:
            log.warning("%s", grund)
            _audit("relay_abgelehnt", error=grund)
            if exo:
                import bilanz
                bilanz.zaehlen("exo_abgewiesen")
            elif ident:
                pass                                          # keine Gerät in der Abweisungsliste: es hat ein Login
            elif test:
                testmail.merken(test, False, fehler=grund, antwort_listener=antwort)
            else:
                relay_hosts.merke_abweisung(peer_ip, sender, recipients, grund)
            return antwort
        if ident:
            log.info("Einlieferung mit Login: %s → %s (Identität %s, von %s)", sender, ", ".join(recipients[:3]),
                     ident.get("name") or ident.get("login"), peer_ip)
            kontingent = int(ident.get("kontingent") or 0)
            if kontingent:
                heute = mail_audit.anzahl_heute(f"587:{ident['login']}")
                if heute >= kontingent:
                    log.warning("Sende-Identität %s über dem Tageskontingent (%d von %d) — die Einlieferung läuft weiter",
                                ident.get("login"), heute + 1, kontingent)

        # ── 3. Zustellen ─────────────────────────────────────────────────────
        # Fürs Dashboard: ging etwas nach draussen? Gemessen an den bekannten
        # Adressen — dieselbe Frage, die `pruefe()` für die Zielgrenze stellt.
        import exo_mailboxes
        bekannt = exo_mailboxes.known_addresses()
        extern = any(not smtp_relay.ist_intern(r, bekannt) for r in recipients)
        subject, mid = "", ""
        try:
            msg = email.message_from_bytes(raw)
            subject = betreff_lesbar(msg)
            mid = (msg.get("Message-ID") or "").strip()
        except Exception:                                     # noqa: BLE001
            pass
        log.info("Eingang: von %s from=%s to=%s subject=%r tls=%s",
                 peer_ip, sender, recipients, subject[:80], tls)
        inhalt = _received_header(peer_ip, tls) + raw
        # Direktversand (direktweg.py, nur Docker): externe Empfänger über den eigenen Postfix,
        # alle anderen über Exchange Online. Postfix ZUERST: Die Übergabe im selben Rechner
        # scheitert kaum, und scheitert sie, ist noch nichts zugestellt — 451, das Gerät
        # wiederholt, niemand bekommt doppelt. Scheitert danach Exchange, ist der direkte Teil
        # schon unterwegs: 451, damit der Exchange-Teil nicht verloren geht, und die schon
        # übergebenen Empfänger gemerkt — die Wiederholung geht nur noch an die übrigen.
        #
        # EMPFÄNGER-BILANZ (bilanz.py): Jeder Empfänger bekommt genau ein Ergebnis. Jeder Ausgang
        # dieser Funktion geht durch `ende()`, das die Bilanz prüft. Lehnt ein Ziel einzelne
        # Empfänger ab (smtp_senden), gilt: 5xx → abgewiesen (Bericht an den Absender, wenn andere
        # zugestellt wurden), 4xx → zurückgehalten (451 an das Gerät, die Wiederholung geht nur an
        # die Übrigen).
        import ablehnung
        import bilanz
        import direktweg
        eindeutig = list(recipients)                       # schon ohne Doppelte (Groß-/Kleinschreibung egal), siehe oben
        bil = bilanz.Bilanz(eindeutig)

        def ende(antwort: str, art: str | None = None, grund: str = "") -> str:
            """Einziger Ausgang nach der Zustellprüfung: offene Empfänger mit `art` buchen (nur bei
            Ausgängen, die für ALLE gelten), dann Bilanz prüfen."""
            if art:
                for r in eindeutig:
                    if bil.ergebnis(r) is None:
                        bil.buche(r, art, grund)
            if antwort.startswith("451"):
                direktweg.versuch_zaehlen(schluessel)
            p = bil.pruefen()
            if p["luecke"] or p["doppelt"] or p["fremd"]:
                log.error("EMPFÄNGER-BILANZ verletzt: Lücke=%s doppelt=%s fremd=%s (von %s, from=%s)",
                          p["luecke"], p["doppelt"], p["fremd"], peer_ip, sender)
                for name in ("luecke", "doppelt"):
                    if p[name]:
                        bilanz.zaehlen(name, len(p[name]))
                _audit("bilanz_verletzt", subject=subject, mid=mid, extern=extern,
                       error=f"Lücke {p['luecke']} doppelt {p['doppelt']}"[:300])
                if antwort.startswith("2"):
                    return "451 4.4.1 Verarbeitung unvollständig, bitte erneut versuchen"
            return antwort

        schluessel = direktweg.nachricht_schluessel(sender, recipients, raw)
        erkennbar = direktweg.wiedererkennbar(raw)
        # Mailschleife: Post, die dieses Relay schon einmal Richtung Exchange Online verlassen hat (Stempel
        # beim Übergeben, exo_quelle.py), kommt nicht noch einmal hinein.
        if exo_quelle.ist_schleife(raw, aus_exo=bool(exo)):
            log.error("Mailschleife erkannt: Post von %s trägt den Durchlauf-Stempel dieses Relays — abgewiesen",
                      peer_ip or "?")
            bilanz.zaehlen("schleife")
            _audit("schleife_abgewiesen", subject=subject, mid=mid, extern=extern,
                   error="Durchlauf-Stempel dieses Relays bereits vorhanden")
            if test:
                testmail.merken(test, False, fehler="Mailschleife erkannt")
            return ende("554 5.4.6 Mailschleife erkannt: Die Nachricht lief schon durch dieses Relay",
                        bilanz.ABGEWIESEN, "Mailschleife")
        erledigt = direktweg.schon_uebergeben(schluessel)
        erledigt_klein = {e.lower() for e in erledigt}     # der Vermerk kennt die Schreibweise der ersten Übergabe
        offen = [r for r in eindeutig if r.lower() not in erledigt_klein]
        # Wiederholung nach einer Zeitüberschreitung nach DATA: Es wird WIEDER an Exchange übergeben (Mailverlust
        # wiegt schwerer als eine seltene Doppelzustellung); hier nur Protokoll und Zähler.
        unsicher = direktweg.vermutlich_uebergeben(schluessel)
        for r in eindeutig:
            if r in unsicher and r in offen:
                log.warning("Wiederholung nach Zeitüberschreitung nach DATA am %s: mögliche Doppelzustellung an %s",
                            unsicher[r], r)
                bilanz.zaehlen("zeit_nach_data")
        # Post aus Exchange Online geht nie dorthin zurück: alles Direktversand, Domänenrouten gelten nicht.
        direkt, ueber_exo = (list(offen), []) if exo else direktweg.aufteilen(offen)
        for r in eindeutig:
            if r.lower() in erledigt_klein:
                bil.buche(r, bilanz.ZUGESTELLT, "früher übergeben")
        if erledigt:
            log.info("Wiederholung: %s schon übergeben, nicht noch einmal", sorted(erledigt))
        teile = []
        fest: dict[str, tuple] = {}
        vorlaeufig: dict[str, tuple] = {}

        def auswerten(empfaenger: list[str], z: dict) -> None:
            ab = (z or {}).get("abgelehnt") or {}
            for r in empfaenger:
                a = ab.get(r.lower())
                if a is None:
                    bil.buche(r, bilanz.ZUGESTELLT)
                elif 500 <= a[0] < 600:
                    bil.buche(r, bilanz.ABGEWIESEN, f"{a[0]} {a[1]}"[:200])
                    fest[r.lower()] = a
                else:                                   # 4xx — und alles Unbekannte: lieber wiederholen
                    bil.buche(r, bilanz.ZURUECKGEHALTEN, f"{a[0]} {a[1]}"[:200])
                    vorlaeufig[r.lower()] = a

        def fertige() -> list[str]:
            return [r for r in eindeutig if bil.ergebnis(r) in (bilanz.ZUGESTELLT, bilanz.ABGEWIESEN)]

        weg = "Direktversand"
        try:
            # smtplib blockiert — nicht auf der Ereignisschleife des Listeners.
            if direkt:
                # Post aus Exchange Online wird nur für Domänen des eigenen Mandanten signiert.
                grenze = {"signieren_fuer": smtp_relay._eigene_domaenen()} if exo else {}
                z = await arbeiter_pool.ausfuehren(direktweg.senden, sender, direkt, inhalt, **grenze) or {}
                teile.append(z)
                auswerten(direkt, z)
                direktweg.uebergeben_merken(schluessel, [r for r in direkt
                                                         if bil.ergebnis(r) != bilanz.ZURUECKGEHALTEN], erkennbar=erkennbar)
            weg = "Rückweg zu Exchange"
            if ueber_exo:
                z = await arbeiter_pool.ausfuehren(smarthost.send, sender, ueber_exo,
                                                   _received_header(peer_ip, tls) + exo_quelle.schleifen_kopf() + raw) or {}
                teile.append(z)
                auswerten(ueber_exo, z)
                # Sofort merken, nicht erst nach der Quittung ans Gerät: Wird das Relay dazwischen beendet,
                # wiederholt das Gerät und die Nachricht geht nicht noch einmal an Exchange Online.
                direktweg.uebergeben_merken(schluessel, [r for r in ueber_exo
                                                         if bil.ergebnis(r) != bilanz.ZURUECKGEHALTEN], erkennbar=erkennbar)
        except Exception as exc:                              # noqa: BLE001
            if isinstance(exc, smarthost.ZeitueberschreitungNachDaten):
                # Das Gerät bekommt 451 und wiederholt; die Wiederholung geht wieder an Exchange, der Fall wird nur vermerkt.
                direktweg.uebergeben_merken(schluessel, list(ueber_exo), vermutlich=exc.zeit, erkennbar=erkennbar)
            log.warning("Zustellung fehlgeschlagen (%s) von %s an %s: %s", weg, sender,
                        ", ".join(recipients[:3]), exc)
            import netzfehler
            _audit("relay_fehler", subject=subject, mid=mid, error=netzfehler.text(exc)[:300], extern=extern)
            if test:
                testmail.merken(test, False, fehler=f"{weg}: {exc}"[:400])
            # 4xx: Das Gerät soll es erneut versuchen. Die Post ist NICHT (ganz)
            # angenommen — lieber ein Wiederversuch als ein stiller Verlust.
            if weg == "Direktversand":
                return ende("451 4.4.1 Übergabe an den Direktversand fehlgeschlagen, bitte erneut versuchen",
                            bilanz.ZURUECKGEHALTEN, "Direktversand gescheitert")
            return ende("451 4.4.1 Zustellung an Exchange Online fehlgeschlagen, bitte erneut versuchen",
                        bilanz.ZURUECKGEHALTEN, "Rückweg zu Exchange gescheitert")
        zustellung = {k: " · ".join(z.get(k, "") for z in teile if z.get(k)) for k in ("ziel", "antwort")}

        if vorlaeufig:
            # Einige nahmen die Ziele nicht an, vorläufig: Das Gerät wiederholt, die schon fertigen
            # Empfänger (zugestellt oder endgültig abgewiesen) werden gemerkt und nicht noch einmal bedient.
            direktweg.uebergeben_merken(schluessel, fertige(), erkennbar=erkennbar)
            if fest:
                await asyncio.to_thread(self._ablehnung_melden, sender, fest, inhalt, quelle())
            _audit("relay_zurueckgehalten", subject=subject, mid=mid, extern=extern,
                   error="; ".join(f"{r} → {c} {t}" for r, (c, t) in vorlaeufig.items())[:300])
            if test:
                testmail.merken(test, False, fehler="Empfänger vorläufig abgelehnt: " + ", ".join(vorlaeufig))
            return ende("451 4.4.1 Ein Empfänger wurde vorläufig abgelehnt, bitte erneut versuchen")
        if fest and not any(bil.ergebnis(r) == bilanz.ZUGESTELLT for r in eindeutig):
            # Niemand hat die Post bekommen, jeder Empfänger endgültig abgelehnt: Antwort im Dialog
            # statt eines Berichts; das Gerät erfährt es sofort.
            ablehnung.audit(sender, fest, inhalt, quelle=quelle())
            bilanz.zaehlen("abgewiesen", len(fest))
            direktweg.uebergeben_vergessen(schluessel)
            _audit("relay_abgelehnt", subject=subject, mid=mid, extern=extern,
                   error="; ".join(f"{r} → {c} {t}" for r, (c, t) in fest.items())[:300])
            if test:
                testmail.merken(test, False, fehler=("Alle Empfänger abgelehnt: " + "; ".join(f"{r} → {c} {t}" for r, (c, t) in fest.items()))[:400])
            return ende("550 5.1.1 Alle Empfänger wurden abgelehnt: " + ", ".join(sorted(fest))[:200])
        direktweg.uebergeben_abschliessen(schluessel, erkennbar=erkennbar)
        if fest:
            await asyncio.to_thread(self._ablehnung_melden, sender, fest, inhalt, quelle())

        if exo:
            bilanz.zaehlen("exo_angenommen")
        elif ident:
            pass                                              # Zählung je Identität über das Protokoll (quelle 587:<login>)
        elif test:
            # Keine Gerätezähler: Die Testmail kam nicht vom Gerät, sie galt nur seinen Regeln.
            testmail.merken(test, True, antwort=zustellung.get("antwort", ""), ziel=zustellung.get("ziel", ""))
        else:
            relay_hosts.merke_zustellung(peer_ip, tls=tls)
        _audit("relay", subject=subject, mid=mid, extern=extern,
               error=None if offen else "Wiederholung derselben Mail: schon zugestellt, nicht noch einmal übergeben")
        log.info("SMTP-Relay: %s → %s (von %s)", sender, ", ".join(recipients[:3]), peer_ip)
        return ende("250 OK")

    @staticmethod
    def _ablehnung_melden(sender: str, fest: dict, inhalt: bytes, peer_ip: str) -> None:
        """Audit je abgewiesenem Empfänger und höchstens ein Bericht an den Absender (ablehnung.py).
        Der Bericht geht den normalen Weg: Absender intern → Exchange, sonst Direktversand."""
        import ablehnung
        import direktweg

        def senden(bericht: bytes, an: str) -> None:
            direkt, exo = direktweg.aufteilen([an])
            z = direktweg.senden("", [an], bericht) if direkt else smarthost.send("", [an], bericht)
            if z.get("abgelehnt"):
                raise RuntimeError(f"Bericht von {an} abgelehnt: {z['abgelehnt']}")
        ablehnung.behandeln(sender, fest, inhalt, senden, quelle=peer_ip)
