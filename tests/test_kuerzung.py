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


# /einrichtung hat seit den Kurzfassungen der Hinweise (Langfassung in docs/hintergruende.md) keinen
# gekürzten Text mehr; es bleibt die Prüfung, dass nichts angeschnitten ist.
@pytest.mark.parametrize("pfad, mindestens", [("/einrichtung", 0), ("/einstellungen", 2)])
def test_gekuerzter_text_ohne_angeschnittene_zeile(anlage, einstellungen, pfad, mindestens):
    einstellungen["PUBLIC_HOSTNAME"] = "relay.firma-mit-langem-namen.de"
    einstellungen["SETUP_COMPLETE"] = False
    alle_reiter = "(document.querySelectorAll('.reiter-fenster').forEach(f => f.hidden = false), true)"   # versteckte Reiter messen 0
    alle_reiter += (" && (document.querySelectorAll('details').forEach(d => d.open = true),"
                    " document.querySelectorAll('[data-braucht-direktversand]').forEach(k => k.hidden = false), true)")
    m = _messen(pfad, 1366, alle_reiter + " && document.readyState === 'complete'", _ANGESCHNITTEN)
    assert m["gekuerzt"] >= mindestens, m
    assert not m["funde"], m["funde"]
