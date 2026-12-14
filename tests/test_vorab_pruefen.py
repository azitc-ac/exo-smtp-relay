"""Das Vorab-Skript führt jeden Prüfschritt des Jobs „Tests und Prüfskripte“ aus ci.yml aus: Wer in der CI einen
Schritt mit einem Prüfwerkzeug oder -skript ergänzt, muss ihn auch in tools/vorab_pruefen.sh aufnehmen."""
import re
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
CI = (WURZEL / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
SKRIPT = (WURZEL / "tools" / "vorab_pruefen.sh").read_text(encoding="utf-8")


def _job_tests_und_pruefskripte():
    teil = CI.split("name: Tests und Prüfskripte", 1)[1]
    return re.split(r"\n  [a-z0-9-]+:\n    name:", teil, maxsplit=1)[0]


def test_jedes_pruefwerkzeug_der_ci_steht_im_vorab_skript():
    job = _job_tests_und_pruefskripte()
    erwartet = set(re.findall(r"tools/[a-z_]+\.(?:py|js)", job))
    erwartet |= {"bandit", "ruff", "pip_audit"}
    fehlen = sorted(e for e in erwartet if e not in SKRIPT)
    assert not fehlen, f"In ci.yml, aber nicht in tools/vorab_pruefen.sh: {fehlen}"


def test_vorab_skript_wertet_exit_codes_aus():
    assert 'code=$?' in SKRIPT and 'exit "$rot"' in SKRIPT
