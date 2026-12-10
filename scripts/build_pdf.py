#!/usr/bin/env python3
"""Compile dist/inkstitch_sticharten_referenz.pdf from data/stitches.json,
examples/*.svg, and build/cards/*.png using Base64 data URIs + WeasyPrint."""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
from pathlib import Path
import weasyprint

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "stitches.json"
CARDS_DIR = ROOT / "build" / "cards"
DIST_DIR = ROOT / "dist"


def extract_inner_svg(svg_path: Path) -> str:
    """Extract the effective inner SVG markup (excluding XML decl, outer <svg>, and <title>)."""
    raw = svg_path.read_text(encoding="utf-8")
    raw = re.sub(r"<\?xml[^>]*\?>\s*", "", raw)
    m = re.search(r"<svg[^>]*>(.*)</svg>", raw, flags=re.DOTALL)
    inner = m.group(1) if m else raw
    inner = re.sub(r"\s*<title>.*?</title>\s*", "\n", inner, flags=re.DOTALL)
    lines = [line for line in inner.splitlines() if line.strip()]
    min_indent = min((len(line) - len(line.lstrip(" ")) for line in lines), default=0)
    return "\n".join(line[min_indent:] for line in lines).strip()


def img_to_b64(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"Missing rendered card image: {path}")
    return base64.b64encode(path.read_bytes()).decode("ascii")


def render_table(stitches: list[dict]) -> str:
    trs = []
    for st in stitches:
        svg_snippet = extract_inner_svg(ROOT / st["svg_file"])
        trs.append(
            f"""
            <tr>
              <td class="col-name">
                <div class="stitch-de">{html.escape(st['de'])}</div>
                <div class="stitch-en">{html.escape(st['en'])}</div>
                <div class="stitch-desc">{html.escape(st['desc'])}</div>
                <div class="stitch-file">{html.escape(st['svg_file'])}</div>
              </td>
              <td class="col-gui">{st['gui']}</td>
              <td class="col-code"><pre class="svg-code">{html.escape(svg_snippet)}</pre></td>
            </tr>
            """
        )
    return f"""
    <table class="stitch-table">
      <thead>
        <tr>
          <th style="width:24%">Stichart</th>
          <th style="width:31%">Umsetzung im Inkscape / Ink/Stitch GUI</th>
          <th style="width:45%">Effektiver SVG-Code</th>
        </tr>
      </thead>
      <tbody>{''.join(trs)}</tbody>
    </table>
    """


def render_figure(card: dict) -> str:
    b64 = img_to_b64(CARDS_DIR / card["file"])
    cap = html.escape(card["caption"])
    return f"""
    <figure class="stitch-figure">
      <img src="data:image/png;base64,{b64}" alt="{cap}" />
      <figcaption>{cap}</figcaption>
    </figure>
    """


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Ink/Stitch PDF reference.")
    parser.add_argument("--version", default=os.environ.get("RELEASE_VERSION", "dev"))
    parser.add_argument("--output", default=str(DIST_DIR / "inkstitch_sticharten_referenz.pdf"))
    args = parser.parse_args()

    meta = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    cards_by_idx = {c["index"]: c for c in meta["cards"]}

    sections_html = []
    for idx, cat in enumerate(meta["categories"]):
        pb = ' class="page-break"' if idx > 0 else ""
        figs = "\n".join(render_figure(cards_by_idx[ci]) for ci in cat["cards"])
        sections_html.append(
            f"""
            <h2{pb}>{html.escape(cat['title'])}</h2>
            <p class="section-lead">{cat['lead']}</p>
            {render_table(cat['stitches'])}
            {figs}
            """
        )

    doc = meta["document"]
    version_escaped = html.escape(args.version)

    html_doc = f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8" />
