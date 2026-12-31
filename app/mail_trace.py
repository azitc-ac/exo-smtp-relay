"""Trace-ID pro Mail — alle Log-Zeilen einer SMTP-Transaktion bekommen
denselben "[mail:xxxxxxxx]"-Prefix (analog zu den ACME-Flow-IDs).

Suche nach der ID in der Protokoll-Suche liefert das komplette Bild einer
Nachricht über alle Module hinweg (Handler, Signatur, S/MIME, Reinject …),
ohne dass die einzelnen Log-Aufrufe angefasst werden müssen: Ein
logging.Filter auf den Root-Handlern injiziert den Prefix, solange die
contextvar gesetzt ist. contextvars sind asyncio-Task-lokal — parallele
SMTP-Transaktionen bekommen dadurch getrennte IDs.
"""
import contextvars
import logging
import uuid

_current: contextvars.ContextVar[str] = contextvars.ContextVar("mail_trace_id", default="")
# Volle Kennung (32 Hex) für alles, was Zeilen verschiedener Tabellen einer Mail zuordnet (mail_log ↔ zustellung,
# Warteschlange). Die 8 Zeichen im Protokoll reichen zum Suchen, als Schlüssel nicht: Bei 32 Bit gibt es ab einigen
# hunderttausend aufbewahrten Mails Doppelte, und eine Zuordnung über sie träfe dann auch Zeilen einer anderen Mail.
_lang: contextvars.ContextVar[str] = contextvars.ContextVar("mail_kennung", default="")


def new_trace() -> str:
    """Neue Kennung für die aktuelle Transaktion setzen (Aufruf in handle_DATA). → die kurze fürs Protokoll."""
    return setzen(uuid.uuid4().hex)


def setzen(kennung: str) -> str:
    """Volle Kennung setzen; die kurze ist ihr Anfang. Leer setzt beide zurück."""
    _lang.set(kennung)
    _current.set(kennung[:8])
    return kennung[:8]


def get() -> str:
    """Kurze Kennung (8 Zeichen) fürs Protokoll."""
    return _current.get()


def lang() -> str:
    """Volle Kennung (32 Zeichen) als Schlüssel zwischen Tabellen."""
    return _lang.get()


class TraceFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        tid = _current.get()
        if tid:
            msg = record.msg if isinstance(record.msg, str) else str(record.msg)
            if not msg.startswith("[mail:") and not msg.startswith("[acme:"):
                record.msg = f"[mail:{tid}] {msg}"
        return True


def install() -> None:
    """Filter auf alle Root-Handler legen — nach log_manager.setup() aufrufen."""
    f = TraceFilter()
    for h in logging.getLogger().handlers:
        h.addFilter(f)
