#!/usr/bin/env python3
"""Render all 18 Ink/Stitch SVG examples into 9 1400x740 3D comparison cards.

Supports three deterministic modes:
  - native:     Requires Ink/Stitch CLI + Inkscape to generate native realistic
                stitch previews (fails loudly if unavailable or if any SVG errors).
  - procedural: Uses the built-in Blinn-Phong 3D twisted-thread renderer.
  - auto:       Attempts native Ink/Stitch realistic rendering first (and compiles
                .dst stitch files when Ink/Stitch is present), falling back to the
                procedural 3D renderer with explicit per-stitch provenance tracking.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from procedural_3d_renderer import render_stitch_panel

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "stitches.json"
BUILD_DIR = ROOT / "build"
PANELS_DIR = BUILD_DIR / "panels"
CARDS_DIR = BUILD_DIR / "cards"
DST_DIR = BUILD_DIR / "dst"

INKSTITCH_BIN_CANDIDATES = [
    os.environ.get("INKSTITCH_BIN", ""),
    "/usr/share/inkscape/extensions/inkstitch/bin/inkstitch",
    "/opt/inkstitch/bin/inkstitch",
    shutil.which("inkstitch") or "",
]


def find_inkstitch_bin() -> str | None:
    for cand in INKSTITCH_BIN_CANDIDATES:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def find_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/GoogleSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for fp in candidates:
        if os.path.isfile(fp):
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def try_render_native_inkstitch(inkstitch_bin: str, svg_path: Path, panel_out: Path, dst_out: Path) -> bool:
    """Invoke Ink/Stitch CLI for native realistic SVG preview + Inkscape PNG rasterization."""
    inkscape_bin = shutil.which("inkscape")
    if not inkscape_bin:
        return False

    realistic_svg = panel_out.with_suffix(".realistic.svg")
    try:
        # 1) Compile real machine embroidery .dst file (proves Ink/Stitch accepted the SVG)
        dst_cmd = [inkstitch_bin, "--extension=output_dst", str(svg_path)]
        res_dst = subprocess.run(dst_cmd, capture_output=True, timeout=60)
        if res_dst.returncode == 0 and len(res_dst.stdout) > 512:
            dst_out.write_bytes(res_dst.stdout)

        # 2) Generate Ink/Stitch realistic 3D stitch plan SVG
        preview_cmd = [
            inkstitch_bin,
            "--extension=stitch_plan_preview",
            "--render-mode=2",
            "--overwrite=true",
            str(svg_path),
        ]
        res_prev = subprocess.run(preview_cmd, capture_output=True, timeout=90)
        if res_prev.returncode != 0 or b"<svg" not in res_prev.stdout:
            return False
        realistic_svg.write_bytes(res_prev.stdout)

        # 3) Rasterize realistic stitch SVG to 680x600 PNG via Inkscape
        raw_png = panel_out.with_suffix(".raw.png")
        ink_cmd = [
            inkscape_bin,
            str(realistic_svg),
            "--export-type=png",
            f"--export-filename={raw_png}",
            "--export-width=620",
            "--export-background=#ffffff",
            "--export-background-opacity=1",
        ]
        res_ink = subprocess.run(ink_cmd, capture_output=True, timeout=60)
        if res_ink.returncode != 0 or not raw_png.is_file():
            return False

        # Fit cleanly onto 680x600 white panel
        src = Image.open(raw_png).convert("RGB")
        src.thumbnail((620, 540), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (680, 600), (255, 255, 255))
        canvas.paste(src, ((680 - src.width) // 2, (600 - src.height) // 2))
        arr = np.array(canvas)
        # Ensure render is non-empty (at least 0.3% non-white stitch pixels)
        if np.mean(arr.min(axis=2) < 235) < 0.003:
            return False
        canvas.save(panel_out, "PNG", optimize=True)
        return True
    except Exception as exc:
        print(f"[WARN] Native Ink/Stitch render failed for {svg_path.name}: {exc}", file=sys.stderr)
        return False


def compose_card(left_png: Path, right_png: Path, left_label: str, right_label: str, out_path: Path) -> None:
    card = Image.new("RGB", (1400, 740), (255, 255, 255))
    card.paste(Image.open(left_png).convert("RGB").resize((680, 600), Image.Resampling.LANCZOS), (10, 18))
    card.paste(Image.open(right_png).convert("RGB").resize((680, 600), Image.Resampling.LANCZOS), (710, 18))
    draw = ImageDraw.Draw(card)
    draw.line([(700, 42), (700, 695)], fill=(215, 222, 232), width=2)
    font = find_font(30)
    for text, cx in [(left_label, 350), (right_label, 1050)]:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        draw.text((cx - tw / 2, 650), text, fill=(30, 41, 59), font=font)
    card.save(out_path, "PNG", optimize=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render 18 Ink/Stitch examples into 9 comparison cards.")
    parser.add_argument("--mode", choices=["auto", "native", "procedural"], default="auto")
    args = parser.parse_args()

    PANELS_DIR.mkdir(parents=True, exist_ok=True)
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    DST_DIR.mkdir(parents=True, exist_ok=True)

    meta = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    inkstitch_bin = find_inkstitch_bin()
    print(f"[render] mode={args.mode}, inkstitch_bin={inkstitch_bin or 'NOT_FOUND'}")

    if args.mode == "native" and not inkstitch_bin:
        print("[ERROR] --mode native requested, but Ink/Stitch binary was not found.", file=sys.stderr)
        return 2

    provenance: dict[str, dict] = {}
    all_stitches = [s for cat in meta["categories"] for s in cat["stitches"]]

    for st in all_stitches:
        sid = st["id"]
        svg_path = ROOT / st["svg_file"]
        panel_out = PANELS_DIR / f"{sid}.png"
        dst_out = DST_DIR / f"{sid}.dst"
        used_engine = None

        if args.mode in ("native", "auto") and inkstitch_bin:
            ok = try_render_native_inkstitch(inkstitch_bin, svg_path, panel_out, dst_out)
            if ok:
                used_engine = "native_inkstitch"
            elif args.mode == "native":
                print(f"[ERROR] Native Ink/Stitch render failed for {sid} in strict native mode.", file=sys.stderr)
                return 3

        if used_engine is None:
            img_arr = render_stitch_panel(sid)
            Image.fromarray(img_arr).save(panel_out, "PNG", optimize=True)
            used_engine = "procedural_3d_blinn_phong"

        provenance[sid] = {
            "svg_file": st["svg_file"],
            "panel_png": str(panel_out.relative_to(ROOT)),
            "engine": used_engine,
            "dst_compiled": dst_out.is_file(),
        }
        print(f"  [{used_engine:25s}] {sid:22s} -> {panel_out.name}")

    for card in meta["cards"]:
        out_card = CARDS_DIR / card["file"]
        compose_card(
            PANELS_DIR / f"{card['left']}.png",
            PANELS_DIR / f"{card['right']}.png",
            card["left_label"],
            card["right_label"],
            out_card,
        )
        print(f"  [card {card['index']}/9] {out_card.name} ({out_card.stat().st_size // 1024} KB)")

    manifest = {
        "mode_requested": args.mode,
        "inkstitch_binary_detected": bool(inkstitch_bin),
        "stitches": provenance,
        "cards_generated": len(meta["cards"]),
    }
    (BUILD_DIR / "render_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("[render] Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
