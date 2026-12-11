"""Direktversand und DKIM gibt es nur in der Docker-Variante.

Grund für die harte Sperre statt eines bloßen Hinweises: dkimpy und
pyspf liegen nur im Docker-Image (app/requirements-docker.lock, Quellpakete, beim Image-Bau
gebaut). Unter Windows gäbe ein erreichbarer Pfad zur Laufzeit einen ImportError statt
einer klaren Meldung.

Erzwungen an drei Stellen, alle über diese Datei:
  * Einstellungen: Schlüssel aus SCHLUESSEL werden außerhalb von Docker mit Klartext abgewiesen.
  * Codepfad: Wer dkim_signatur oder direktversand benutzt, ruft vorher `pruefen()`.
    tests/test_nur_docker.py prüft per AST, dass außer den gespiegelten Modulen selbst nur
    zugelassene Relay-Module sie importieren (ZUGELASSEN) und dass diese `pruefen()` rufen.
  * Oberfläche: der Punkt ist sichtbar, aber gesperrt, mit MELDUNG.
"""
from __future__ import annotations

MELDUNG = "Direkt- und Massenversand (mit DKIM) gibt es nur in der Docker-Variante."

# Einstellungen, die nur im Container einen Sinn haben (Präfixe und einzelne Schlüssel).
SCHLUESSEL_PRAEFIXE = ("DIREKT_", "DKIM_")
SCHLUESSEL: frozenset[str] = frozenset({"EXO_SMARTHOST_ANNAHME"})

# Relay-Module (nicht gespiegelt), die dkim_signatur/direktversand importieren dürfen — jedes
# davon muss nur_docker.pruefen() rufen. direktweg ist der einzige Anschluss des Direktversands
# und der DKIM-Verwaltung.
ZUGELASSEN: frozenset[str] = frozenset({"direktweg"})
GESPERRTE_MODULE = frozenset({"dkim_signatur", "direktversand", "direktversand_probe"})
# Importnamen der Pakete aus app/requirements-docker.lock (dkimpy, pyspf, dnspython).
BIBLIOTHEKEN = frozenset({"dkim", "spf", "dns"})


class NurDocker(RuntimeError):
    pass


def aktiv() -> bool:
    import aktualisierung
    return aktualisierung.betriebsart() == "docker"


def pruefen() -> None:
    if not aktiv():
        raise NurDocker(MELDUNG)


def betrifft(schluessel: str) -> bool:
    return schluessel in SCHLUESSEL or schluessel.startswith(SCHLUESSEL_PRAEFIXE)
