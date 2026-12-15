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
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
ROOT = PLUGIN_ROOT
PAGE_W, PAGE_H = 1600, 2260
MARGIN = 60
BORDER_W = 6

FontType = ImageFont.FreeTypeFont | ImageFont.ImageFont


def load_font(size: int) -> FontType:
    """Load a Vietnamese-capable comic font from PLUGIN_ROOT/fonts or system fallback."""
    fonts_dir = ROOT / "fonts"
    if fonts_dir.is_dir():
        font_files = sorted(
            p for p in fonts_dir.iterdir() if p.is_file() and p.suffix.lower() in {".ttf", ".otf"}
        )
        for font_path in font_files:
            try:
                return ImageFont.truetype(str(font_path), size)
            except OSError:
                continue

    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for c in candidates:
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def normalize_bw_panel(img: Image.Image) -> Image.Image:
    """Normalize a panel image to monochrome B&W ink RGB with autocontrast."""
    gray = ImageOps.grayscale(img)
    contrasted = ImageOps.autocontrast(gray, cutoff=0.5)
    return contrasted.convert("RGB")


def draw_speedlines(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int) -> None:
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


def draw_mock_panel(panel: dict[str, Any], w: int, h: int) -> Image.Image:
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


def _fit_bubble_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_bw: int,
    max_bh: int,
    extra_pad_x: int = 0,
    extra_pad_y: int = 0,
) -> tuple[FontType, str, int, int, int, int]:
    """Select largest font size and wrap width that fits within max_bw x max_bh."""
    chosen_font = load_font(16)
    chosen_wrapped = text
    pad_x, pad_y = 22 + extra_pad_x, 18 + extra_pad_y
    bw, bh = max_bw, max_bh

    for font_size in range(26, 12, -2):
        font = load_font(font_size)
        p_x = max(14, int(font_size * 0.9)) + extra_pad_x
        p_y = max(12, int(font_size * 0.75)) + extra_pad_y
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

    return chosen_font, chosen_wrapped, pad_x, pad_y, bw, bh


def _bubble_edge_distance(bw: float, bh: float, ux: float, uy: float) -> float:
    """Distance from bubble center to bounding box edge along unit ray (ux, uy)."""
    t_x = (bw / 2.0) / abs(ux) if abs(ux) > 1e-6 else float("inf")
    t_y = (bh / 2.0) / abs(uy) if abs(uy) > 1e-6 else float("inf")
    return min(t_x, t_y)


def _shorten_speech_tail(
    bx0: int,
    by0: int,
    bx1: int,
    by1: int,
    tail_pt: tuple[int, int],
) -> tuple[float, float]:
    """Shorten speech pointer tail to 60% from bubble edge toward tail_pt, capped at 95px."""
    cx = (bx0 + bx1) / 2.0
    cy = (by0 + by1) / 2.0
    vx, vy = tail_pt[0] - cx, tail_pt[1] - cy
    dist = math.hypot(vx, vy)
    if dist <= 1.0:
        return (float(tail_pt[0]), float(tail_pt[1]))
    ux, uy = vx / dist, vy / dist
    t_edge = _bubble_edge_distance(float(bx1 - bx0), float(by1 - by0), ux, uy)
    edge_to_tail = max(0.0, dist - t_edge)
    tail_len = min(95.0, edge_to_tail * 0.60)
    return (cx + ux * (t_edge + tail_len), cy + uy * (t_edge + tail_len))


