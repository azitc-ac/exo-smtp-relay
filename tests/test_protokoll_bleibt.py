"""Das Protokoll liegt im Datenordner und übersteht den Neustart. Sonst ist es mit jedem Update weg, weil Docker den
Container neu anlegt."""
import ast
import os
import subprocess
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[1]
APP = WURZEL / "app"


def _start(daten: Path, zeile: str) -> None:
    """Ein eigener Prozess je Start, eingerichtet wie in main()."""
    code = ("import logging, sys; sys.path.insert(0, sys.argv[1]); logging.basicConfig(level=logging.INFO)\n"
            "import log_manager; log_manager.setup(retention_days=30, tz_name='UTC')\n"
            "logging.getLogger('probe').warning(sys.argv[2])")
    erg = subprocess.run([sys.executable, "-c", code, str(APP), zeile], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "DATA_DIR": str(daten)}, cwd=daten)
    assert erg.returncode == 0, erg.stderr[-800:]


def test_zeilen_ueberstehen_den_neustart(tmp_path):
    _start(tmp_path, "vor dem Neustart")
    _start(tmp_path, "nach dem Neustart")
    text = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "vor dem Neustart" in text and "nach dem Neustart" in text


def test_main_richtet_es_vor_allem_anderen_ein():
    haupt = next(n for n in ast.parse((APP / "main.py").read_text(encoding="utf-8")).body
                 if isinstance(n, ast.FunctionDef) and n.name == "main")
    rufe = [ast.unparse(n.func) for z in haupt.body for n in ast.walk(z) if isinstance(n, ast.Call)]
    assert "log_manager.setup" in rufe, "ohne diesen Aufruf ginge alles nur nach stdout"
    davor = set(rufe[:rufe.index("log_manager.setup")])
    assert not [r for r in davor if r.endswith((".start", "Thread")) or r == "asyncio.run"], davor


def test_compose_legt_den_datenordner_auf_den_host():
    zeilen = [z.split("#")[0].strip() for z in (WURZEL / "docker-compose.yml").read_text(encoding="utf-8").splitlines()]
    assert "- ./data:/app/data" in zeilen
