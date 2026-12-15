from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from scripts.manga_compositor import PAGE_H, PAGE_W, compose_page, draw_speech_bubble

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_FILE = ROOT / "tests" / "golden" / "demo_page_01_golden.json"


def _get_pixels(img: Image.Image) -> list[int]:
    if hasattr(img, "get_flattened_data"):
        return list(img.get_flattened_data())
    return list(img.getdata())  # type: ignore[arg-type]


def compute_visual_fingerprint(img: Image.Image) -> dict[str, object]:
    """Compute a resolution- and font-tolerant 16x16 grayscale fingerprint + ink ratio."""
    gray = img.convert("L")
    small = gray.resize((16, 16), Image.Resampling.LANCZOS)
    grid = _get_pixels(small)
    total = img.width * img.height
    dark_pixels = sum(1 for px in _get_pixels(gray) if px < 128)
    return {
        "width": img.width,
        "height": img.height,
        "mode": img.mode,
        "grid": grid,
        "ink_ratio": round(dark_pixels / total, 4),
    }


def test_demo_page_matches_golden_fingerprint(tmp_path: Path) -> None:
    sb = json.loads((ROOT / "examples" / "demo_page.json").read_text(encoding="utf-8"))
    out_file = tmp_path / "page_01.png"
    compose_page(sb["pages"][0], tmp_path, out_file, mock=True)

    with Image.open(out_file) as img:
        fp = compute_visual_fingerprint(img)

    assert (fp["width"], fp["height"]) == (PAGE_W, PAGE_H)
    golden = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
    assert fp["width"] == golden["width"]
    assert fp["height"] == golden["height"]

    cur_grid = fp["grid"]
    ref_grid = golden["grid"]
    assert isinstance(cur_grid, list) and isinstance(ref_grid, list)
    mad = sum(abs(int(a) - int(b)) for a, b in zip(cur_grid, ref_grid, strict=True)) / len(ref_grid)
    assert mad <= 6.0, f"Visual regression detected: grid MAD={mad:.2f} > 6.0"

    ink_diff = abs(float(fp["ink_ratio"]) - float(golden["ink_ratio"]))  # type: ignore[arg-type]
    assert ink_diff <= 0.03, f"Ink ratio drifted: {fp['ink_ratio']} vs {golden['ink_ratio']}"


def test_vietnamese_long_dialogue_never_overflows_narrow_panel() -> None:
    canvas = Image.new("RGB", (400, 400), (240, 240, 240))
    draw = ImageDraw.Draw(canvas)
    px0, py0, px1, py1 = 40, 40, 320, 300  # 280x260 narrow panel
    bubble = {
        "speaker": "Hiếu",
        "text": (
            "Đừng hòng chạy thoát! Mau thả cô ấy xuống ngay lập tức "
            "trước khi toàn bộ kết giới sụp đổ!"
        ),
        "pos": "top_right",
    }
    bx0, by0, bx1, by1 = draw_speech_bubble(draw, bubble, px0, py0, px1, py1)

    assert bx0 >= px0 + 8
    assert by0 >= py0 + 8
    assert bx1 <= px1 - 8
    assert by1 <= py1 - 8
    assert bx1 > bx0 and by1 > by0

    # Verify dark text ink actually rendered inside the bubble
    crop = canvas.crop((bx0 + 6, by0 + 6, bx1 - 6, by1 - 6)).convert("L")
    dark_ink = sum(1 for px in _get_pixels(crop) if px < 80)
    assert dark_ink > 20