<title>{html.escape(doc['title'])}</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 15mm 14mm 17mm 14mm;
    @bottom-left {{
      content: "{doc['footer']} ({version_escaped})";
      font-family: "Google Sans", "DejaVu Sans", "Liberation Sans", sans-serif;
      font-size: 8pt;
      color: #64748b;
      border-top: 0.6pt solid #cbd5e1;
      padding-top: 4pt;
      white-space: nowrap;
      vertical-align: top;
    }}
    @bottom-center {{
      content: "";
      border-top: 0.6pt solid #cbd5e1;
      padding-top: 4pt;
    }}
    @bottom-right {{
      content: "Seite " counter(page) " von " counter(pages);
      font-family: "Google Sans", "DejaVu Sans", "Liberation Sans", sans-serif;
      font-size: 8pt;
      color: #64748b;
      border-top: 0.6pt solid #cbd5e1;
      padding-top: 4pt;
      white-space: nowrap;
      vertical-align: top;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Google Sans", "DejaVu Sans", "Liberation Sans", sans-serif;
    font-size: 8.6pt;
    line-height: 1.4;
    color: #0f172a;
    margin: 0;
  }}
  .hero {{
    border-left: 4pt solid #1e3a8a;
    padding: 4pt 0 4pt 12pt;
    margin-bottom: 11pt;
  }}
  .kicker {{
    font-size: 7.4pt;
    font-weight: 700;
    letter-spacing: 0.12em;
    color: #1e40af;
    text-transform: uppercase;
    margin-bottom: 3pt;
  }}
  h1 {{ font-size: 16.5pt; line-height: 1.18; color: #0f172a; margin: 0 0 4pt 0; }}
  .subtitle {{ font-size: 9pt; color: #475569; margin: 0; }}
  .intro-box {{
    background: #f8fafc;
    border: 0.75pt solid #e2e8f0;
    border-radius: 5pt;
    padding: 8pt 10pt;
    margin-bottom: 11pt;
  }}
  .intro-box p {{ margin: 0 0 6pt 0; }}
  .ns-label {{ font-size: 7.7pt; font-weight: 700; color: #334155; margin-bottom: 3pt; }}
  pre.ns-code {{
    font-family: "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 7.4pt;
    line-height: 1.35;
    background: #0f172a;
    color: #e2e8f0;
    padding: 6.5pt 9pt;
    border-radius: 4pt;
    margin: 0;
    white-space: pre-wrap;
  }}
  h2 {{
    font-size: 11.8pt;
    color: #1e3a8a;
    border-bottom: 1.4pt solid #1e3a8a;
    padding-bottom: 3pt;
    margin: 12pt 0 6pt 0;
    break-after: avoid;
    page-break-after: avoid;
  }}
  .section-lead {{
    font-size: 8.4pt;
    color: #334155;
    margin: 0 0 7pt 0;
    break-after: avoid;
    page-break-after: avoid;
  }}
  table.stitch-table {{
    width: 100%;
    border-collapse: collapse;
    margin-bottom: 9pt;
    table-layout: fixed;
  }}
  table.stitch-table thead {{ display: table-header-group; }}
  table.stitch-table th {{
    background: #1e293b;
    color: #ffffff;
    font-size: 7.9pt;
    font-weight: 700;
    text-align: left;
    padding: 5pt 6pt;
    border: 0.6pt solid #1e293b;
  }}
  table.stitch-table tr {{ break-inside: avoid; page-break-inside: avoid; }}
  table.stitch-table td {{
    vertical-align: top;
    padding: 4.8pt 5.8pt;
    border: 0.6pt solid #cbd5e1;
    font-size: 7.9pt;
    line-height: 1.34;
  }}
  table.stitch-table tbody tr:nth-child(even) td {{ background: #f8fafc; }}
  .stitch-de {{ font-weight: 700; color: #0f172a; font-size: 8.4pt; }}
  .stitch-en {{ font-size: 7.3pt; font-weight: 600; color: #1d4ed8; margin-bottom: 2.5pt; }}
  .stitch-desc {{ font-size: 7.5pt; color: #475569; margin-bottom: 3pt; }}
  .stitch-file {{ font-family: "DejaVu Sans Mono", monospace; font-size: 6.4pt; color: #64748b; }}
  pre.svg-code {{
    font-family: "DejaVu Sans Mono", "Liberation Mono", monospace;
    font-size: 6.5pt;
    line-height: 1.28;
    background: #f1f5f9;
    border: 0.5pt solid #cbd5e1;
    border-radius: 3pt;
    padding: 4pt 5pt;
    margin: 0;
    color: #0f172a;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }}
  code {{
    font-family: "DejaVu Sans Mono", monospace;
    font-size: 7.3pt;
    background: #e2e8f0;
    padding: 0.5pt 2.5pt;
    border-radius: 2pt;
  }}
  figure.stitch-figure {{
    margin: 7pt 0 9pt 0;
    padding: 6pt;
    border: 0.75pt solid #cbd5e1;
    border-radius: 5pt;
    background: #ffffff;
    break-inside: avoid;
    page-break-inside: avoid;
    text-align: center;
  }}
  figure.stitch-figure img {{
    display: block;
    width: 100%;
    height: auto;
    max-height: 98mm;
    object-fit: contain;
    margin: 0 auto 4pt auto;
  }}
  figure.stitch-figure figcaption {{
    font-size: 7.9pt;
    font-weight: 600;
    color: #334155;
    text-align: left;
    padding: 2pt 3pt 0 3pt;
    border-top: 0.5pt solid #e2e8f0;
  }}
  .notes-table {{ width: 100%; border-collapse: collapse; margin-top: 6pt; }}
  .notes-table th {{ background: #1e3a8a; color: #fff; font-size: 7.9pt; padding: 5pt 7pt; text-align: left; border: 0.6pt solid #1e3a8a; }}
  .notes-table td {{ padding: 5pt 7pt; border: 0.6pt solid #cbd5e1; font-size: 8pt; vertical-align: top; }}
  .notes-table tr:nth-child(even) td {{ background: #f8fafc; }}
  .page-break {{ break-before: page; page-break-before: always; }}
</style>
</head>
<body>
  <div class="hero">
    <div class="kicker">Technische Referenz &middot; Maschinenstickerei &middot; Build {version_escaped}</div>
    <h1>{html.escape(doc['title'])}</h1>
    <p class="subtitle">{html.escape(doc['subtitle'])}</p>
  </div>

  <div class="intro-box">
    <p>Ink/Stitch interpretiert Standard-SVG-Elemente anhand ihrer Stilattribute (Kontur vs. Füllung, Strichmuster) sowie spezieller XML-Attribute im Namensraum <code>inkstitch</code>. Sämtliche 18 SVG-Beispiele liegen ausführbar im Verzeichnis <code>examples/</code> dieses Repositories und werden in der CI/CD-Pipeline automatisch gerendert, verifiziert und eingebettet.</p>
    <div class="ns-label">Erforderlicher SVG-Namensraum für den direkten Code-Export</div>
    <pre class="ns-code">&lt;svg xmlns="http://www.w3.org/2000/svg"
     xmlns:inkstitch="http://inkstitch.org/namespace"
     width="100mm" height="100mm" viewBox="0 0 100 100"&gt;</pre>
  </div>

  {''.join(sections_html)}

  <h2>4. Zusammenfassung &amp; Regeln für die SVG-Generierung</h2>
  <table class="notes-table">
    <thead>
      <tr>
        <th style="width:26%">Regel / Aspekt</th>
        <th style="width:74%">Technische Vorgabe für produktive Ink/Stitch-SVGs</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td><strong>Kontur vs. Füllung trennen</strong></td>
        <td>Ein SVG-Element mit sowohl <code>fill</code> als auch <code>stroke</code> wird von Ink/Stitch doppelt gestickt (zuerst Fläche, danach Kontur). Füllung und Umrandung stets als getrennte Pfade anlegen.</td>
      </tr>
      <tr>
        <td><strong>Reale Maßeinheiten</strong></td>
        <td>Im <code>&lt;svg&gt;</code>-Wurzelelement reale Millimeter verwenden (<code>width="100mm" height="100mm" viewBox="0 0 100 100"</code>), damit 1 SVG-Einheit exakt 1&nbsp;mm auf der Stickmaschine entspricht.</td>
      </tr>
      <tr>
        <td><strong>Geradstich-Trigger</strong></td>
        <td>Ohne <code>stroke-dasharray</code> (oder explizites <code>inkstitch:stroke_method="running_stitch"</code>) interpretiert Ink/Stitch eine einfache Kontur standardmäßig als Zick-Zack-Stich.</td>
      </tr>
      <tr>
        <td><strong>Guided Fill Hinweis</strong></td>
        <td>Ab Ink/Stitch v3.x wird die Führungslinie im GUI über <em>Befehle → Führungslinie</em> (SVG-Symbol <code>#inkstitch_guide_line</code>) verknüpft; im reinen XML-Beispiel ist die Linie zusätzlich per <code>inkstitch:guide_line="True"</code> markiert.</td>
      </tr>
    </tbody>
  </table>
</body>
</html>
"""

    out_pdf = Path(args.output)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    weasyprint.HTML(string=html_doc, base_url=str(ROOT)).write_pdf(str(out_pdf))

    sha256 = hashlib.sha256(out_pdf.read_bytes()).hexdigest()
    (out_pdf.parent / "SHA256SUMS.txt").write_text(f"{sha256}  {out_pdf.name}\n", encoding="utf-8")
    print(f"[build_pdf] Wrote {out_pdf} ({out_pdf.stat().st_size:,} bytes, sha256={sha256[:16]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
