"""Jeder Versionseintrag im CHANGELOG sagt dem Betreiber, ob er etwas tun muss:
„Zu tun: …“ oder „Es ist nichts zu tun.“"""
import re
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"

# Ältere Einträge ohne diese Zeile. Die Liste darf nur kürzer werden.
ALTBESTAND: set[str] = set()


def _eintraege() -> dict[str, str]:
    teile = re.split(r"^## ", CHANGELOG.read_text(encoding="utf-8"), flags=re.M)[1:]
    return {t.split("\n", 1)[0].split(" — ")[0].strip(): t for t in teile}


def test_jeder_eintrag_sagt_ob_etwas_zu_tun_ist():
    ohne = [v for v, text in _eintraege().items()
            if "Es ist nichts zu tun." not in text and "Zu tun:" not in text and v not in ALTBESTAND]
    assert not ohne, f"ohne „Zu tun: …“ bzw. „Es ist nichts zu tun.“: {ohne}"


def test_altbestand_nur_was_wirklich_fehlt():
    eintraege = _eintraege()
    erledigt = [v for v in ALTBESTAND if v in eintraege
                and ("Es ist nichts zu tun." in eintraege[v] or "Zu tun:" in eintraege[v])]
    assert not erledigt, f"aus ALTBESTAND streichen: {erledigt}"
    assert ALTBESTAND <= set(eintraege), ALTBESTAND - set(eintraege)


def test_version_und_oberster_eintrag_stimmen_ueberein():
    """VERSION nennt die Fassung, die der oberste CHANGELOG-Eintrag beschreibt — sonst trüge ein
    Release den Text einer anderen Fassung (oder eine erhöhte Nummer ohne Eintrag bliebe liegen)."""
    version = (CHANGELOG.parent / "VERSION").read_text(encoding="utf-8").strip()
    oberster = next(iter(_eintraege()))
    assert oberster == version, f"VERSION {version}, oberster CHANGELOG-Eintrag {oberster}"
