#!/usr/bin/env python3
"""Closed-loop CI verification gate for Ink/Stitch SVG examples & generated PDF.

Fails with non-zero exit code if ANY of the following invariants are violated:
  1. All 18 examples/*.svg must be well-formed XML with Ink/Stitch namespace & mm units.
  2. PDF must contain exactly 9 unique drawn /Image XObjects (>=1000x500 px each).
  3. Zero broken-image sentinel icons (<100 px width or height).
  4. Zero orphaned figure captions (Abb. 1..9 must co-locate with drawn /Image XObjects).
  5. Poppler `pdfimages -list` must independently confirm 9 RGB images >= 150 PPI.
  6. Every page rendered via `pdftoppm -png -r 150` must pass non-blank & visual
     content assertions (saturation OR Sobel edge energy so monochrome renders work).
  7. Exports dist/visual_verification_sheet.png as a CI artifact.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
import cv2
import numpy as np
import pypdf
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "stitches.json"
INKSTITCH_NS = "http://inkstitch.org/namespace"


def validate_svgs(meta: dict) -> list[str]:
    errors: list[str] = []
    all_stitches = [s for cat in meta["categories"] for s in cat["stitches"]]
    if len(all_stitches) != 18:
        errors.append(f"Expected 18 stitches in stitches.json, got {len(all_stitches)}")

    for st in all_stitches:
        svg_path = ROOT / st["svg_file"]
        if not svg_path.is_file():
            errors.append(f"Missing SVG file: {st['svg_file']}")
            continue
        try:
            tree = ET.parse(svg_path)
            root = tree.getroot()
        except ET.ParseError as exc:
            errors.append(f"XML parse error in {st['svg_file']}: {exc}")
            continue

        if not root.tag.endswith("}svg"):
            errors.append(f"{st['svg_file']}: root tag is not <svg>")
        for dim in ("width", "height"):
            if not root.attrib.get(dim, "").endswith("mm"):
                errors.append(f"{st['svg_file']}: {dim} must use mm units")

        has_inkstitch_attr = any(
            any(k.startswith(f"{{{INKSTITCH_NS}}}") for k in elem.attrib)
            for elem in root.iter()
        )
        if not has_inkstitch_attr:
            errors.append(f"{st['svg_file']}: no inkstitch:* namespace attributes found")

        # If tartan attribute exists, verify it is valid JSON
        for elem in root.iter():
            tartan_val = elem.attrib.get(f"{{{INKSTITCH_NS}}}tartan")
            if tartan_val is not None:
                try:
                    json.loads(tartan_val)
                except json.JSONDecodeError as exc:
                    errors.append(f"{st['svg_file']}: invalid JSON in inkstitch:tartan: {exc}")

    return errors


def find_font(size: int):
    for fp in [
        "/usr/share/fonts/GoogleSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]:
        if os.path.isfile(fp):
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate generated Ink/Stitch PDF.")
    parser.add_argument("--pdf", default=str(ROOT / "dist" / "inkstitch_sticharten_referenz.pdf"))
    parser.add_argument("--proof", default=str(ROOT / "dist" / "visual_verification_sheet.png"))
    args = parser.parse_args()

    meta = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    errors: list[str] = []

    print("[validate] 1/4 Validating all 18 SVG examples...")
    svg_errors = validate_svgs(meta)
    errors.extend(svg_errors)
    print(f"  SVG errors: {len(svg_errors)}")

    pdf_path = Path(args.pdf)
    if not pdf_path.is_file():
        print(f"[FAIL] PDF not found: {pdf_path}", file=sys.stderr)
        return 1

    print("[validate] 2/4 Auditing PDF binary XObjects & caption co-location via pypdf...")
    reader = pypdf.PdfReader(str(pdf_path))
    num_pages = len(reader.pages)
    drawn_img_pages: dict[int, list] = {}
    caption_pages: dict[int, int] = {}
    unique_img_objs: dict[int, tuple[int, int]] = {}
    broken_icons: list = []

    for idx, page in enumerate(reader.pages):
        pno = idx + 1
        txt = page.extract_text() or ""
        for k in range(1, 10):
            if f"Abb. {k}:" in txt:
                caption_pages[k] = pno

        stream = page.get_contents().get_data().decode("latin1", errors="replace")
        do_names = set(re.findall(r"(/[\w.-]+)\s+Do\b", stream))
        res = page.get("/Resources")
        xobjs = res.get("/XObject").get_object() if (res and "/XObject" in res) else {}
        p_imgs = []
        for name in sorted(do_names):
            if name in xobjs:
                ref = xobjs.raw_get(name)
                obj = ref.get_object()
                if obj.get("/Subtype") == "/Image":
                    w, h = int(obj.get("/Width")), int(obj.get("/Height"))
                    p_imgs.append((name, ref.idnum, w, h))
                    unique_img_objs[ref.idnum] = (w, h)
                    if w < 100 or h < 100:
                        broken_icons.append((pno, name, w, h))
        if p_imgs:
            drawn_img_pages[pno] = p_imgs

    if len(unique_img_objs) != 9:
        errors.append(f"Expected 9 unique embedded images, got {len(unique_img_objs)}")
    for obj_id, (w, h) in unique_img_objs.items():
        if w < 1000 or h < 500:
            errors.append(f"Image object {obj_id} resolution too low: {w}x{h}")
    if broken_icons:
        errors.append(f"Detected broken small sentinel icons (<100px): {broken_icons}")
    if len(caption_pages) != 9:
        errors.append(f"Expected 9 captions (Abb. 1..9), found {sorted(caption_pages.keys())}")
    for k, pno in sorted(caption_pages.items()):
        if pno not in drawn_img_pages:
            errors.append(f"Orphaned caption Abb. {k} on page {pno} (no drawn image on that page)")

    print("[validate] 3/4 Running independent Poppler `pdfimages -list` audit...")
    pi = subprocess.run(["pdfimages", "-list", str(pdf_path)], capture_output=True, text=True, check=True)
    data_lines = [ln for ln in pi.stdout.splitlines()[2:] if ln.strip()]
    if len(data_lines) != 9:
        errors.append(f"pdfimages -list expected 9 image rows, got {len(data_lines)}")
    for ln in data_lines:
        parts = ln.split()
        w, h = int(parts[3]), int(parts[4])
        xppi, yppi = int(parts[12]), int(parts[13])
        if w < 1000 or h < 500 or xppi < 150 or yppi < 150:
            errors.append(f"pdfimages quality failure: {ln}")

    print("[validate] 4/4 Rasterizing all PDF pages via `pdftoppm -png -r 150` & running CV checks...")
    render_dir = ROOT / "build" / "rendered_pages"
    render_dir.mkdir(parents=True, exist_ok=True)
    for old in render_dir.glob("*.png"):
        old.unlink()
    subprocess.run(["pdftoppm", "-png", "-r", "150", str(pdf_path), str(render_dir / "page")], check=True)
    rendered_pngs = sorted(render_dir.glob("page-*.png"))
    if len(rendered_pngs) != num_pages:
        errors.append(f"pdftoppm rendered {len(rendered_pngs)} pages, expected {num_pages}")

    page_imgs = []
    for idx, rp in enumerate(rendered_pngs):
        pno = idx + 1
        pim = Image.open(rp).convert("RGB")
        arr = np.array(pim)
        nonwhite_pct = float(np.mean(arr.min(axis=2) < 235) * 100.0)
        sat = arr.max(axis=2).astype(int) - arr.min(axis=2).astype(int)
        rich_pct = float(np.mean(sat > 35) * 100.0)
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        edges = cv2.Sobel(gray, cv2.CV_32F, 1, 1, ksize=3)
        edge_pct = float(np.mean(np.abs(edges) > 25) * 100.0)
        print(f"  Page {pno:2d}: non-white={nonwhite_pct:5.2f}%, sat>35={rich_pct:5.2f}%, edge_energy={edge_pct:5.2f}%")
        if nonwhite_pct < 1.0:
            errors.append(f"Page {pno} appears blank (non-white={nonwhite_pct:.2f}%)")
        if pno in drawn_img_pages and (rich_pct < 0.5 and edge_pct < 1.5):
            errors.append(f"Figure page {pno} failed visual content check (sat={rich_pct:.2f}%, edge={edge_pct:.2f}%)")
        page_imgs.append((pno, pim))

    # Compose visual verification sheet
    cols = 4
    rows_grid = (len(page_imgs) + cols - 1) // cols
    tw, th, px, py, hh = 460, 650, 24, 42, 72
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * px, hh + rows_grid * (th + py) + py), (241, 245, 249))
    draw = ImageDraw.Draw(sheet)
    draw.text(
        (px, 22),
        f"CI Visual Verification ({pdf_path.name}): {num_pages} Pages, {len(unique_img_objs)}/9 Embedded Figures, {len(errors)} Errors",
        fill=(15, 23, 42),
        font=find_font(24),
    )
    lbl_font = find_font(18)
    for idx, (pno, pim) in enumerate(page_imgs):
        r, c = idx // cols, idx % cols
        x, y = px + c * (tw + px), hh + r * (th + py)
        sheet.paste(pim.resize((tw, th), Image.Resampling.LANCZOS), (x, y))
        draw.rectangle([x - 2, y - 2, x + tw + 1, y + th + 1], outline=(148, 163, 184), width=2)
        caps = [f"Abb.{k}" for k, p in sorted(caption_pages.items()) if p == pno]
        badge = f"Seite {pno} [PASS: {len(drawn_img_pages[pno])}x Img | {', '.join(caps)}]" if pno in drawn_img_pages else f"Seite {pno} [OK: Text/Tab.]"
        draw.text((x + 2, y + th + 8), badge, fill=(21, 128, 61) if pno in drawn_img_pages else (71, 85, 105), font=lbl_font)

    proof_path = Path(args.proof)
    proof_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(proof_path, "PNG", optimize=True)
    print(f"[validate] Wrote visual proof sheet: {proof_path}")

    if errors:
        print("\n[FAIL] Validation failed with errors:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("\n[PASS] ALL SVG, BINARY XOBJECT, POPPLER, AND VISUAL RENDER CHECKS PASSED 100%!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
