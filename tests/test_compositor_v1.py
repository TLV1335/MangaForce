from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

import scripts.manga_compositor as mc
from scripts.manga_compositor import (
    MARGIN,
    PAGE_H,
    PAGE_W,
    _shorten_speech_tail,
    compose_page,
    draw_speech_bubble,
    export_cbz,
    export_pdf,
    load_font,
    normalize_bw_panel,
    point_in_polygon,
    polygon_safe_box,
    rects_overlap,
)

ROOT = Path(__file__).resolve().parents[1]


def _get_rgb_pixels(img: Image.Image) -> list[tuple[int, int, int]]:
    if hasattr(img, "get_flattened_data"):
        return list(img.get_flattened_data())  # type: ignore[arg-type]
    return list(img.getdata())  # type: ignore[arg-type]


def test_normalize_bw_panel_removes_color_cast() -> None:
    tinted = Image.new("RGB", (64, 64), (210, 80, 40))
    draw = ImageDraw.Draw(tinted)
    draw.rectangle([10, 10, 50, 50], fill=(30, 160, 220))

    norm = normalize_bw_panel(tinted)
    assert norm.mode == "RGB"
    assert norm.size == (64, 64)
    pixels = _get_rgb_pixels(norm)
    assert all(r == g == b for r, g, b in pixels)


