"""Gekürzte Erklärtexte (zwei Zeilen, „mehr“): Aus der verborgenen dritten Zeile darf nichts in den
sichtbaren Bereich ragen — sonst stehen Striche unter der zweiten Zeile (Hintergrund von <code>)."""
import pytest

from test_layout_breite import _messen, anlage  # noqa: F401  (Fixture)

_ANGESCHNITTEN = """async () => {
  const hints = [...document.querySelectorAll('.hint')];
  for (const h of hints) { h.scrollIntoView(); await new Promise(r => requestAnimationFrame(r)); }
  await new Promise(r => setTimeout(r, 300));
  const zu = [...document.querySelectorAll('.hint[data-clamp="zu"]')];
  const funde = [];
  for (const h of zu) {
    const unten = h.getBoundingClientRect().bottom;
    for (const el of h.querySelectorAll('*')) {
      for (const r of el.getClientRects()) {
        if (r.top < unten - 0.5 && r.bottom > unten + 0.5)
          funde.push(el.tagName + ' „' + el.textContent.slice(0, 30) + '“ in „' + h.textContent.trim().slice(0, 40) + '“');
      }
    }
  }
  return {gekuerzt: zu.length, funde};
}"""


@pytest.mark.parametrize("pfad", ["/einrichtung", "/einstellungen"])
def test_gekuerzter_text_ohne_angeschnittene_zeile(anlage, einstellungen, pfad):
    einstellungen["PUBLIC_HOSTNAME"] = "relay.firma-mit-langem-namen.de"
    einstellungen["SETUP_COMPLETE"] = False
    m = _messen(pfad, 1366, "document.readyState === 'complete'", _ANGESCHNITTEN)
    assert m["gekuerzt"] >= 2, m
    assert not m["funde"], m["funde"]
