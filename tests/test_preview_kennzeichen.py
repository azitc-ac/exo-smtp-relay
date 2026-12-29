"""„Vorschau“: eine Liste, ein Abzeichen. Was in der Liste steht, ist in der Oberfläche gekennzeichnet, und umgekehrt."""
import re
from pathlib import Path

import pytest

import preview_kennzeichen as pk
from preview_marke import HINWEIS

VORLAGEN = Path(__file__).resolve().parent.parent / "app" / "webui" / "templates"
TEXTE = {p.name: p.read_text("utf-8") for p in VORLAGEN.glob("*.html")}


def test_jede_kennung_der_liste_ist_gekennzeichnet_und_keine_andere():
    benutzt = {k for t in TEXTE.values() for k in re.findall(r"preview_(?:marke|hinweis)\('([^']+)'\)", t)}
    assert not set(pk.PREVIEW) & pk.ERPROBT
    assert set(pk.PREVIEW) - benutzt == set(), "in der Liste, aber in der Oberfläche nicht gekennzeichnet"
    assert benutzt - set(pk.PREVIEW) - pk.ERPROBT == set(), "gekennzeichnet, aber nicht in der Liste"


def test_kein_abzeichen_von_hand():
    fund = [f"{n}: {m}" for n, t in TEXTE.items()
            for m in re.findall(r">\s*(PREVIEW|Preview|Vorschau|Beta|BETA)\s*</span>|(?:\(| )in Erprobung", t)]
    assert not fund, fund


def test_erprobt_heisst_ohne_abzeichen(monkeypatch):
    assert ">Vorschau<" in pk.marke("dkim") and HINWEIS in pk.hinweis("dkim")
    monkeypatch.setattr(pk, "ERPROBT", frozenset({"dkim"}))
    assert pk.marke("dkim") == "" and pk.hinweis("dkim") == ""
    with pytest.raises(KeyError):
        pk.marke("gibt-es-nicht")


def test_nutzer_lesen_vorschau_statt_preview():
    """Sichtbarer Text der Oberfläche ist deutsch. Bezeichner im Code dürfen „preview“ heißen."""
    import re
    from pathlib import Path
    app = Path(pk.__file__).parent
    fund = [f"{p.name}: {m}" for p in (*app.rglob("*.html"), *app.rglob("*.py"))
            for m in re.findall(r"[>„ (]Preview[<“ .,):]", p.read_text(encoding="utf-8"))]
    assert not fund, fund