def test_diagonal_polygon_panel_renders_on_b5_page(tmp_path: Path) -> None:
    panels_dir = tmp_path / "panels"
    panels_dir.mkdir()
    # Create a saturated color panel to verify B&W normalization is applied when raw_panels=False
    real_panel = Image.new("RGB", (400, 400), (220, 40, 40))
    ImageDraw.Draw(real_panel).ellipse([80, 80, 320, 320], fill=(30, 180, 60))
    real_panel.save(panels_dir / "diag_01.png")

    page_data = {
        "page_number": 1,
        "layout": "diagonal_action",
        "panels": [
            {
                "panel_id": "diag_01",
                "box": [0.0, 0.0, 1.0, 0.5],
                "polygon": [[0.0, 0.0], [1.0, 0.0], [0.8, 0.48], [0.0, 0.35]],
                "characters": ["hieu"],
                "prompt_tags": "monochrome, slash",
                "speech_bubbles": [
                    {
                        "speaker": "Hiếu",
                        "text": "Chém đôi!",
                        "pos": "top_left",
                        "type": "shout",
                    }
                ],
            },
            {
                "panel_id": "rect_02",
                "box": [0.0, 0.52, 1.0, 0.48],
                "characters": ["hinata"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [],
            },
        ],
    }

    out_bw = tmp_path / "page_bw.png"
    compose_page(page_data, panels_dir, out_bw, mock=False, raw_panels=False)
    assert out_bw.exists()
    with Image.open(out_bw) as img:
        assert img.size == (PAGE_W, PAGE_H)
        # Sample inside diagonal polygon away from top_left bubble: normalized grayscale
        r, g, b = img.getpixel((800, 300))  # type: ignore[misc]
        assert r == g == b
        # Sample inside bbox but outside diagonal cut (bottom-right of bbox): stays canvas white
        assert img.getpixel((1500, 1000)) == (255, 255, 255)

    out_raw = tmp_path / "page_raw.png"
    compose_page(page_data, panels_dir, out_raw, mock=False, raw_panels=True)
    with Image.open(out_raw) as img_raw:
        r, g, b = img_raw.getpixel((800, 300))  # type: ignore[misc]
        assert (r, g, b) != (r, r, r)
        assert img_raw.getpixel((1500, 1000)) == (255, 255, 255)


def test_four_bubble_types_and_drag_coords_clamped() -> None:
    canvas = Image.new("RGB", (800, 800), (220, 220, 220))
    draw = ImageDraw.Draw(canvas)
    px0, py0, px1, py1 = 50, 50, 750, 750

    bubbles = [
        {
            "speaker": "A",
            "text": "Xin chào, đi hướng này!",
            "pos": "custom",
            "type": "speech",
            "x": 0.25,
            "y": 0.25,
            "tail_x": 0.42,
            "tail_y": 0.42,
        },
        {
            "speaker": "B",
            "text": "Mình đang nghĩ gì thế nhỉ?",
            "pos": "custom",
            "type": "thought",
            "x": 0.75,
            "y": 0.25,
            "tail_x": 0.58,
            "tail_y": 0.45,
        },
        {
            "speaker": "C",
            "text": "CẨN THẬN PHÍA SAU!",
            "pos": "custom",
            "type": "shout",
            "x": 0.0,
            "y": 1.0,
        },
        {
            "speaker": "Narrator",
            "text": "Đêm hôm đó, cơn mưa không dứt.",
            "pos": "custom",
            "type": "narration",
            "x": 1.0,
            "y": 1.0,
        },
    ]

    for b in bubbles:
        bx0, by0, bx1, by1 = draw_speech_bubble(draw, b, px0, py0, px1, py1)
        assert bx0 >= px0 + 8
        assert by0 >= py0 + 8
        assert bx1 <= px1 - 8
        assert by1 <= py1 - 8
        assert bx1 > bx0 and by1 > by0


def test_export_pdf_and_cbz(tmp_path: Path) -> None:
    p1 = tmp_path / "page_01.png"
    p2 = tmp_path / "page_02.png"
    Image.new("RGB", (400, 565), (255, 255, 255)).save(p1)
    Image.new("RGB", (400, 565), (240, 240, 240)).save(p2)

    out_pdf = export_pdf([p1, p2], tmp_path / "chapter.pdf")
    assert out_pdf.exists()
    pdf_bytes = out_pdf.read_bytes()
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 500

    out_cbz = export_cbz([p1, p2], tmp_path / "chapter.cbz")
    assert out_cbz.exists()
    with zipfile.ZipFile(out_cbz, "r") as zf:
        names = zf.namelist()
        assert names == ["page_01.png", "page_02.png"]


def test_cli_export_flags(tmp_path: Path) -> None:
    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch99_test",
                "reading_order": "rtl",
                "pages": [
                    {
                        "page_number": 1,
                        "layout": "2x2",
                        "panels": [
                            {
                                "panel_id": "p01_01",
                                "box": [0.0, 0.0, 1.0, 1.0],
                                "characters": ["hero"],
                                "prompt_tags": "monochrome",
                                "speech_bubbles": [],
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "manga_compositor.py"),
            str(sb_path),
            "--out-dir",
            str(out_dir),
            "--mock",
            "--export",
            "pdf,cbz",
            "--chapter-id",
            "custom_ch",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (out_dir / "page_01.png").exists()
    assert (out_dir / "custom_ch.pdf").read_bytes().startswith(b"%PDF")
    with zipfile.ZipFile(out_dir / "custom_ch.cbz", "r") as zf:
        assert "page_01.png" in zf.namelist()


def test_load_font_prefers_root_fonts_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sys_font = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    if not sys_font.exists():
        pytest.skip("System DejaVuSans-Bold.ttf not present")
    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir()
    custom_font = fonts_dir / "CustomManga.ttf"
    shutil.copy2(sys_font, custom_font)

    monkeypatch.setattr(mc, "ROOT", tmp_path)
    loaded = load_font(20)
    assert isinstance(loaded, ImageFont.FreeTypeFont)
    assert Path(str(loaded.path)).name == "CustomManga.ttf"


def test_shout_bubble_extra_padding_and_capped_speech_tail() -> None:
    canvas = Image.new("RGB", (1000, 1000), (220, 220, 220))
    draw = ImageDraw.Draw(canvas)
    px0, py0, px1, py1 = 0, 0, 1000, 1000

    speech_box = draw_speech_bubble(
        draw,
        {
            "speaker": "A",
            "text": "DỪNG LẠI!",
            "pos": "custom",
            "type": "speech",
            "x": 0.25,
            "y": 0.2,
        },
        px0,
        py0,
        px1,
        py1,
    )
    shout_box = draw_speech_bubble(
        draw,
        {
            "speaker": "A",
            "text": "DỪNG LẠI!",
            "pos": "custom",
            "type": "shout",
            "x": 0.75,
            "y": 0.2,
        },
        px0,
        py0,
        px1,
        py1,
    )
    speech_w = speech_box[2] - speech_box[0]
    speech_h = speech_box[3] - speech_box[1]
    shout_w = shout_box[2] - shout_box[0]
    shout_h = shout_box[3] - shout_box[1]
    assert shout_w >= speech_w + 28
    assert shout_h >= speech_h + 20

    # Pure geometry checks for 60% shortening & 95px cap from bubble edge
    tip_60 = _shorten_speech_tail(100, 100, 300, 200, (400, 150))
    assert tip_60[0] == pytest.approx(360.0)
    assert tip_60[1] == pytest.approx(150.0)

    tip_capped = _shorten_speech_tail(100, 100, 300, 200, (600, 150))
    assert tip_capped[0] == pytest.approx(395.0)
    assert tip_capped[1] == pytest.approx(150.0)

    # Pixel verification: long speech tail stops well before far (tail_x, tail_y) target
    tail_canvas = Image.new("RGB", (1000, 1000), (220, 220, 220))
    tail_draw = ImageDraw.Draw(tail_canvas)
    bx0, _, bx1, by1 = draw_speech_bubble(
        tail_draw,
        {
            "speaker": "A",
            "text": "Nghe rõ chưa?",
            "pos": "custom",
            "type": "speech",
            "x": 0.2,
            "y": 0.2,
            "tail_x": 0.9,
            "tail_y": 0.9,
        },
        0,
        0,
        1000,
        1000,
    )
    # Far target (900, 900) must remain untouched background, while tail renders within 95px of edge
    assert tail_canvas.getpixel((900, 900)) == (220, 220, 220)
    near_edge_crop = tail_canvas.crop((bx0, by1, min(1000, bx1 + 100), min(1000, by1 + 100)))
    assert any(px != (220, 220, 220) for px in _get_rgb_pixels(near_edge_crop))
    beyond_cap_crop = tail_canvas.crop((bx0, by1 + 105, 950, 950))
    assert all(px == (220, 220, 220) for px in _get_rgb_pixels(beyond_cap_crop))


def test_polygon_bubble_stays_strictly_inside_diagonal_cut(tmp_path: Path) -> None:
    usable_w = PAGE_W - MARGIN * 2
    usable_h = PAGE_H - MARGIN * 2
    norm_poly = [[0.42, 0.0], [1.0, 0.0], [0.58, 0.72], [0.0, 0.72]]
    pixel_poly = [
        (MARGIN + int(round(px * usable_w)), MARGIN + int(round(py * usable_h)))
        for px, py in norm_poly
    ]

    # Ray-casting boundary & interior sanity checks
    assert point_in_polygon(pixel_poly[0][0], pixel_poly[0][1], pixel_poly)
    assert point_in_polygon(MARGIN + 10, MARGIN + 10, pixel_poly) is False

    safe_box = polygon_safe_box(pixel_poly)
    assert safe_box[2] > safe_box[0] and safe_box[3] > safe_box[1]

    canvas = Image.new("RGB", (PAGE_W, PAGE_H), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    for pos in ("top_left", "bottom_right"):
        bubble_box = draw_speech_bubble(
            draw,
            {
                "speaker": "Hiếu",
                "text": "Đừng tiến lại gần vết cắt không gian này!",
                "pos": pos,
                "type": "speech",
            },
            *safe_box,
        )
        bx0, by0, bx1, by1 = bubble_box
        for cx, cy in ((bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)):
            assert point_in_polygon(cx, cy, pixel_poly), f"Corner {(cx, cy)} escaped polygon"

    # Tiny polygon fallback returns valid box inside bbox
    tiny_poly = [(10, 10), (22, 10), (18, 22), (10, 22)]
    tx0, ty0, tx1, ty1 = polygon_safe_box(tiny_poly, inset=10)
    assert 10 <= tx0 <= tx1 <= 22 and 10 <= ty0 <= ty1 <= 22

    # End-to-end compose_page leaves exterior corners purely white
    out_path = tmp_path / "diag_safe.png"
    page_data = {
        "page_number": 1,
        "layout": "diagonal_action",
        "panels": [
            {
                "panel_id": "diag_steep",
                "box": [0.0, 0.0, 1.0, 0.72],
                "polygon": norm_poly,
                "characters": ["hieu"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [
                    {
                        "speaker": "Hiếu",
                        "text": "Chặn đứng đòn chém chéo ngay tại đây!",
                        "pos": "bottom_right",
                        "type": "speech",
                    }
                ],
            }
        ],
    }
    compose_page(page_data, tmp_path, out_path, mock=True)
    with Image.open(out_path) as rendered:
        assert rendered.getpixel((MARGIN + 20, MARGIN + 20)) == (255, 255, 255)
        assert rendered.getpixel((PAGE_W - MARGIN - 20, MARGIN + int(0.68 * usable_h))) == (
            255,
            255,
            255,
        )


def test_speech_and_narration_bubbles_avoid_sfx_bbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canvas = Image.new("RGB", (800, 700), (240, 240, 240))
    draw = ImageDraw.Draw(canvas)
    px0, py0, px1, py1 = 20, 20, 760, 680
    sfx_text = "ĐOÀNG!!"
    sfx_font = load_font(44)
    raw_sfx = draw.textbbox((px0 + 24, py1 - 68), sfx_text, font=sfx_font)
    sfx_bbox = (
        max(px0, int(raw_sfx[0])),
        max(py0, int(raw_sfx[1])),
        min(px1, int(raw_sfx[2])),
        min(py1, int(raw_sfx[3])),
    )

    narration_box = draw_speech_bubble(
        draw,
        {
            "speaker": "Narrator",
            "text": "Tiếng sấm vang dội khắp thung lũng.",
            "pos": "bottom_left",
            "type": "narration",
        },
        px0,
        py0,
        px1,
        py1,
        avoid_rects=[sfx_bbox],
    )
    assert not rects_overlap(narration_box, sfx_bbox)

    speech_box = draw_speech_bubble(
        draw,
        {
            "speaker": "Hinata",
            "text": "Cẩn thận phía dưới!",
            "pos": "bottom_left",
            "type": "speech",
        },
        px0,
        py0,
        px1,
        py1,
        avoid_rects=[sfx_bbox, narration_box],
    )
    assert not rects_overlap(speech_box, sfx_bbox)
    assert not rects_overlap(speech_box, narration_box)

    # Custom drag coords (pos="custom") must not jump away from avoid_rects
    custom_box = draw_speech_bubble(
        draw,
        {
            "speaker": "Hiếu",
            "text": "Giữ nguyên vị trí.",
            "pos": "custom",
            "type": "speech",
            "x": 0.15,
            "y": 0.92,
        },
        px0,
        py0,
        px1,
        py1,
        avoid_rects=[sfx_bbox],
    )
    assert custom_box[3] > sfx_bbox[1]

    # End-to-end compose_page wires sfx_bbox and previous bubbles into avoid_rects
    captured: list[tuple[tuple[int, int, int, int], list[tuple[int, int, int, int]]]] = []
    orig_draw_bubble = mc.draw_speech_bubble

    def _spy_draw_bubble(
        d: ImageDraw.ImageDraw,
        bubble: dict[str, object],
        bx0: int,
        by0: int,
        bx1: int,
        by1: int,
        avoid_rects: list[tuple[int, int, int, int]] | None = None,
    ) -> tuple[int, int, int, int]:
        snapshot = list(avoid_rects) if avoid_rects else []
        res = orig_draw_bubble(d, bubble, bx0, by0, bx1, by1, avoid_rects=avoid_rects)
        captured.append((res, snapshot))
        return res

    monkeypatch.setattr(mc, "draw_speech_bubble", _spy_draw_bubble)
    page_data = {
        "page_number": 1,
        "layout": "single",
        "panels": [
            {
                "panel_id": "sfx_panel",
                "box": [0.0, 0.0, 0.6, 0.5],
                "sfx": "ĐOÀNG!!",
                "characters": ["hieu"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [
                    {
                        "speaker": "Narrator",
                        "text": "Khoảnh khắc ấy không thể quay đầu.",
                        "pos": "bottom_left",
                        "type": "narration",
                    },
                    {
                        "speaker": "Hiếu",
                        "text": "Chạy ngay!",
                        "pos": "bottom_left",
                        "type": "speech",
                    },
                ],
            }
        ],
    }
    compose_page(page_data, tmp_path, tmp_path / "sfx_avoid.png", mock=True)
    assert len(captured) == 2
    first_box, first_avoid = captured[0]
    second_box, second_avoid = captured[1]
    assert len(first_avoid) == 1
    assert not rects_overlap(first_box, first_avoid[0])
    assert len(second_avoid) == 2
    assert not rects_overlap(second_box, second_avoid[0])
    assert not rects_overlap(second_box, second_avoid[1])
