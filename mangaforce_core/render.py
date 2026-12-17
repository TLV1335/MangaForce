"""Deterministic grayscale page assembly from existing panel images.

Same project + same panel images always produce byte-identical PNG output
on the same machine/font set. No GPU involved: this is the phase-1 proof
that the data core can produce one readable page.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from mangaforce_core.models import Bubble, Page, Panel, Project, ValidationError
from mangaforce_core.templates import panel_count, slots_for

MARGIN = 48
GUTTER = 24
BORDER_WIDTH = 6

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _crop_to_fill(image: Image.Image, width: int, height: int, anchor_x: float,
                  anchor_y: float) -> Image.Image:
    """Resize+crop ``image`` to exactly ``width``x``height`` around the anchor."""
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (max(width, round(image.width * scale)), max(height, round(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    max_left = resized.width - width
    max_top = resized.height - height
    left = min(max(round(anchor_x * resized.width - width / 2), 0), max_left)
    top = min(max(round(anchor_y * resized.height - height / 2), 0), max_top)
    return resized.crop((left, top, left + width, top + height))


def _wrap_text(draw: ImageDraw.ImageDraw, text: str,
               font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
               max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            trial = f"{current} {word}"
            if draw.textlength(trial, font=font) <= max_width:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _draw_bubble(draw: ImageDraw.ImageDraw, bubble: Bubble,
                 panel_box: tuple[int, int, int, int]) -> None:
    px, py, pw, ph = panel_box
    bubble_w = int(pw * bubble.width)
    pad_x, pad_y = 28, 20
    # Shrink the font until the wrapped text fits a sane bubble height.
    font_size = 46
    while True:
        font = _load_font(font_size)
        lines = _wrap_text(draw, bubble.text, font, bubble_w - 2 * pad_x)
        line_height = int(font_size * 1.25)
        bubble_h = len(lines) * line_height + 2 * pad_y
        if bubble_h <= ph * 0.45 or font_size <= 24:
            break
        font_size -= 4
    cx = px + int(pw * bubble.x)
    cy = py + int(ph * bubble.y)
    x0 = min(max(cx - bubble_w // 2, px + 8), px + pw - bubble_w - 8)
    y0 = min(max(cy - bubble_h // 2, py + 8), py + ph - bubble_h - 8)
    x1, y1 = x0 + bubble_w, y0 + bubble_h
    draw.rounded_rectangle((x0, y0, x1, y1), radius=min(48, bubble_h // 2),
                           fill=255, outline=0, width=5)
    text_y = y0 + pad_y
    for line in lines:
        text_w = draw.textlength(line, font=font)
        draw.text((x0 + (bubble_w - text_w) / 2, text_y), line, font=font, fill=0)
        text_y += line_height


def _draw_panel(page_image: Image.Image, draw: ImageDraw.ImageDraw, panel: Panel,
                box: tuple[int, int, int, int], base_dir: Path) -> None:
    x, y, width, height = box
    image_path = Path(panel.image_path)
    if not image_path.is_absolute():
        image_path = base_dir / image_path
    if not image_path.exists():
        raise ValidationError(f"panel {panel.id!r} image not found: {image_path}")
    with Image.open(image_path) as source:
        gray = source.convert("L")
    fitted = _crop_to_fill(gray, width, height,
                           panel.intent.anchor.x, panel.intent.anchor.y)
    page_image.paste(fitted, (x, y))
    draw.rectangle((x, y, x + width - 1, y + height - 1), outline=0, width=BORDER_WIDTH)
    for bubble in panel.bubbles:
        _draw_bubble(draw, bubble, box)


def render_page(project: Project, page: Page, base_dir: Path) -> Image.Image:
    """Render one page as a grayscale image at the project's page size."""
    project.validate()
    expected = panel_count(page.template)
    if len(page.panels) != expected:
        raise ValidationError(
            f"page {page.id!r} template {page.template!r} needs {expected} panels, "
            f"got {len(page.panels)}"
        )
    width, height = project.page_width, project.page_height
    canvas = Image.new("L", (width, height), color=255)
    draw = ImageDraw.Draw(canvas)
    usable_w = width - 2 * MARGIN
    usable_h = height - 2 * MARGIN
    for panel, (fx, fy, fw, fh) in zip(
        page.panels, slots_for(page.template, project.reading_direction), strict=True
    ):
        x = MARGIN + round(fx * usable_w) + (GUTTER // 2 if fx > 0 else 0)
        y = MARGIN + round(fy * usable_h) + (GUTTER // 2 if fy > 0 else 0)
        slot_w = round(fw * usable_w) - (GUTTER // 2 if fx > 0 else 0) \
            - (GUTTER // 2 if fx + fw < 1 else 0)
        slot_h = round(fh * usable_h) - (GUTTER // 2 if fy > 0 else 0) \
            - (GUTTER // 2 if fy + fh < 1 else 0)
        _draw_panel(canvas, draw, panel, (x, y, slot_w, slot_h), Path(base_dir))
    return canvas
