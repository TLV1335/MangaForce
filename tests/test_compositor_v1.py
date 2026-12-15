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
    PAGE_H,
    PAGE_W,
    _shorten_speech_tail,
    compose_page,
    draw_speech_bubble,
    export_cbz,
    export_pdf,
    load_font,
    normalize_bw_panel,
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
