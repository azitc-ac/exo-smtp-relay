"""Jeder Versionseintrag im CHANGELOG sagt dem Betreiber, ob er etwas tun muss:
„Zu tun: …“ oder „Es ist nichts zu tun.“"""
import re
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"

# Ältere Einträge ohne diese Zeile. Die Liste darf nur kürzer werden.
ALTBESTAND = {
    "0.2.67-beta", "0.2.60-beta", "0.2.59-beta", "0.2.58-beta", "0.2.57-beta", "0.2.56",
    "0.2.56-beta", "0.2.55-beta", "0.2.54-beta", "0.2.53-beta", "0.2.52-beta", "0.2.49-beta",
    "0.2.48-beta", "0.2.47-beta", "0.2.10", "0.2.8", "0.2.7", "0.2.6", "0.2.5", "0.2.0", "0.1.0",
}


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
