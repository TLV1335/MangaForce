#!/usr/bin/env python3
"""
Automated Manga Page Compositor (Pillow).
Reads storyboard.json + rendered panel PNGs (or generates clean mock panels with --mock)
and composes black-and-white manga pages with borders, gutters, speedlines, SFX,
and Vietnamese speech bubbles.
"""

import argparse
import json
import math
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
PAGE_W, PAGE_H = 1600, 2260
MARGIN = 60
BORDER_W = 6


def load_font(size: int):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def draw_speedlines(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int):
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    radius_outer = max(x1 - x0, y1 - y0)
    radius_inner = int(min(x1 - x0, y1 - y0) * 0.34)
    for deg in range(0, 360, 6):
        rad = math.radians(deg)
        ix = cx + int(math.cos(rad) * radius_inner)
        iy = cy + int(math.sin(rad) * radius_inner)
        ox = cx + int(math.cos(rad) * radius_outer)
        oy = cy + int(math.sin(rad) * radius_outer)
        draw.line([(ix, iy), (ox, oy)], fill=(40, 40, 40), width=2)


def draw_mock_panel(panel: dict, w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (w, h), (242, 242, 242))
    draw = ImageDraw.Draw(img)
    # Subtle screentone dots
    for y in range(12, h, 18):
        for x in range(12, w, 18):
            draw.ellipse([x, y, x + 2, y + 2], fill=(205, 205, 205))
    if panel.get("speedlines"):
        draw_speedlines(draw, 0, 0, w, h)

    font_title = load_font(28)
    font_sub = load_font(22)
    chars = ", ".join(panel.get("characters", []))
    cam = panel.get("camera", "")
    pose = panel.get("pose_id", "")
    lines = [
        f"[{panel['panel_id']}] {cam.upper()}",
        f"Chars: {chars}",
        f"Pose: {pose}",
    ]
    y_txt = h // 2 - 45
    for idx, ln in enumerate(lines):
        f = font_title if idx == 0 else font_sub
        draw.text((30, y_txt), ln, fill=(30, 30, 30), font=f)
        y_txt += 36
    return img


def draw_speech_bubble(
    draw: ImageDraw.ImageDraw, bubble: dict, px0: int, py0: int, px1: int, py1: int
) -> tuple[int, int, int, int]:
    max_bw = max(80, (px1 - px0) - 24)
    max_bh = max(60, (py1 - py0) - 24)
    text = str(bubble.get("text", "")).strip()

    chosen_font = load_font(16)
    chosen_wrapped = text
    pad_x, pad_y = 22, 18
    bw, bh = max_bw, max_bh

    for font_size in range(26, 12, -2):
        font = load_font(font_size)
        p_x = max(14, int(font_size * 0.9))
        p_y = max(12, int(font_size * 0.75))
        fitted = False
        for wrap_w in (22, 18, 15, 12):
            wrapped = textwrap.fill(text, width=wrap_w)
            bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=5)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            cand_bw, cand_bh = int(tw) + p_x * 2, int(th) + p_y * 2
            chosen_font, chosen_wrapped = font, wrapped
            pad_x, pad_y = p_x, p_y
            bw, bh = cand_bw, cand_bh
            if cand_bw <= max_bw and cand_bh <= max_bh:
                fitted = True
                break
        if fitted:
            break

    bw = min(bw, (px1 - px0) - 16)
    bh = min(bh, (py1 - py0) - 16)

    pos = bubble.get("pos", "top_right")
    bx0 = max(px0 + 8, px1 - bw - 16) if "right" in pos else px0 + 16
    by0 = max(py0 + 8, py1 - bh - 16) if "bottom" in pos else py0 + 16
    bx0 = min(max(px0 + 8, bx0), max(px0 + 8, px1 - bw - 8))
    by0 = min(max(py0 + 8, by0), max(py0 + 8, py1 - bh - 8))

    bx1 = min(px1 - 8, bx0 + bw)
    by1 = min(py1 - 8, by0 + bh)

    draw.rounded_rectangle(
        [bx0, by0, bx1, by1], radius=24, fill=(255, 255, 255), outline=(15, 15, 15), width=4
    )
    draw.multiline_text(
        (bx0 + pad_x, by0 + pad_y),
        chosen_wrapped,
        fill=(10, 10, 10),
        font=chosen_font,
        spacing=5,
        align="center",
    )
    return (bx0, by0, bx1, by1)


def compose_page(page_data: dict, panels_dir: Path, out_path: Path, mock: bool):
    canvas = Image.new("RGB", (PAGE_W, PAGE_H), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    usable_w = PAGE_W - MARGIN * 2
    usable_h = PAGE_H - MARGIN * 2
    sfx_font = load_font(44)

    for panel in page_data["panels"]:
        xp, yp, wp, hp = panel["box"]
        x0 = MARGIN + int(xp * usable_w)
        y0 = MARGIN + int(yp * usable_h)
        pw = int(wp * usable_w)
        ph = int(hp * usable_h)
        x1, y1 = x0 + pw, y0 + ph

        panel_file = panels_dir / f"{panel['panel_id']}.png"
        if panel_file.exists() and not mock:
            p_img = Image.open(panel_file).convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
        else:
            p_img = draw_mock_panel(panel, pw, ph)

        canvas.paste(p_img, (x0, y0))
        draw.rectangle([x0, y0, x1, y1], outline=(10, 10, 10), width=BORDER_W)

        if panel.get("sfx"):
            draw.text((x0 + 24, y1 - 68), panel["sfx"], fill=(15, 15, 15), font=sfx_font)

        for bubble in panel.get("speech_bubbles", []):
            draw_speech_bubble(draw, bubble, x0, y0, x1, y1)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)
    print(f"Saved page -> {out_path}")


def main():
    parser = argparse.ArgumentParser(description="Compose manga pages from storyboard JSON.")
    parser.add_argument("storyboard", help="Path to storyboard JSON")
    parser.add_argument(
        "--panels-dir",
        default="out/panels",
        help="Directory containing rendered panel PNGs",
    )
    parser.add_argument("--out-dir", default="out", help="Output directory for composed pages")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Generate mock panels instead of reading rendered PNGs",
    )
    args = parser.parse_args()

    sb = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
    panels_dir = ROOT / args.panels_dir
    out_dir = ROOT / args.out_dir

    for page in sb.get("pages", []):
        pnum = page["page_number"]
        compose_page(page, panels_dir, out_dir / f"page_{pnum:02d}.png", mock=args.mock)


if __name__ == "__main__":
    main()