def _draw_speech_shape(
    draw: ImageDraw.ImageDraw,
    bx0: int,
    by0: int,
    bx1: int,
    by1: int,
    tail_pt: tuple[int, int] | None,
) -> None:
    radius = min(24, max(2, min((bx1 - bx0) // 4, (by1 - by0) // 4)))
    if tail_pt is None:
        draw.rounded_rectangle(
            [bx0, by0, bx1, by1], radius=radius, fill=(255, 255, 255), outline=(15, 15, 15), width=4
        )
        return

    cx = (bx0 + bx1) / 2.0
    cy = (by0 + by1) / 2.0
    vx, vy = tail_pt[0] - cx, tail_pt[1] - cy
    dist = math.hypot(vx, vy)
    if dist <= 1.0:
        draw.rounded_rectangle(
            [bx0, by0, bx1, by1], radius=radius, fill=(255, 255, 255), outline=(15, 15, 15), width=4
        )
        return

    ux, uy = vx / dist, vy / dist
    px_u, py_u = -uy, ux
    short_tail = _shorten_speech_tail(bx0, by0, bx1, by1, tail_pt)
    base_x = cx + ux * ((bx1 - bx0) * 0.2)
    base_y = cy + uy * ((by1 - by0) * 0.2)
    half_w = max(8.0, min(16.0, min(bx1 - bx0, by1 - by0) * 0.16))
    b1 = (base_x + px_u * half_w, base_y + py_u * half_w)
    b2 = (base_x - px_u * half_w, base_y - py_u * half_w)

    draw.polygon([b1, short_tail, b2], fill=(255, 255, 255))
    draw.line([b1, short_tail, b2], fill=(15, 15, 15), width=4, joint="curve")
    draw.rounded_rectangle(
        [bx0, by0, bx1, by1], radius=radius, fill=(255, 255, 255), outline=(15, 15, 15), width=4
    )

    inner_hw = max(3.0, half_w - 4.0)
    ib1 = (base_x + px_u * inner_hw, base_y + py_u * inner_hw)
    ib2 = (base_x - px_u * inner_hw, base_y - py_u * inner_hw)
    t_edge = _bubble_edge_distance(float(bx1 - bx0), float(by1 - by0), ux, uy)
    tail_len = max(0.0, math.hypot(short_tail[0] - cx, short_tail[1] - cy) - t_edge)
    inset = min(6.0, tail_len * 0.5)
    itip = (short_tail[0] - ux * inset, short_tail[1] - uy * inset)
    draw.polygon([ib1, itip, ib2], fill=(255, 255, 255))


def _draw_thought_shape(
    draw: ImageDraw.ImageDraw,
    bx0: int,
    by0: int,
    bx1: int,
    by1: int,
    px0: int,
    py0: int,
    px1: int,
    py1: int,
    tail_pt: tuple[int, int] | None,
) -> None:
    bw = bx1 - bx0
    bh = by1 - by0
    r = max(8, min(14, bw // 10, bh // 10))
    ix0, iy0, ix1, iy1 = bx0 + r, by0 + r, bx1 - r, by1 - r

    centers: list[tuple[float, float]] = []
    step = max(8.0, r * 1.25)
    nx = max(2, int((ix1 - ix0) / step))
    ny = max(2, int((iy1 - iy0) / step))
    for i in range(nx + 1):
        x = ix0 + (ix1 - ix0) * i / nx
        centers.append((x, float(iy0)))
        centers.append((x, float(iy1)))
    for j in range(1, ny):
        y = iy0 + (iy1 - iy0) * j / ny
        centers.append((float(ix0), y))
        centers.append((float(ix1), y))

    draw.rounded_rectangle([ix0 - 3, iy0 - 3, ix1 + 3, iy1 + 3], radius=r, fill=(15, 15, 15))
    for cx_p, cy_p in centers:
        draw.ellipse([cx_p - r, cy_p - r, cx_p + r, cy_p + r], fill=(15, 15, 15))

    ir = max(4, r - 3)
    draw.rounded_rectangle([ix0, iy0, ix1, iy1], radius=ir, fill=(255, 255, 255))
    for cx_p, cy_p in centers:
        draw.ellipse([cx_p - ir, cy_p - ir, cx_p + ir, cy_p + ir], fill=(255, 255, 255))

    if tail_pt is not None:
        cx = (bx0 + bx1) / 2.0
        cy = (by0 + by1) / 2.0
        vx, vy = tail_pt[0] - cx, tail_pt[1] - cy
        dist = math.hypot(vx, vy)
        if dist > 1.0:
            ux, uy = vx / dist, vy / dist
            t_edge = _bubble_edge_distance(float(bw), float(bh), ux, uy)
            sx = cx + ux * (t_edge + 6.0)
            sy = cy + uy * (t_edge + 6.0)
            for frac, dot_r in ((0.25, 8), (0.60, 6), (0.92, 4)):
                dx = int(round(sx + (tail_pt[0] - sx) * frac))
                dy = int(round(sy + (tail_pt[1] - sy) * frac))
                dx = min(max(px0 + dot_r + 2, dx), px1 - dot_r - 2)
                dy = min(max(py0 + dot_r + 2, dy), py1 - dot_r - 2)
                draw.ellipse(
                    [dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r],
                    fill=(255, 255, 255),
                    outline=(15, 15, 15),
                    width=2,
                )


def _draw_shout_shape(draw: ImageDraw.ImageDraw, bx0: int, by0: int, bx1: int, by1: int) -> None:
    cx = (bx0 + bx1) / 2.0
    cy = (by0 + by1) / 2.0
    rx_out = (bx1 - bx0) / 2.0
    ry_out = (by1 - by0) / 2.0
    rx_in = max(10.0, rx_out * 0.78)
    ry_in = max(10.0, ry_out * 0.78)
    n_spikes = 18

    pts: list[tuple[float, float]] = []
    for i in range(n_spikes * 2):
        ang = 2.0 * math.pi * i / (n_spikes * 2)
        ca, sa = math.cos(ang), math.sin(ang)
        s = (abs(ca) ** 4 + abs(sa) ** 4) ** (-0.25)
        rx, ry = (rx_out, ry_out) if i % 2 == 0 else (rx_in, ry_in)
        px = min(max(float(bx0), cx + ca * s * rx), float(bx1))
        py = min(max(float(by0), cy + sa * s * ry), float(by1))
        pts.append((px, py))

    draw.polygon(pts, fill=(255, 255, 255), outline=(15, 15, 15), width=4)


def _draw_narration_shape(
    draw: ImageDraw.ImageDraw, bx0: int, by0: int, bx1: int, by1: int
) -> None:
    draw.rectangle([bx0, by0, bx1, by1], fill=(246, 246, 246), outline=(15, 15, 15), width=3)
    if (bx1 - bx0) > 20 and (by1 - by0) > 20:
        draw.rectangle([bx0 + 5, by0 + 5, bx1 - 5, by1 - 5], outline=(40, 40, 40), width=1)


def _point_on_segment(
    px: float, py: float, x1: int, y1: int, x2: int, y2: int, eps: float = 1e-9
) -> bool:
    if not (
        min(x1, x2) - eps <= px <= max(x1, x2) + eps
        and min(y1, y2) - eps <= py <= max(y1, y2) + eps
    ):
        return False
    edge_len = math.hypot(x2 - x1, y2 - y1)
    if edge_len <= eps:
        return math.hypot(px - x1, py - y1) <= eps
    cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1)
    return abs(cross) <= eps * edge_len


def point_in_polygon(x: float, y: float, poly: list[tuple[int, int]]) -> bool:
    """Return True if point (x, y) is inside or on the boundary of poly (ray-casting)."""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if _point_on_segment(x, y, x1, y1, x2, y2):
            return True
        if (y1 > y) != (y2 > y):
            x_intersect = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_intersect:
                inside = not inside
    return inside


def _scanline_spans(y: float, poly: list[tuple[int, int]]) -> list[tuple[float, float]]:
    xs_hit: list[float] = []
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 <= y < y2) or (y2 <= y < y1):
            xs_hit.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
    xs_hit.sort()
    return [(xs_hit[k], xs_hit[k + 1]) for k in range(0, len(xs_hit) - 1, 2)]


def _rect_inside_polygon(
    rx0: int, ry0: int, rx1: int, ry1: int, poly: list[tuple[int, int]]
) -> bool:
    if rx1 <= rx0 or ry1 <= ry0:
        return False
    mx = (rx0 + rx1) / 2.0
    my = (ry0 + ry1) / 2.0
    pts = (
        (float(rx0), float(ry0)),
        (float(rx1), float(ry0)),
        (float(rx1), float(ry1)),
        (float(rx0), float(ry1)),
        (mx, float(ry0)),
        (mx, float(ry1)),
        (float(rx0), my),
        (float(rx1), my),
        (mx, my),
    )
    return all(point_in_polygon(px, py, poly) for px, py in pts)


def polygon_safe_box(poly: list[tuple[int, int]], inset: int = 10) -> tuple[int, int, int, int]:
    """Compute the largest inscribed axis-aligned box strictly inside poly with inset margin."""
    if not poly:
        return (0, 0, 0, 0)
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    if len(poly) < 3 or max_x <= min_x or max_y <= min_y:
        return (min_x, min_y, max_x, max_y)

    eff_inset = max(0, inset)
    cx = sum(xs) / len(poly)
    cy = sum(ys) / len(poly)
    shrunk: list[tuple[int, int]] = []
    for vx, vy in poly:
        dx, dy = vx - cx, vy - cy
        dist = math.hypot(dx, dy)
        if dist > eff_inset and dist > 1e-6:
            scale = (dist - eff_inset) / dist
            shrunk.append((int(round(cx + dx * scale)), int(round(cy + dy * scale))))
        else:
            shrunk.append((int(round(cx)), int(round(cy))))

    y_candidates: set[float] = {float(y) for y in ys}
    y_candidates.update(float(p[1]) for p in shrunk)
    steps = 32
    for i in range(steps + 1):
        y_candidates.add(min_y + (max_y - min_y) * i / steps)
    y_levels = sorted(y_candidates)

    best_rect: tuple[int, int, int, int] | None = None
    best_area = -1
    for i, y_top in enumerate(y_levels):
        top_spans = _scanline_spans(y_top + 1e-4, poly)
        if not top_spans:
            continue
        for y_bot in y_levels[i + 1 :]:
            if int(math.floor(y_bot)) - int(math.ceil(y_top)) <= 2 * eff_inset:
                continue
            bot_spans = _scanline_spans(y_bot - 1e-4, poly)
            mid_spans = _scanline_spans((y_top + y_bot) / 2.0, poly)
            if not bot_spans or not mid_spans:
                continue
            for tx0, tx1 in top_spans:
                for bx0_s, bx1_s in bot_spans:
                    lx_tb = max(tx0, bx0_s)
                    rx_tb = min(tx1, bx1_s)
                    if rx_tb <= lx_tb:
                        continue
                    for mx0, mx1 in mid_spans:
                        rx0 = int(math.ceil(max(lx_tb, mx0))) + eff_inset
                        rx1 = int(math.floor(min(rx_tb, mx1))) - eff_inset
                        ry0 = int(math.ceil(y_top)) + eff_inset
                        ry1 = int(math.floor(y_bot)) - eff_inset
                        if rx1 <= rx0 or ry1 <= ry0:
                            continue
                        area = (rx1 - rx0) * (ry1 - ry0)
                        if area > best_area and _rect_inside_polygon(rx0, ry0, rx1, ry1, poly):
                            best_area = area
                            best_rect = (rx0, ry0, rx1, ry1)

    if best_rect is not None:
        return best_rect

    # Graceful fallback for tiny polygons: centroid-centered box inside poly/bbox
    icx = min(max(min_x, int(round(cx))), max_x)
    icy = min(max(min_y, int(round(cy))), max_y)
    half_w = max(1, (max_x - min_x) // 4)
    half_h = max(1, (max_y - min_y) // 4)
    for div in (1, 2, 4):
        hw = max(1, half_w // div)
        hh = max(1, half_h // div)
        fx0 = max(min_x, icx - hw)
        fy0 = max(min_y, icy - hh)
        fx1 = min(max_x, icx + hw)
        fy1 = min(max_y, icy + hh)
        if _rect_inside_polygon(fx0, fy0, fx1, fy1, poly):
            return (fx0, fy0, fx1, fy1)
    return (max(min_x, icx - 1), max(min_y, icy - 1), min(max_x, icx + 1), min(max_y, icy + 1))


def rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int = 0) -> bool:
    """Return True if two axis-aligned rectangles overlap (with optional padding)."""
    return a[0] < b[2] + pad and a[2] + pad > b[0] and a[1] < b[3] + pad and a[3] + pad > b[1]


def _overlap_area(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0
    return (ix1 - ix0) * (iy1 - iy0)


def draw_speech_bubble(
    draw: ImageDraw.ImageDraw,
    bubble: dict[str, Any],
    px0: int,
    py0: int,
    px1: int,
    py1: int,
    avoid_rects: list[tuple[int, int, int, int]] | None = None,
) -> tuple[int, int, int, int]:
    """Render a manga speech/thought/shout/narration bubble clamped inside panel bounds."""
    pw = px1 - px0
    ph = py1 - py0
    max_bw = max(80, pw - 24)
    max_bh = max(60, ph - 24)
    text = str(bubble.get("text", "")).strip()
    bubble_type = str(bubble.get("type", "speech")).lower()
    if bubble_type not in {"speech", "thought", "shout", "narration"}:
        bubble_type = "speech"

    if bubble_type == "shout":
        extra_pad_x, extra_pad_y = 24, 20
    elif bubble_type == "thought":
        extra_pad_x, extra_pad_y = 10, 10
    else:
        extra_pad_x, extra_pad_y = 0, 0
    chosen_font, chosen_wrapped, pad_x, pad_y, bw, bh = _fit_bubble_text(
        draw, text, max_bw, max_bh, extra_pad_x=extra_pad_x, extra_pad_y=extra_pad_y
    )

    bw = min(bw, max(1, pw - 16))
    bh = min(bh, max(1, ph - 16))

    min_bx0 = px0 + 8
    max_bx0 = max(min_bx0, px1 - bw - 8)
    min_by0 = py0 + 8
    max_by0 = max(min_by0, py1 - bh - 8)

    def _clamp_box(cx0: int, cy0: int) -> tuple[int, int, int, int]:
        clamped_x0 = min(max(min_bx0, cx0), max_bx0)
        clamped_y0 = min(max(min_by0, cy0), max_by0)
        return (
            clamped_x0,
            clamped_y0,
            min(px1 - 8, clamped_x0 + bw),
            min(py1 - 8, clamped_y0 + bh),
        )

    pos = str(bubble.get("pos", "top_right"))
    is_custom = pos == "custom" or (bubble.get("x") is not None and bubble.get("y") is not None)

    if bubble.get("x") is not None and bubble.get("y") is not None:
        anchor_x = px0 + float(bubble["x"]) * pw
        anchor_y = py0 + float(bubble["y"]) * ph
        init_bx0 = int(round(anchor_x - bw / 2.0))
        init_by0 = int(round(anchor_y - bh / 2.0))
    else:
        init_bx0 = max(px0 + 8, px1 - bw - 16) if "right" in pos else px0 + 16
        init_by0 = max(py0 + 8, py1 - bh - 16) if "bottom" in pos else py0 + 16

    chosen_box = _clamp_box(init_bx0, init_by0)
    if not is_custom and avoid_rects:
        if any(rects_overlap(chosen_box, rect) for rect in avoid_rects):
            candidates: list[tuple[int, int, int, int]] = [chosen_box]
            for rect in avoid_rects:
                if rects_overlap(chosen_box, rect):
                    candidates.append(_clamp_box(init_bx0, rect[1] - bh - 8))
                    candidates.append(_clamp_box(init_bx0, rect[3] + 8))
                    candidates.append(_clamp_box(rect[2] + 8, init_by0))
                    candidates.append(_clamp_box(rect[0] - bw - 8, init_by0))
            for c_pos in ("top_right", "top_left", "bottom_right", "bottom_left"):
                cx0 = max(px0 + 8, px1 - bw - 16) if "right" in c_pos else px0 + 16
                cy0 = max(py0 + 8, py1 - bh - 16) if "bottom" in c_pos else py0 + 16
                candidates.append(_clamp_box(cx0, cy0))
                for rect in avoid_rects:
                    candidates.append(_clamp_box(cx0, rect[1] - bh - 8))
                    candidates.append(_clamp_box(cx0, rect[3] + 8))

            best_box = chosen_box
            best_overlap = sum(_overlap_area(chosen_box, r) for r in avoid_rects)
            for cand in candidates:
                if not any(rects_overlap(cand, r) for r in avoid_rects):
                    best_box = cand
                    best_overlap = 0
                    break
                ov = sum(_overlap_area(cand, r) for r in avoid_rects)
                if ov < best_overlap:
                    best_overlap = ov
                    best_box = cand
            chosen_box = best_box

    bx0, by0, bx1, by1 = chosen_box

    tail_pt: tuple[int, int] | None = None
    if bubble.get("tail_x") is not None and bubble.get("tail_y") is not None:
        tx = min(max(px0 + 4, int(round(px0 + float(bubble["tail_x"]) * pw))), px1 - 4)
        ty = min(max(py0 + 4, int(round(py0 + float(bubble["tail_y"]) * ph))), py1 - 4)
        if not (bx0 <= tx <= bx1 and by0 <= ty <= by1):
            tail_pt = (tx, ty)

    if bubble_type == "thought":
        _draw_thought_shape(draw, bx0, by0, bx1, by1, px0, py0, px1, py1, tail_pt)
    elif bubble_type == "shout":
        _draw_shout_shape(draw, bx0, by0, bx1, by1)
    elif bubble_type == "narration":
        _draw_narration_shape(draw, bx0, by0, bx1, by1)
    else:
        _draw_speech_shape(draw, bx0, by0, bx1, by1, tail_pt)

    tb = draw.multiline_textbbox((0, 0), chosen_wrapped, font=chosen_font, spacing=5)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    tx_draw = max(bx0 + 4, bx0 + ((bx1 - bx0) - int(tw)) // 2)
    ty_draw = max(by0 + 4, by0 + ((by1 - by0) - int(th)) // 2)
    draw.multiline_text(
        (tx_draw, ty_draw),
        chosen_wrapped,
        fill=(10, 10, 10),
        font=chosen_font,
        spacing=5,
        align="center",
    )
    return (bx0, by0, bx1, by1)


def _load_panel_image(
    panel: dict[str, Any],
    panels_dir: Path,
    pw: int,
    ph: int,
    mock: bool,
    raw_panels: bool,
    cover: bool,
) -> Image.Image:
    panel_file = panels_dir / f"{panel['panel_id']}.png"
    if panel_file.exists() and not mock:
        with Image.open(panel_file) as raw_img:
            p_img: Image.Image = raw_img.convert("RGB")
        if not raw_panels:
            p_img = normalize_bw_panel(p_img)
        if cover:
            return ImageOps.fit(p_img, (pw, ph), method=Image.Resampling.LANCZOS)
        return p_img.resize((pw, ph), Image.Resampling.LANCZOS)
    return draw_mock_panel(panel, pw, ph)


def compose_page(
    page_data: dict[str, Any],
    panels_dir: Path,
    out_path: Path,
    mock: bool = False,
    raw_panels: bool = False,
) -> None:
    """Compose a B5 manga page from storyboard page data and panel images."""
    canvas = Image.new("RGB", (PAGE_W, PAGE_H), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    usable_w = PAGE_W - MARGIN * 2
    usable_h = PAGE_H - MARGIN * 2
    sfx_font = load_font(44)

    for panel in page_data["panels"]:
        polygon = panel.get("polygon")
        if isinstance(polygon, list) and len(polygon) >= 3:
            pts = [
                (
                    MARGIN + int(round(float(pt[0]) * usable_w)),
                    MARGIN + int(round(float(pt[1]) * usable_h)),
                )
                for pt in polygon
            ]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            pw = max(1, x1 - x0)
            ph = max(1, y1 - y0)

            p_img = _load_panel_image(
                panel, panels_dir, pw, ph, mock=mock, raw_panels=raw_panels, cover=True
            )
            mask = Image.new("L", (pw, ph), 0)
            mask_draw = ImageDraw.Draw(mask)
            rel_pts = [(px - x0, py - y0) for px, py in pts]
            mask_draw.polygon(rel_pts, fill=255)
            canvas.paste(p_img, (x0, y0), mask)
            draw.polygon(pts, outline=(10, 10, 10), width=BORDER_W)
            safe_x0, safe_y0, safe_x1, safe_y1 = polygon_safe_box(pts)
        else:
            xp, yp, wp, hp = panel["box"]
            x0 = MARGIN + int(xp * usable_w)
            y0 = MARGIN + int(yp * usable_h)
            pw = max(1, int(wp * usable_w))
            ph = max(1, int(hp * usable_h))
            x1, y1 = x0 + pw, y0 + ph

            p_img = _load_panel_image(
                panel, panels_dir, pw, ph, mock=mock, raw_panels=raw_panels, cover=False
            )
            canvas.paste(p_img, (x0, y0))
            draw.rectangle([x0, y0, x1, y1], outline=(10, 10, 10), width=BORDER_W)
            safe_x0, safe_y0, safe_x1, safe_y1 = x0, y0, x1, y1

        avoid_rects: list[tuple[int, int, int, int]] = []
        sfx_raw = panel.get("sfx")
        sfx_text = str(sfx_raw) if sfx_raw else ""
        if sfx_text.strip():
            sfx_x = min(max(safe_x0 + 8, safe_x0 + 24), max(safe_x0 + 8, safe_x1 - 24))
            sfx_y = max(safe_y0 + 8, safe_y1 - 68)
            raw_sfx = draw.textbbox((sfx_x, sfx_y), sfx_text, font=sfx_font)
            sx0 = max(safe_x0, int(raw_sfx[0]))
            sy0 = max(safe_y0, int(raw_sfx[1]))
            sx1 = min(safe_x1, int(raw_sfx[2]))
            sy1 = min(safe_y1, int(raw_sfx[3]))
            if sx1 > sx0 and sy1 > sy0:
                avoid_rects.append((sx0, sy0, sx1, sy1))
            draw.text((sfx_x, sfx_y), sfx_text, fill=(15, 15, 15), font=sfx_font)

        for bubble in panel.get("speech_bubbles", []):
            b_rect = draw_speech_bubble(
                draw, bubble, safe_x0, safe_y0, safe_x1, safe_y1, avoid_rects=avoid_rects
            )
            avoid_rects.append(b_rect)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)
    print(f"Saved page -> {out_path}")


def export_pdf(page_paths: list[Path], out_pdf: Path) -> Path:
    """Bundle composed page PNGs into a single multi-page PDF."""
    if not page_paths:
        raise ValueError("page_paths must not be empty")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    images: list[Image.Image] = []
    try:
        for path in page_paths:
            with Image.open(path) as im:
                images.append(im.convert("RGB"))
        first, rest = images[0], images[1:]
        first.save(out_pdf, format="PDF", save_all=True, append_images=rest)
    finally:
        for page_im in images:
            page_im.close()
    return out_pdf


def export_cbz(page_paths: list[Path], out_cbz: Path) -> Path:
    """Bundle composed page PNGs into a compressed CBZ archive."""
    if not page_paths:
        raise ValueError("page_paths must not be empty")
    out_cbz.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_cbz, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in page_paths:
            zf.write(path, arcname=path.name)
    return out_cbz


def _resolve_user_path(raw: str | Path, base_dir: Path) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else (base_dir / path).resolve()


def _resolve_input_path(raw: str | Path, workspace_dir: Path | None) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path
    if workspace_dir is not None:
        ws_candidate = (workspace_dir / path).resolve()
        if ws_candidate.exists():
            return ws_candidate
        cwd_candidate = (Path.cwd() / path).resolve()
        if cwd_candidate.exists():
            return cwd_candidate
        return ws_candidate
    return (Path.cwd() / path).resolve()


def main() -> None:
    parser = argparse.ArgumentParser(description="Compose manga pages from storyboard JSON.")
    parser.add_argument("storyboard", help="Path to storyboard JSON")
    parser.add_argument(
        "--panels-dir",
        default="out/panels",
        help="Directory containing rendered panel PNGs",
    )
    parser.add_argument("--out-dir", default="out", help="Output directory for composed pages")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=None,
        help="Optional story workspace directory (defaults to current working directory)",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Generate mock panels instead of reading rendered PNGs",
    )
    parser.add_argument(
        "--raw-panels",
        action="store_true",
        help="Skip B&W ink normalization on rendered panel PNGs",
    )
    parser.add_argument(
        "--export",
        default="",
        help="Comma-separated export formats (e.g. pdf, cbz, pdf,cbz)",
    )
    parser.add_argument(
        "--chapter-id",
        default="",
        help="Optional filename stem for PDF/CBZ export (defaults to storyboard chapter_id)",
    )
    args = parser.parse_args()

    workspace_dir = (
        _resolve_user_path(args.workspace, Path.cwd()) if args.workspace is not None else None
    )
    base_dir = workspace_dir if workspace_dir is not None else Path.cwd()
    storyboard_path = _resolve_input_path(args.storyboard, workspace_dir)
    sb = json.loads(storyboard_path.read_text(encoding="utf-8"))
    panels_dir = _resolve_user_path(args.panels_dir, base_dir)
    out_dir = _resolve_user_path(args.out_dir, base_dir)

    page_paths: list[Path] = []
    for page in sb.get("pages", []):
        pnum = page["page_number"]
        out_path = out_dir / f"page_{pnum:02d}.png"
        compose_page(page, panels_dir, out_path, mock=args.mock, raw_panels=args.raw_panels)
        page_paths.append(out_path)

    if args.export and page_paths:
        formats = {fmt.strip().lower() for fmt in args.export.split(",") if fmt.strip()}
        chapter_stem = args.chapter_id or str(sb.get("chapter_id", "chapter"))
        if "pdf" in formats:
            pdf_path = export_pdf(page_paths, out_dir / f"{chapter_stem}.pdf")
            print(f"Exported PDF -> {pdf_path}")
        if "cbz" in formats:
            cbz_path = export_cbz(page_paths, out_dir / f"{chapter_stem}.cbz")
            print(f"Exported CBZ -> {cbz_path}")


if __name__ == "__main__":
    main()
