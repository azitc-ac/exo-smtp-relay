"""PowerShell aus einem Test starten und die Ausgabe lesbar zurückgeben.

`text=True` liest unter Windows in der ANSI-Codepage. PowerShell schreibt umgeleitete Ausgabe aber in der Codepage der
Konsole (OEM oder UTF-8), Umlaute stimmten dann nicht. Gelesen wird wie im Updater (update_tausch._ausgabe_text)."""
import subprocess


def ps_run(args, **kw):
    from update_tausch import _ausgabe_text
    for k in ("text", "encoding", "errors"):
        kw.pop(k, None)
    kw["capture_output"] = True
    r = subprocess.run(args, **kw)
    r.stdout, r.stderr = (_ausgabe_text(x).replace("\r\n", "\n") for x in (r.stdout, r.stderr))
    return r
