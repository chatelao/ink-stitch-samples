# Ink/Stitch Sticharten-Referenz — CI/CD PDF Pipeline

Dieses Repository enthält alle **18 Maschinenstickerei-Sticharten für Ink/Stitch** als eigenständige, standardkonforme SVG-Beispiele (`examples/01_*.svg` bis `examples/18_*.svg`) sowie eine vollständige **GitHub-Actions-CI/CD-Pipeline**, die:

1. Alle 18 SVG-Beispiele in 9 hochauflösende 3D-Vergleichskarten (`1400 × 740 px`) rendert (`scripts/render_stitches.py`).
2. Den effektiven SVG-Code direkt aus `examples/*.svg` liest (Single Source of Truth) und die Bilder verlustfrei als Base64-Data-URIs via WeasyPrint in `dist/inkstitch_sticharten_referenz.pdf` einbettet (`scripts/build_pdf.py`).
3. Das fertige PDF in einem geschlossenen Verifikations-Gate (`scripts/validate_pdf.py`) prüft:
   - XML- & Ink/Stitch-Namensraumprüfung aller 18 SVGs
   - Binäre `pypdf`-Prüfung der tatsächlich gezeichneten `/Do`-XObjects (`9/9` Bilder `>= 1000×500 px`, `0` Fehlericons `< 100 px`, `0` verwaiste Bildunterschriften)
   - Unabhängige Poppler-Prüfung (`pdfimages -list`, `>= 150 PPI`)
   - Vollständige Seitenrasterung via `pdftoppm -png -r 150`, OpenCV-Bildinhaltsprüfung & Erstellung von `dist/visual_verification_sheet.png`
4. Bei einem Git-Tag (`v*`) oder manuellem `workflow_dispatch` das verifizierte PDF samt `SHA256SUMS.txt` und `visual_verification_sheet.png` als **GitHub Release Asset** veröffentlicht.

## Repository-Struktur

```text
.
├── .github/workflows/build-release-pdf.yml   # GitHub Actions CI/CD + Release Workflow
├── data/stitches.json                        # Strukturierte Metadaten aller 18 Sticharten & 9 Karten
├── examples/
│   ├── 01_running_stitch.svg ... 05_manual_stitch.svg     # Kontur- & Linienstiche
│   ├── 06_satin_column.svg   ... 09_zigzag_satin.svg      # Satinstiche
│   └── 10_auto_fill.svg      ... 18_legacy_fill.svg       # Flächenfüllungen
├── scripts/
│   ├── procedural_3d_renderer.py             # Deterministischer 3D-Blinn-Phong-Fadenrenderer
│   ├── render_stitches.py                    # Dual-Engine-Orchestrator (native Ink/Stitch / procedural)
│   ├── build_pdf.py                          # HTML+Base64 -> WeasyPrint PDF-Generator
│   └── validate_pdf.py                       # Geschlossenes Binary-, Poppler- & pdftoppm-Gate
├── Makefile
├── requirements.txt
└── README.md
```

## Lokaler Build & Test

```bash
pip install -r requirements.txt
# Systempakete (Ubuntu/Debian): poppler-utils, libpango-1.0-0, libcairo2, fonts-dejavu-core
make all
```

## Release auf GitHub auslösen

1. Inhalt dieses ZIP-Archivs in ein GitHub-Repository pushen (`main`-Branch).
2. Einen Release-Tag setzen und pushen:
   ```bash
   git tag v1.0.0
   git push origin v1.0.0
   ```
3. Alternativ im GitHub-Tab **Actions → Build, Validate & Release Ink/Stitch PDF → Run workflow** manuell starten (`create_release: true`, `release_tag: v1.0.0`, `render_engine: auto | native | procedural`).
