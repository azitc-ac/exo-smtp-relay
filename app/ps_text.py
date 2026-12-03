"""Werte in PowerShell-Skripttext einsetzen — ein Weg, immer als Literal.

WARUM
-----
Die Skripte für Exchange Online entstehen als Python-f-Strings. Ein roh
eingesetzter Einstellungswert (Gateway-Name, Mitgliederliste, Regelnamen) in
doppelten Anführungszeichen würde ausgewertet: PowerShell löst dort `$(...)` und
`$variable` auf; ein Gateway-Name mit `$(...)` liefe als Befehl, mit den Rechten
der Exchange-Anmeldung. Ein Apostroph in einfachen Anführungszeichen bräche das
Skript.

REGEL
-----
* Jeder Wert steht in EINFACHEN Anführungszeichen und geht durch `lit()`
  (bzw. `quoted()` / `array()`, die die Anführungszeichen mitliefern).
  In einfachen Anführungszeichen ist `'` das einzige Sonderzeichen.
* Zeilenumbrüche werden zu Leerzeichen, damit ein Wert keine Zeile einschiebt
  (auch nicht aus einem Kommentar heraus).
"""
from __future__ import annotations


def lit(wert) -> str:
    """Inhalt für `'…'` — ohne die Anführungszeichen selbst."""
    return str(wert or "").replace("\r", " ").replace("\n", " ").replace("'", "''")


def quoted(wert) -> str:
    """Vollständiges Single-Quote-Literal: `'…'`."""
    return "'" + lit(wert) + "'"


def kommentar(wert) -> str:
    """Für eine `#`-Kommentarzeile: nur ohne Zeilenumbruch."""
    return str(wert or "").replace("\r", " ").replace("\n", " ")


def array(werte) -> str:
    """PowerShell-Array aus Literalen: `@('a', 'b')`."""
    return "@(" + ", ".join(quoted(w) for w in werte) + ")"
