"""Release von Hand für einen vorhandenen Tag (workflow_dispatch).

Anlass 02.12.2026: GitHub Actions hatte eine Störung, der Tag v0.2.69-beta war gepusht, aber kein
Release-Lauf startete. Den Tag zu löschen und neu zu pushen wäre destruktiv (Kunden könnten ihn
schon geholt haben). Stattdessen: gh workflow run release.yml -f tag=<Tag>. Rot, wenn
  * der Handstart oder seine Eingabe `tag` fehlt,
  * ein Checkout nicht GENAU den Tag holt (beim Handstart wäre github.ref sonst main),
  * irgendwo noch GITHUB_REF_NAME steht (beim Handstart „main“, nicht der Tag).
"""
import re
from pathlib import Path

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml"


def test_handstart_mit_tag():
    text = WF.read_text(encoding="utf-8")
    kopf = text.split("\njobs:", 1)[0]
    assert re.search(r"workflow_dispatch:\s*\n\s+inputs:\s*\n\s+tag:", kopf), "Handstart mit Eingabe tag fehlt"
    assert "TAG: ${{ inputs.tag || github.ref_name }}" in kopf


def test_jeder_checkout_holt_den_tag():
    text = WF.read_text(encoding="utf-8")
    zeilen = text.splitlines()
    checkouts = [i for i, z in enumerate(zeilen) if "uses: actions/checkout" in z]
    assert checkouts, "kein Checkout gefunden"
    for i in checkouts:
        folge = "\n".join(zeilen[i + 1:i + 3])
        assert "ref: refs/tags/${{ inputs.tag || github.ref_name }}" in folge, f"Zeile {i + 1}: {folge!r}"


def test_kein_github_ref_name_in_schritten():
    assert "GITHUB_REF_NAME" not in WF.read_text(encoding="utf-8")


def test_handstart_bricht_ab_wenn_es_das_release_schon_gibt():
    """Ein alter Tag von Hand setzte sonst die Abbild-Tags stable/beta zurück (Downgrade)."""
    text = WF.read_text(encoding="utf-8")
    pakete = text.split("\n  pakete:", 1)[1].split("\n  offline:", 1)[0]
    schritt = pakete.split("Handstart nur für einen Tag ohne Release", 1)[1].split("- name:", 1)[0]
    assert "github.event_name == 'workflow_dispatch'" in schritt
    assert 'gh release view "$TAG"' in schritt and "exit 1" in schritt
    assert pakete.index("Handstart nur für einen Tag ohne Release") < pakete.index("release.py kanal")
