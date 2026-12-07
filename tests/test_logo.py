"""Das Zeichen des Relays: Anmeldebild und Favicon, offline, auf jeder Seite, im Paket.

Motiv: drei graue Winkel unten (rein), der Umschlag, ein grüner Winkel oben (raus). Siegel, Schloss und Unterschrift gehören nicht dazu."""
import re
from pathlib import Path

from test_oberflaeche import _anmelden, client  # noqa: F401  (Fixture)

WURZEL = Path(__file__).resolve().parent.parent
STATIC = WURZEL / "app" / "webui" / "static"
LOGO = STATIC / "login-logo.svg"
FAVICON = STATIC / "favicon.svg"


def abweichungen(svg: str) -> list[str]:
    fehler = []
    if re.sub(r"https?://www\.w3\.org/2000/svg", "", svg).count("http"):
        fehler.append("lädt etwas nach")
    if "M92,240 L108,222 L124,240" not in svg and "M8,63 L15,56 L22,63" not in svg:
        fehler.append("graue Winkel fehlen")
    if "#22c55e" not in svg and "#16a34a" not in svg:
        fehler.append("grüner Pfeil fehlt")
    if re.search(r"lockGrad|sealGrad|signature|Siegel|Schloss|Unterschrift", svg):
        fehler.append("Siegel, Schloss oder Unterschrift im Bild")
    return fehler


def test_logo_und_favicon_haben_das_motiv():
    assert abweichungen(LOGO.read_text(encoding="utf-8")) == []
    assert abweichungen(FAVICON.read_text(encoding="utf-8")) == []


def test_gegenprobe_abweichungen_werden_gefunden():
    logo = LOGO.read_text(encoding="utf-8")
    for alt, neu, was in [
        ('stroke="#22c55e"', 'stroke="#ff0000"', "Pfeil"),
        ("M92,240 L108,222 L124,240", "M92,240 L108,222", "Winkel"),
        ("</svg>", '<circle id="Siegel"/></svg>', "Siegel"),
        ("<svg ", '<svg xmlns:x="http://example.org/x" ', "nachladen"),
    ]:
        assert alt in logo, f"Mutation {was} trifft nichts — Gegenprobe wertlos"
        assert abweichungen(logo.replace(alt, neu, 1)), f"{was}: unbemerkt"


def test_favicon_ist_flach():
    assert not re.search(r"Gradient|filter=|<filter", FAVICON.read_text(encoding="utf-8"))


def test_animation_ist_einmalig_und_respektiert_reduzierte_bewegung():
    svg = LOGO.read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in svg and ".post { display: none; }" in svg
    assert "infinite" not in svg
    # Reihenfolge: Winkel, kleine Umschläge, großer Umschlag, Pfeil
    i = [svg.index(m) for m in ("M92,240", 'id="p1"', 'fill="url(#e)"', 'M120,76')]
    assert i == sorted(i)


def test_jede_seite_bindet_das_favicon_ein(client):  # noqa: F811
    _anmelden(client)
    for pfad in ("/auth/login", "/", "/einstellungen"):
        r = client.get(pfad, follow_redirects=True)
        assert 'href="/static/favicon.svg' in r.text, pfad
    for datei in ("favicon.svg", "login-logo.svg"):
        r = client.get(f"/static/{datei}")
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")


def test_login_zeigt_das_neue_logo(client):  # noqa: F811
    assert "/static/login-logo.svg" in client.get("/auth/login").text


def test_logo_im_paket():
    import update_paket
    im_paket = {rel for _f, rel in update_paket._dateien(WURZEL)}
    assert {"app/webui/static/favicon.svg", "app/webui/static/login-logo.svg",
            "app/webui/templates/_favicon.html"} <= im_paket
