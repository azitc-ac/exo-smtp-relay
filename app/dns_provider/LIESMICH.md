# DNS-Provider-Katalog

Der Katalog (`*.py` in diesem Ordner) hängt nicht von der übrigen Anwendung ab.

| Datei | Inhalt |
|---|---|
| `KATALOG_VERSION` | Fassung + SHA-256 je `*.py` (LF-normalisiert) |
| `FASSUNGEN` | Register: jede je veröffentlichte Fassung mit Fingerabdruck, nur anhängen |

Zum Katalog gehört die Anleitung `docs/azure-dns.md` (Azure DNS vorbereiten).

## Nach einer Änderung an einer `*.py`

1. Fassung hochzählen (SemVer: Fehlerbehebung `1.0.x`, neuer Provider/neue
   Funktion `1.x.0`, inkompatible Schnittstelle `x.0.0`).
2. Manifest neu schreiben, aus `app/` heraus:

       python -m dns_provider schreiben 1.0.1
       python -m dns_provider pruefen

3. Tests laufen lassen: `pytest tests/test_dns01_provider.py -k katalog`.
   Der Test `test_katalog_fassung_im_register` wird rot und nennt die Zeile,
   die in `FASSUNGEN` **angehängt** wird (`1.0.1  <fingerabdruck>`).

## Was die Tests verhindern

- Datei geändert, Manifest nicht neu geschrieben → `test_manifest_passt_zum_inhalt`.
- Manifest neu geschrieben, Fassung aber nicht angehoben (oder eine alte
  Fassung mit neuem Inhalt) → `test_katalog_fassung_im_register`.
- Eine Zeile in `FASSUNGEN` nachträglich umgeschrieben, oder eine früher
  committete Fassung trägt heute anderen Inhalt → `test_katalog_fassungen_wie_in_der_historie`
  (braucht die Git-Historie; im flachen CI-Checkout prüft er nur, was da ist).
- Fremde Importe, fehlender Lizenzkopf, Datei nicht im Paket → die übrigen
  `test_katalog_*`/`test_lizenzkopf_*` in `tests/test_dns01_provider.py`.
