from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

import scripts.manga_compositor as mc
from scripts import pipeline_core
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
    rect_panel = Image.new("RGB", (400, 300), (230, 230, 230))
    ImageDraw.Draw(rect_panel).rectangle([40, 40, 360, 260], fill=(90, 90, 90))
    rect_panel.save(panels_dir / "rect_02.png")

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


def test_polygon_safe_box_avoids_narrow_concave_notch() -> None:
    poly = [(0, 0), (200, 0), (200, 200), (120, 200), (120, 40), (110, 40), (110, 200), (0, 200)]
    box = polygon_safe_box(poly, inset=0)
    # The safe rectangle cannot include the empty notch even if corner and
    # midpoint samples happen to lie on polygon interior.
    assert box[2] <= 110 or box[0] >= 120 or box[3] <= 40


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

    # Custom coordinates are respected unless they would cover SFX.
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
    assert not rects_overlap(custom_box, sfx_bbox)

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


def test_t05_proportional_fit_circle_anchor_and_missing_png_raises(tmp_path: Path) -> None:
    """T05: wide 1480x599 frame keeps circle aspect ratio & anchor_boxes; missing PNG raises."""
    panels_dir = tmp_path / "panels"
    panels_dir.mkdir()

    # 1) Circle on 640x512 source rendered into wide 1480x599 frame (box h=0.28 -> 599px)
    circle_img = Image.new("RGB", (640, 512), (255, 255, 255))
    ImageDraw.Draw(circle_img).ellipse([220, 156, 420, 356], fill=(10, 10, 10))
    circle_img.save(panels_dir / "p01_01.png")

    page_circle = {
        "page_number": 1,
        "layout": "custom",
        "panels": [
            {
                "panel_id": "p01_01",
                "box": [0.0, 0.0, 1.0, 0.28],
                "characters": ["minh_quan"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [],
            }
        ],
    }
    out_circle = tmp_path / "t05_circle.png"
    compose_page(page_circle, panels_dir, out_circle, mock=False, raw_panels=True)
    with Image.open(out_circle) as rendered:
        # Panel interior away from BORDER_W=6
        interior = rendered.crop((MARGIN + 10, MARGIN + 10, MARGIN + 1470, MARGIN + 589))
        dark_coords = [
            (x, y)
            for y in range(interior.height)
            for x in range(interior.width)
            if interior.getpixel((x, y))[0] < 50  # type: ignore[index]
        ]
        assert dark_coords
        cw = max(x for x, _ in dark_coords) - min(x for x, _ in dark_coords) + 1
        ch = max(y for _, y in dark_coords) - min(y for _, y in dark_coords) + 1
        assert cw > 150 and ch > 150
        assert abs((cw / ch) - 1.0) <= 0.02

    # 2) Top-edge anchor_boxes preserved despite center crop_anchor on wide 1480x599 frame
    anchor_img = Image.new("RGB", (640, 512), (255, 255, 255))
    ImageDraw.Draw(anchor_img).rectangle([64, 26, 192, 102], fill=(12, 12, 12))
    anchor_img.save(panels_dir / "p01_02.png")

    page_anchor = {
        "page_number": 1,
        "layout": "custom",
        "panels": [
            {
                "panel_id": "p01_02",
                "box": [0.0, 0.0, 1.0, 0.28],
                "crop_anchor": {"x": 0.5, "y": 0.5},
                "anchor_boxes": [{"label": "button", "box": [0.1, 0.05, 0.2, 0.15]}],
                "characters": ["minh_quan"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [],
            }
        ],
    }
    out_anchor = tmp_path / "t05_anchor.png"
    compose_page(page_anchor, panels_dir, out_anchor, mock=False, raw_panels=True)
    with Image.open(out_anchor) as rendered_anchor:
        interior = rendered_anchor.crop((MARGIN + 10, MARGIN + 10, MARGIN + 1470, MARGIN + 589))
        dark_count = sum(1 for px in _get_rgb_pixels(interior) if px[0] < 50)
        assert dark_count > 1000

    # 3) Missing PNG with mock=False must raise FileNotFoundError (no silent mock fallback)
    missing_page = {
        "page_number": 1,
        "layout": "custom",
        "panels": [
            {
                "panel_id": "missing_panel",
                "box": [0.0, 0.0, 1.0, 0.5],
                "characters": ["minh_quan"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [],
            }
        ],
    }
    with pytest.raises(FileNotFoundError, match="missing_panel"):
        compose_page(missing_page, panels_dir, tmp_path / "fail.png", mock=False)


def test_p0_anchor_array_and_object_preserve_same_right_edge_content() -> None:
    image = Image.new("RGB", (100, 100), (255, 255, 255))
    ImageDraw.Draw(image).rectangle([75, 20, 94, 59], fill=(20, 20, 20))
    array_box = [0.75, 0.2, 0.2, 0.4]
    object_box = {"label": "right_edge", "box": array_box}

    x, y, w, h = pipeline_core.anchor_box_xywh(array_box)
    assert pipeline_core.anchor_box_xywh(object_box) == (x, y, w, h)
    array_result = pipeline_core.fit_image_proportional(
        image, 50, 100, crop_anchor=(0.5, 0.5), anchor_boxes=[array_box]
    )
    object_result = pipeline_core.fit_image_proportional(
        image, 50, 100, crop_anchor=(0.5, 0.5), anchor_boxes=[object_box]
    )

    assert array_result.size == object_result.size == (50, 100)
    assert ImageChops.difference(array_result, object_result).getbbox() is None
    assert sum(array_result.convert("L").histogram()[:50]) > 500


def test_p0_anchor_too_wide_warns_that_crop_cannot_preserve_it() -> None:
    image = Image.new("RGB", (200, 100), (255, 255, 255))
    with pytest.warns(UserWarning, match="anchor_boxes"):
        pipeline_core.fit_image_proportional(
            image,
            80,
            80,
            anchor_boxes=[[0.1, 0.1, 0.9, 0.8]],
        )


def test_p0_extreme_ratio_warns_before_render() -> None:
    with pytest.warns(UserWarning, match="crop"):
        pipeline_core.choose_render_dimensions(10000, 100)


def test_p0_warns_about_polygon_and_fixed_refine_crop() -> None:
    anchor = [[0.8, 0.7, 0.1, 0.1]]
    with pytest.warns(UserWarning, match="anchor_boxes.*polygon"):
        pipeline_core.cover_crop(
            (100, 100), (100, 100), anchor_boxes=anchor, polygon=[(0, 0), (100, 0), (0, 100)]
        )
    with pytest.warns(UserWarning, match="anchor_boxes.*refine"):
        pipeline_core.cover_crop((200, 100), (100, 100), anchor_boxes=anchor, fixed_center=True)


@pytest.mark.parametrize("tier", ["draft", "final"])
def test_p0_page_one_panel_dimensions_keep_crop_below_five_percent(tier: str) -> None:
    page_one_frames = [(1480, 617), (622, 417), (829, 417), (1480, 696)]
    frames = page_one_frames + [(height, width) for width, height in page_one_frames]

    for target_w, target_h in frames:
        render_w, render_h = pipeline_core.choose_render_dimensions(target_w, target_h, tier=tier)
        if tier == "draft":
            assert 950_000 <= render_w * render_h <= 1_050_000
            assert max(render_w, render_h) / min(render_w, render_h) <= 2.4
        assert render_w % 64 == render_h % 64 == 0
        scale = max(target_w / render_w, target_h / render_h)
        resized_w = round(render_w * scale)
        resized_h = round(render_h * scale)
        crop_fraction = 1 - (target_w * target_h) / (resized_w * resized_h)
        if tier == "final":
            dw, dh = pipeline_core.choose_render_dimensions(target_w, target_h, tier="draft")
            scale = max(render_w / dw, render_h / dh)
            retained = (render_w * render_h) / (round(dw * scale) * round(dh * scale))
            assert (1 - crop_fraction) * retained > 0.95
        assert crop_fraction < 0.05, (
            tier,
            (target_w, target_h),
            (render_w, render_h),
            crop_fraction,
        )


@pytest.mark.parametrize("use_polygon", [False, True])
def test_p0_compositor_dimensions_match_shared_panel_box(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, use_polygon: bool
) -> None:
    captured: list[tuple[int, int]] = []

    def fake_load_panel_image(
        panel: dict[str, object],
        panels_dir: Path,
        pw: int,
        ph: int,
        mock: bool,
        raw_panels: bool,
        preserve_tone: bool = False,
    ) -> Image.Image:
        del panel, panels_dir, mock, raw_panels, preserve_tone
        captured.append((pw, ph))
        return Image.new("RGB", (pw, ph), (255, 255, 255))

    monkeypatch.setattr(mc, "_load_panel_image", fake_load_panel_image)
    panel: dict[str, object] = {
        "panel_id": "geometry",
        "box": [0.0, 0.0, 0.42, 0.195],
        "characters": [],
        "prompt_tags": "monochrome",
        "speech_bubbles": [],
    }
    if use_polygon:
        panel["polygon"] = [[0.0, 0.0], [0.56, 0.0], [0.5, 0.5], [0.0, 0.5]]
        panel["box"] = [0.0, 0.0, 0.56, 0.5]
    expected = pipeline_core.compute_panel_box(panel)
    compose_page(
        {"page_number": 1, "layout": "custom", "panels": [panel]},
        Path("."),
        tmp_path / "geometry.png",
        mock=True,
        show_sfx=False,
    )

    assert captured == [(expected[2] - expected[0], expected[3] - expected[1])]


def test_t06_sfx_high_contrast_halo_and_flags(tmp_path: Path) -> None:
    """T06: dark SFX stays readable via white stroke halo; show_sfx & preserve_tone work."""
    panels_dir = tmp_path / "panels"
    panels_dir.mkdir()

    dark_panel = Image.new("RGB", (800, 600), (15, 15, 15))
    dark_path = panels_dir / "dark_01.png"
    dark_panel.save(dark_path)
    original_dark_bytes = dark_path.read_bytes()

    page_sfx = {
        "page_number": 1,
        "layout": "custom",
        "panels": [
            {
                "panel_id": "dark_01",
                "box": [0.0, 0.0, 0.6, 0.4],
                "sfx": "ĐOÀNG!!",
                "characters": ["hieu"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [],
            }
        ],
    }

    usable_w = PAGE_W - MARGIN * 2
    usable_h = PAGE_H - MARGIN * 2
    px0 = MARGIN
    px1 = MARGIN + int(0.6 * usable_w)
    py1 = MARGIN + int(0.4 * usable_h)
    sfx_zone = (px0 + 16, py1 - 90, min(px1 - 10, px0 + 360), py1 - 8)

    out_with_sfx = tmp_path / "with_sfx.png"
    compose_page(page_sfx, panels_dir, out_with_sfx, mock=False, raw_panels=True, show_sfx=True)
    with Image.open(out_with_sfx) as img_sfx:
        zone_pixels = _get_rgb_pixels(img_sfx.crop(sfx_zone))
        assert any(r >= 240 and g >= 240 and b >= 240 for r, g, b in zone_pixels)
        assert any(r <= 30 and g <= 30 and b <= 30 for r, g, b in zone_pixels)

    out_no_sfx = tmp_path / "no_sfx.png"
    compose_page(page_sfx, panels_dir, out_no_sfx, mock=False, raw_panels=True, show_sfx=False)
    with Image.open(out_no_sfx) as img_no_sfx:
        zone_pixels = _get_rgb_pixels(img_no_sfx.crop(sfx_zone))
        assert all(px == (15, 15, 15) for px in zone_pixels)
    assert dark_path.read_bytes() == original_dark_bytes

    # preserve_tone=True keeps midtone screentone values instead of stretching via autocontrast
    tone_panel = Image.new("RGB", (600, 600), (65, 65, 65))
    ImageDraw.Draw(tone_panel).rectangle([300, 0, 599, 599], fill=(185, 185, 185))
    tone_panel.save(panels_dir / "tone_01.png")
    page_tone = {
        "page_number": 1,
        "layout": "custom",
        "panels": [
            {
                "panel_id": "tone_01",
                "box": [0.0, 0.0, 0.5, 0.5],
                "characters": ["hieu"],
                "prompt_tags": "monochrome",
                "speech_bubbles": [],
            }
        ],
    }

    out_preserved = tmp_path / "tone_preserved.png"
    compose_page(page_tone, panels_dir, out_preserved, mock=False, preserve_tone=True)
    with Image.open(out_preserved) as img_pres:
        assert img_pres.getpixel((MARGIN + 100, MARGIN + 300)) == (65, 65, 65)
        assert img_pres.getpixel((MARGIN + 500, MARGIN + 300)) == (185, 185, 185)

    out_stretched = tmp_path / "tone_stretched.png"
    compose_page(page_tone, panels_dir, out_stretched, mock=False, preserve_tone=False)
    with Image.open(out_stretched) as img_stretch:
        left_px = img_stretch.getpixel((MARGIN + 100, MARGIN + 300))
        right_px = img_stretch.getpixel((MARGIN + 500, MARGIN + 300))
        assert left_px[0] < 20  # type: ignore[index]
        assert right_px[0] > 235  # type: ignore[index]
