#!/usr/bin/env python3
"""Shared geometry, hashing, approval gates, run ledger, and nēmu renderer for MangaForge."""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import tempfile
import textwrap
import warnings
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[1]

PAGE_W = 1600
PAGE_H = 2260
MARGIN = 60
BORDER_W = 6

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ChangeKind = Literal["none", "dialogue_only", "layout_changed", "visual_changed"]
FontType = ImageFont.FreeTypeFont | ImageFont.ImageFont


# ---------------------------------------------------------------------------
# Hashing & Canonical Serialization
# ---------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    """Return 64-character lowercase SHA-256 hex digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str) -> str:
    """Return 64-character lowercase SHA-256 hex digest of a file."""
    file_path = Path(path)
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(SHA256_RE.fullmatch(value))


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, payload: Any) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# Shared Frame Geometry
# ---------------------------------------------------------------------------


def _is_normalized_coords(values: Sequence[float]) -> bool:
    return all(0.0 <= float(v) <= 1.0 for v in values)


def compute_panel_polygon(
    panel: dict[str, Any],
    page_w: int = PAGE_W,
    page_h: int = PAGE_H,
    margin: int = MARGIN,
) -> list[tuple[int, int]] | None:
    """Return pixel polygon vertices [(x, y), ...] if panel defines a valid polygon."""
    raw_poly = panel.get("polygon")
    if not isinstance(raw_poly, list) or len(raw_poly) < 3:
        return None
    flat_coords: list[float] = []
    pairs: list[tuple[float, float]] = []
    for pt in raw_poly:
        if not isinstance(pt, (list, tuple)) or len(pt) < 2:
            return None
        fx, fy = float(pt[0]), float(pt[1])
        flat_coords.extend((fx, fy))
        pairs.append((fx, fy))

    if _is_normalized_coords(flat_coords):
        usable_w = max(1, page_w - margin * 2)
        usable_h = max(1, page_h - margin * 2)
        return [
            (margin + int(round(fx * usable_w)), margin + int(round(fy * usable_h)))
            for fx, fy in pairs
        ]
    return [(int(round(fx)), int(round(fy))) for fx, fy in pairs]


def compute_panel_box(
    panel: dict[str, Any],
    page_w: int = PAGE_W,
    page_h: int = PAGE_H,
    margin: int = MARGIN,
) -> tuple[int, int, int, int]:
    """Return integer pixel bounding box (x0, y0, x1, y1) from polygon or bbox/box."""
    poly_pts = compute_panel_polygon(panel, page_w=page_w, page_h=page_h, margin=margin)
    if poly_pts is not None:
        xs = [pt[0] for pt in poly_pts]
        ys = [pt[1] for pt in poly_pts]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        return (x0, y0, max(x0 + 1, x1), max(y0 + 1, y1))

    raw_box = panel.get("bbox") if panel.get("bbox") is not None else panel.get("box")
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) < 4:
        raw_box = [0.0, 0.0, 0.5, 0.5]

    xp, yp, wp, hp = (float(v) for v in raw_box[:4])
    if _is_normalized_coords((xp, yp, wp, hp)):
        usable_w = max(1, page_w - margin * 2)
        usable_h = max(1, page_h - margin * 2)
        x0 = margin + int(round(xp * usable_w))
        y0 = margin + int(round(yp * usable_h))
        pw = max(1, int(round(wp * usable_w)))
        ph = max(1, int(round(hp * usable_h)))
        return (x0, y0, x0 + pw, y0 + ph)

    x0 = int(round(xp))
    y0 = int(round(yp))
    pw = max(1, int(round(wp)))
    ph = max(1, int(round(hp)))
    return (x0, y0, x0 + pw, y0 + ph)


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


def rect_inside_polygon(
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
    if not all(point_in_polygon(px, py, poly) for px, py in pts):
        return False
    # A narrow concave notch can enter the rectangle between the sampled points.
    # Reject any polygon edge that crosses its open interior.
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1], strict=True):
        low, high = 0.0, 1.0
        for origin, delta, lower, upper in (
            (x0, x1 - x0, rx0, rx1),
            (y0, y1 - y0, ry0, ry1),
        ):
            if delta == 0:
                if not lower < origin < upper:
                    break
            else:
                a, b = (lower - origin) / delta, (upper - origin) / delta
                low, high = max(low, min(a, b)), min(high, max(a, b))
                if low >= high:
                    break
        else:
            if low < high:
                return False
    return True


def _cover_size(w: int, h: int, tw: int, th: int) -> tuple[int, int]:
    scale = max(tw / w, th / h)
    return max(tw, round(w * scale)), max(th, round(h * scale))


def choose_render_dimensions(
    target_w: int | float,
    target_h: int | float,
    tier: str = "final",
) -> tuple[int, int]:
    """Search both latent axes against the same rounded cover crop used on the page."""
    tw, th = max(1, round(target_w)), max(1, round(target_h))

    def retained(w: int, h: int, dest_w: int, dest_h: int) -> float:
        sw, sh = _cover_size(w, h, dest_w, dest_h)
        return dest_w * dest_h / (sw * sh)

    draft_sizes = (
        (w, h)
        for w in range(640, 1537, 64)
        for h in range(640, 1537, 64)
        if 950_000 <= w * h <= 1_050_000 and max(w, h) <= 2.4 * min(w, h)
    )
    draft = min(
        draft_sizes, key=lambda d: (1 - retained(d[0], d[1], tw, th), abs(d[0] * d[1] - 1_000_000))
    )
    size = draft
    if tier != "draft":

        def final_score(d: tuple[int, int]) -> tuple[bool, float, float]:
            keep = retained(*draft, *d) * retained(d[0], d[1], tw, th)
            return keep <= 0.95, abs(d[0] * d[1] - 1024**2) if keep > 0.95 else 1 - keep, 1 - keep

        size = min(
            ((w, h) for w in range(256, 1473, 64) for h in range(256, 1473, 64)), key=final_score
        )
    loss = 1 - retained(*size, tw, th)
    if loss >= 0.05:
        warnings.warn(f"{tw}x{th}: {size} {tier} requires {loss:.2%} crop", stacklevel=2)
    return size


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


def _resolve_crop_anchor(
    crop_anchor: str | Sequence[float] | dict[str, float] | None,
) -> tuple[float, float]:
    named: dict[str, tuple[float, float]] = {
        "center": (0.5, 0.5),
        "top": (0.5, 0.0),
        "bottom": (0.5, 1.0),
        "left": (0.0, 0.5),
        "right": (1.0, 0.5),
        "top_left": (0.0, 0.0),
        "top_right": (1.0, 0.0),
        "bottom_left": (0.0, 1.0),
        "bottom_right": (1.0, 1.0),
    }
    if crop_anchor is None:
        return (0.5, 0.5)
    if isinstance(crop_anchor, str):
        return named.get(crop_anchor.strip().lower(), (0.5, 0.5))
    if isinstance(crop_anchor, dict):
        return _clamp01(float(crop_anchor["x"])), _clamp01(float(crop_anchor["y"]))
    if len(crop_anchor) == 2:
        return (_clamp01(float(crop_anchor[0])), _clamp01(float(crop_anchor[1])))
    if len(crop_anchor) >= 4:
        return (
            _clamp01((float(crop_anchor[0]) + float(crop_anchor[2])) / 2.0),
            _clamp01((float(crop_anchor[1]) + float(crop_anchor[3])) / 2.0),
        )
    return (0.5, 0.5)


def anchor_box_xywh(item: Any) -> tuple[float, float, float, float]:
    """Parse both storyboard forms as normalized origin and extent, never corners."""
    box = item.get("box") if isinstance(item, dict) else item
    if (
        not isinstance(box, (list, tuple))
        or len(box) != 4
        or not all(type(v) in (int, float) and 0 <= v <= 1 for v in box)
    ):
        raise ValueError("must be [x, y, w, h] normalized to [0, 1]")
    x, y, w, h = map(float, box)
    if w <= 0 or h <= 0 or x + w > 1 + 1e-9 or y + h > 1 + 1e-9:
        raise ValueError("out of [0, 1] bounds or empty")
    return x, y, w, h


def _normalize_anchor_boxes(
    anchor_boxes: Sequence[Any] | None,
    scaled_w: int,
    scaled_h: int,
) -> list[tuple[float, float, float, float]]:
    """Convert normalized XYWH into pixel bounds exactly once."""
    if not anchor_boxes:
        return []
    items = [anchor_boxes] if isinstance(anchor_boxes[0], (int, float)) else anchor_boxes
    boxes = []
    for item in items:
        x, y, w, h = anchor_box_xywh(item)
        boxes.append((x * scaled_w, y * scaled_h, (x + w) * scaled_w, (y + h) * scaled_h))
    return boxes


def cover_crop(
    source_size: tuple[int, int],
    target_size: tuple[int, int],
    crop_anchor: str | Sequence[float] | dict[str, float] | None = None,
    anchor_boxes: Sequence[Any] | None = None,
    *,
    panel_id: str = "",
    polygon: list[tuple[int, int]] | None = None,
    fixed_center: bool = False,
) -> tuple[tuple[int, int], tuple[int, int, int, int]]:
    """Plan the resize and integer crop window before rendering or compositing."""
    tw, th = target_size
    sw, sh = _cover_size(*source_size, tw, th)
    ax, ay = _resolve_crop_anchor(crop_anchor)
    bounds = _normalize_anchor_boxes(anchor_boxes, sw, sh)

    def origin(axis: int, scaled: int, target: int, anchor: float) -> int:
        start = round(anchor * scaled - target / 2)
        low, high = 0, scaled - target
        if bounds:
            first = min(box[axis] for box in bounds)
            last = max(box[axis + 2] for box in bounds)
            # Ignore sub-pixel floating point noise at integer boundaries.
            low = max(low, math.ceil(last - target - 1e-9))
            high = min(high, math.floor(first + 1e-9))
            if fixed_center:
                center = (scaled - target) // 2
                if not low <= center <= high:
                    warnings.warn(
                        f"{panel_id} anchor_boxes clipped by refine crop on {'xy'[axis]} axis",
                        stacklevel=3,
                    )
                return center
            if low > high:
                warnings.warn(
                    f"{panel_id} anchor_boxes cannot fit on {'xy'[axis]} axis "
                    f"({first:.2f}..{last:.2f} in {target}px), crop will clip content",
                    stacklevel=3,
                )
                return min(max(0, round((first + last - target) / 2)), scaled - target)
        return min(max(start, low), high)

    x = origin(0, sw, tw, ax)
    y = origin(1, sh, th, ay)
    if bounds and polygon:
        left = min(pt[0] for pt in polygon) - x
        top = min(pt[1] for pt in polygon) - y
        for index, (x0, y0, x1, y1) in enumerate(bounds):
            if not rect_inside_polygon(
                left + math.floor(x0),
                top + math.floor(y0),
                left + math.ceil(x1),
                top + math.ceil(y1),
                polygon,
            ):
                warnings.warn(
                    f"{panel_id} anchor_boxes[{index}] will be clipped by polygon",
                    stacklevel=2,
                )
    return (sw, sh), (x, y, x + tw, y + th)


def fit_image_proportional(
    img: Image.Image,
    target_w: int,
    target_h: int,
    crop_anchor: str | Sequence[float] | dict[str, float] | None = None,
    anchor_boxes: Sequence[Any] | None = None,
    *,
    panel_id: str = "",
    polygon: list[tuple[int, int]] | None = None,
) -> Image.Image:
    """Proportionally cover-scale and crop img to (target_w, target_h) without distortion."""
    if min(img.size) <= 0:
        raise ValueError(f"Invalid source image size: {img.size}")
    size, window = cover_crop(
        img.size,
        (max(1, int(target_w)), max(1, int(target_h))),
        crop_anchor,
        anchor_boxes,
        panel_id=panel_id,
        polygon=polygon,
    )
    resized = img if size == img.size else img.resize(size, Image.Resampling.LANCZOS)
    return resized.crop(window)


# ---------------------------------------------------------------------------
# Storyboard Hashing & Change Classification
# ---------------------------------------------------------------------------


def _canonical_bubble_for_nemu(bubble: dict[str, Any]) -> dict[str, Any]:
    meaning = bubble.get("intent") or bubble.get("meaning")
    if meaning is not None:
        text_key = " ".join(str(meaning).split())
    else:
        text_key = " ".join(str(bubble.get("text", "")).split())
    return {
        "speaker": str(bubble.get("speaker", "")),
        "type": str(bubble.get("type", "speech")),
        "meaning": text_key,
    }


def _canonical_bubble_for_layout(bubble: dict[str, Any]) -> dict[str, Any]:
    return {
        "speaker": str(bubble.get("speaker", "")),
        "text": str(bubble.get("text", "")),
        "pos": str(bubble.get("pos", "top_right")),
        "type": str(bubble.get("type", "speech")),
        "x": bubble.get("x"),
        "y": bubble.get("y"),
        "tail_x": bubble.get("tail_x"),
        "tail_y": bubble.get("tail_y"),
        "intent": bubble.get("intent"),
        "meaning": bubble.get("meaning"),
    }


def _nemu_payload(storyboard_page: dict[str, Any]) -> dict[str, Any]:
    panels_out: list[dict[str, Any]] = []
    for panel in storyboard_page.get("panels", []):
        if not isinstance(panel, dict):
            continue
        panels_out.append(
            {
                "panel_id": panel.get("panel_id"),
                "beat_id": panel.get("beat_id"),
                "source_ref": panel.get("source_ref"),
                "scene_id": panel.get("scene_id"),
                "continuity_from": panel.get("continuity_from"),
                "adaptation_choices": panel.get("adaptation_choices"),
                "box": panel.get("box"),
                "bbox": panel.get("bbox"),
                "polygon": panel.get("polygon"),
                "camera": panel.get("camera"),
                "pose_id": panel.get("pose_id"),
                "characters": panel.get("characters", []),
                "action": panel.get("action"),
                **{k: panel[k] for k in ("state", "acting") if k in panel},
                "composition": panel.get("composition"),
                "environment": panel.get("environment"),
                "must_show": panel.get("must_show"),
                "face_expected": panel.get("face_expected"),
                "prompt_tags": panel.get("prompt_tags", ""),
                "negative_tags": panel.get("negative_tags"),
                "regions": panel.get("regions"),
                "speedlines": bool(panel.get("speedlines", False)),
                "sfx": panel.get("sfx"),
                "speech_bubbles": [
                    _canonical_bubble_for_nemu(b)
                    for b in panel.get("speech_bubbles", [])
                    if isinstance(b, dict)
                ],
            }
        )
    return {
        "page_number": storyboard_page.get("page_number"),
        "layout": storyboard_page.get("layout"),
        "reading_order": storyboard_page.get("reading_order"),
        "panels": panels_out,
    }


def _layout_payload(storyboard_page: dict[str, Any]) -> dict[str, Any]:
    panels_out: list[dict[str, Any]] = []
    for panel in storyboard_page.get("panels", []):
        if not isinstance(panel, dict):
            continue
        panels_out.append(
            {
                "panel_id": panel.get("panel_id"),
                "box": panel.get("box"),
                "bbox": panel.get("bbox"),
                "polygon": panel.get("polygon"),
                "crop": panel.get("crop"),
                "crop_anchor": panel.get("crop_anchor"),
                "anchor_boxes": panel.get("anchor_boxes"),
                "speedlines": bool(panel.get("speedlines", False)),
                "sfx": panel.get("sfx"),
                "speech_bubbles": [
                    _canonical_bubble_for_layout(b)
                    for b in panel.get("speech_bubbles", [])
                    if isinstance(b, dict)
                ],
            }
        )
    return {
        "nemu_sha256": compute_nemu_hash(storyboard_page),
        "page_number": storyboard_page.get("page_number"),
        "layout": storyboard_page.get("layout"),
        "reading_order": storyboard_page.get("reading_order"),
        "panels": panels_out,
    }


def compute_nemu_hash(storyboard_page: dict[str, Any]) -> str:
    """Compute canonical 64-char SHA-256 hash of nēmu-level story & visual intent."""
    return sha256_bytes(_canonical_json_bytes(_nemu_payload(storyboard_page)))


def compute_layout_hash(storyboard_page: dict[str, Any]) -> str:
    """Compute canonical 64-char SHA-256 hash of page layout, crops, and dialogue placement."""
    return sha256_bytes(_canonical_json_bytes(_layout_payload(storyboard_page)))


def _panel_visual_spec(panel: dict[str, Any]) -> dict[str, Any]:
    return {
        "panel_id": panel.get("panel_id"),
        "beat_id": panel.get("beat_id"),
        "source_ref": panel.get("source_ref"),
        "scene_id": panel.get("scene_id"),
        "continuity_from": panel.get("continuity_from"),
        "adaptation_choices": panel.get("adaptation_choices"),
        "camera": panel.get("camera"),
        "pose_id": panel.get("pose_id"),
        "characters": panel.get("characters", []),
        "action": panel.get("action"),
        **{k: panel[k] for k in ("state", "acting") if k in panel},
        "composition": panel.get("composition"),
        "environment": panel.get("environment"),
        "must_show": panel.get("must_show"),
        "face_expected": panel.get("face_expected"),
        "prompt_tags": panel.get("prompt_tags", ""),
        "negative_tags": panel.get("negative_tags"),
        "regions": panel.get("regions"),
        "speedlines": bool(panel.get("speedlines", False)),
    }


def _panel_layout_spec(panel: dict[str, Any]) -> dict[str, Any]:
    return {
        "panel_id": panel.get("panel_id"),
        "box": panel.get("box"),
        "bbox": panel.get("bbox"),
        "polygon": panel.get("polygon"),
        "crop": panel.get("crop"),
        "crop_anchor": panel.get("crop_anchor"),
        "anchor_boxes": panel.get("anchor_boxes"),
    }


def _panel_dialogue_spec(panel: dict[str, Any]) -> dict[str, Any]:
    return {
        "sfx": panel.get("sfx"),
        "speech_bubbles": [
            _canonical_bubble_for_layout(b)
            for b in panel.get("speech_bubbles", [])
            if isinstance(b, dict)
        ],
    }


def classify_storyboard_change(old_page: dict[str, Any], new_page: dict[str, Any]) -> ChangeKind:
    """Classify changes between two versions of a storyboard page deterministically."""
    old_panels = [p for p in old_page.get("panels", []) if isinstance(p, dict)]
    new_panels = [p for p in new_page.get("panels", []) if isinstance(p, dict)]

    old_by_id = {str(p.get("panel_id", idx)): p for idx, p in enumerate(old_panels)}
    new_by_id = {str(p.get("panel_id", idx)): p for idx, p in enumerate(new_panels)}

    if set(old_by_id) != set(new_by_id) or len(old_panels) != len(new_panels):
        return "visual_changed"

    for pid in old_by_id:
        if _panel_visual_spec(old_by_id[pid]) != _panel_visual_spec(new_by_id[pid]):
            return "visual_changed"

    old_order = [str(p.get("panel_id", idx)) for idx, p in enumerate(old_panels)]
    new_order = [str(p.get("panel_id", idx)) for idx, p in enumerate(new_panels)]
    if (
        old_page.get("page_number") != new_page.get("page_number")
        or old_page.get("layout") != new_page.get("layout")
        or old_page.get("reading_order") != new_page.get("reading_order")
        or old_order != new_order
        or [_panel_layout_spec(p) for p in old_panels]
        != [_panel_layout_spec(p) for p in new_panels]
    ):
        return "layout_changed"

    if [_panel_dialogue_spec(p) for p in old_panels] != [
        _panel_dialogue_spec(p) for p in new_panels
    ]:
        return "dialogue_only"

    return "none"


# ---------------------------------------------------------------------------
# Gate A / Gate B Approval State & Run Ledger
# ---------------------------------------------------------------------------


def approval_path(chapter_out_dir: Path | str, page_num: int) -> Path:
    """Return path to page approval state JSON under <chapter_out_dir>/approvals/."""
    return Path(chapter_out_dir) / "approvals" / f"page_{page_num:02d}.json"


def load_page_approval(chapter_out_dir: Path | str, page_num: int) -> dict[str, Any]:
    """Read approval state JSON for a page, returning {} if absent."""
    path = approval_path(chapter_out_dir, page_num)
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Approval file must be a JSON object: {path}")
    return raw


def save_page_approval(chapter_out_dir: Path | str, page_num: int, data: dict[str, Any]) -> Path:
    """Atomically write page approval state JSON."""
    path = approval_path(chapter_out_dir, page_num)
    payload = dict(data)
    payload.setdefault("page_number", page_num)
    payload["updated_at"] = _utc_now_iso()
    _atomic_write_json(path, payload)
    return path


def approve_gate_a(
    chapter_out_dir: Path | str,
    page_num: int,
    page_data: dict[str, Any],
    *,
    chapter_id: str = "",
    approved_by: str = "user",
    plot_version: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Record Gate A (nēmu) approval for a storyboard page."""
    nemu_hash = compute_nemu_hash(page_data)
    now = _utc_now_iso()
    existing = load_page_approval(chapter_out_dir, page_num)
    nemu_rec = {
        "approved": True,
        "approved_by": approved_by,
        "approved_at": now,
        "plot_version": plot_version,
        "nemu_sha256": nemu_hash,
        "notes": notes,
    }
    existing["chapter_id"] = chapter_id or existing.get("chapter_id", "")
    existing["page_number"] = page_num
    existing["nemu_approval"] = nemu_rec
    existing["approved_nemu_hash"] = nemu_hash

    # Invalidate stale Gate B if Gate A hash changed
    prev_b = existing.get("page_approval") or existing.get("draft_approval")
    if isinstance(prev_b, dict) and prev_b.get("nemu_sha256") != nemu_hash:
        existing["draft_approval"] = None
        existing["page_approval"] = None
        existing["approved_layout_hash"] = None
        existing["approved_sources"] = {}

    save_page_approval(chapter_out_dir, page_num, existing)
    return existing


def _resolve_source_entry(
    chapter_out_dir: Path,
    entry: str | Path | dict[str, Any],
) -> dict[str, Any]:
    if isinstance(entry, dict):
        raw_png = entry.get("source_png") or entry.get("path")
        if not raw_png:
            raise ValueError("Approved source entry is missing 'source_png'")
        src_path = Path(str(raw_png))
        resolved = src_path if src_path.is_absolute() else (chapter_out_dir / src_path)
        if not resolved.is_file():
            raise FileNotFoundError(f"Approved source PNG not found: {resolved}")
        sha = entry.get("source_sha256") or sha256_file(resolved)
        if not _is_sha256(sha):
            raise ValueError(f"Invalid source_sha256 for {resolved}: {sha!r}")
        return {
            **entry,
            "source_png": str(raw_png),
            "source_sha256": sha,
        }

    src_path = Path(entry)
    resolved = src_path if src_path.is_absolute() else (chapter_out_dir / src_path)
    if not resolved.is_file():
        raise FileNotFoundError(f"Approved source PNG not found: {resolved}")
    return {
        "source_png": str(entry),
        "source_sha256": sha256_file(resolved),
    }


def approve_gate_b(
    chapter_out_dir: Path | str,
    page_num: int,
    page_data: dict[str, Any],
    approved_sources: dict[str, str | Path | dict[str, Any]],
    *,
    approved_by: str = "user",
    composed_draft_path: Path | str | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Record Gate B (composed draft + verified source PNGs) approval."""
    ok_a, reason_a = check_gate_a(chapter_out_dir, page_num, page_data)
    if not ok_a:
        raise ValueError(f"Cannot approve Gate B before Gate A: {reason_a}")

    out_dir = Path(chapter_out_dir)
    expected_ids = [str(p["panel_id"]) for p in page_data.get("panels", [])]
    if not expected_ids:
        raise ValueError("Page has no panels to approve")

    normalized_sources: dict[str, dict[str, Any]] = {}
    for pid in expected_ids:
        if pid not in approved_sources:
            raise ValueError(f"Missing approved source for panel {pid!r}")
        normalized_sources[pid] = _resolve_source_entry(out_dir, approved_sources[pid])

    nemu_hash = compute_nemu_hash(page_data)
    layout_hash = compute_layout_hash(page_data)
    draft_sha: str | None = None
    if composed_draft_path is not None:
        draft_p = Path(composed_draft_path)
        resolved_draft = draft_p if draft_p.is_absolute() else (out_dir / draft_p)
        if not resolved_draft.is_file():
            raise FileNotFoundError(f"Composed draft PNG not found: {resolved_draft}")
        draft_sha = sha256_file(resolved_draft)

    now = _utc_now_iso()
    b_record = {
        "approved": True,
        "approved_by": approved_by,
        "approved_at": now,
        "nemu_sha256": nemu_hash,
        "layout_sha256": layout_hash,
        "composed_draft_sha256": draft_sha,
        "panel_order": expected_ids,
        "approved_sources": normalized_sources,
        "notes": notes,
    }

    existing = load_page_approval(out_dir, page_num)
    existing["draft_approval"] = b_record
    existing["page_approval"] = b_record
    existing["approved_nemu_hash"] = nemu_hash
    existing["approved_layout_hash"] = layout_hash
    existing["approved_sources"] = normalized_sources
    save_page_approval(out_dir, page_num, existing)
    return existing


def invalidate_approvals(
    chapter_out_dir: Path | str,
    page_num: int,
    change_kind: ChangeKind,
) -> dict[str, Any]:
    """Invalidate Gate A/B approval records according to change classification."""
    existing = load_page_approval(chapter_out_dir, page_num)
    if not existing or change_kind == "none":
        return existing

    if change_kind in {"layout_changed", "visual_changed"}:
        existing["nemu_approval"] = None
        existing["approved_nemu_hash"] = None

    existing["draft_approval"] = None
    existing["page_approval"] = None
    existing["approved_layout_hash"] = None
    existing["approved_sources"] = {}
    save_page_approval(chapter_out_dir, page_num, existing)
    return existing


def check_gate_a(
    chapter_out_dir: Path | str,
    page_num: int,
    page_data: dict[str, Any],
) -> tuple[bool, str]:
    """Verify Gate A (nēmu) approval exists and matches current storyboard page hash."""
    try:
        data = load_page_approval(chapter_out_dir, page_num)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return (False, f"Gate A unreadable: {exc}")

    if not data:
        return (False, f"Gate A missing: no approval record for page {page_num}")

    nemu_rec = data.get("nemu_approval")
    if not isinstance(nemu_rec, dict) or nemu_rec.get("approved") is not True:
        return (False, f"Gate A not approved for page {page_num}")

    approved_hash = nemu_rec.get("nemu_sha256") or data.get("approved_nemu_hash")
    if not _is_sha256(approved_hash):
        return (False, "Gate A invalid: missing 64-char nemu_sha256")

    current_hash = compute_nemu_hash(page_data)
    if approved_hash != current_hash:
        return (False, "Gate A stale: storyboard nēmu changed since approval")

    return (True, "Gate A approved")


def check_gate_b(
    chapter_out_dir: Path | str,
    page_num: int,
    page_data: dict[str, Any],
) -> tuple[bool, str]:
    """Verify Gate A + Gate B approval, layout hash, and every source PNG's SHA-256."""
    ok_a, reason_a = check_gate_a(chapter_out_dir, page_num, page_data)
    if not ok_a:
        return (False, f"Gate B blocked: {reason_a}")

    out_dir = Path(chapter_out_dir)
    data = load_page_approval(out_dir, page_num)
    b_rec = data.get("page_approval") or data.get("draft_approval")
    if not isinstance(b_rec, dict) or b_rec.get("approved") is not True:
        return (False, f"Gate B not approved for page {page_num}")

    current_nemu = compute_nemu_hash(page_data)
    if b_rec.get("nemu_sha256") != current_nemu:
        return (False, "Gate B stale: references an older Gate A approval")

    approved_layout = b_rec.get("layout_sha256") or data.get("approved_layout_hash")
    if not _is_sha256(approved_layout):
        return (False, "Gate B invalid: missing 64-char layout_sha256")

    if approved_layout != compute_layout_hash(page_data):
        return (False, "Gate B stale: page layout or dialogue changed since approval")

    panels = [p for p in page_data.get("panels", []) if isinstance(p, dict)]
    expected_ids = [str(p["panel_id"]) for p in panels]
    if not expected_ids:
        return (False, "Gate B invalid: storyboard page contains no panels")

    recorded_order = b_rec.get("panel_order")
    if isinstance(recorded_order, list) and recorded_order != expected_ids:
        return (False, "Gate B stale: panel reading order changed since approval")

    sources = b_rec.get("approved_sources") or data.get("approved_sources")
    if not isinstance(sources, dict):
        return (False, "Gate B invalid: missing approved_sources")

    for pid in expected_ids:
        entry = sources.get(pid)
        if not isinstance(entry, dict):
            return (False, f"Gate B incomplete: missing approved source for {pid}")
        raw_png = entry.get("source_png")
        expected_sha = entry.get("source_sha256")
        if not raw_png or not _is_sha256(expected_sha):
            return (False, f"Gate B invalid: panel {pid} missing source_png or sha256")
        src_path = Path(str(raw_png))
        resolved = src_path if src_path.is_absolute() else (out_dir / src_path)
        if not resolved.is_file():
            return (False, f"Gate B missing file for {pid}: {resolved}")
        actual_sha = sha256_file(resolved)
        if actual_sha != expected_sha:
            return (False, f"Gate B hash mismatch for {pid}: file modified since approval")

    return (True, "Gate B approved")


# ---------------------------------------------------------------------------
# Run Ledger (<chapter_out_dir>/runs/<run_id>/page_<NN>.json)
# ---------------------------------------------------------------------------


_REDACTED_KEYS = {"token", "api_token", "auth_token", "server_url", "tunnel_url"}


def _sanitize_ledger_obj(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _sanitize_ledger_obj(v)
            for k, v in value.items()
            if str(k).lower() not in _REDACTED_KEYS
        }
    if isinstance(value, list):
        return [_sanitize_ledger_obj(item) for item in value]
    return value


def run_record_path(chapter_out_dir: Path | str, run_id: str, page_number: int) -> Path:
    """Return path to a run ledger JSON file."""
    return Path(chapter_out_dir) / "runs" / run_id / f"page_{page_number:02d}.json"


def create_run_record(
    chapter_id: str,
    page_number: int,
    run_id: str,
    stage: str,
    *,
    storyboard_sha256: str | None = None,
    nemu_sha256: str | None = None,
    layout_sha256: str | None = None,
    nemu_approval: dict[str, Any] | None = None,
    page_approval: dict[str, Any] | None = None,
    panels: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a minimal per-page run ledger record."""
    return {
        "chapter_id": chapter_id,
        "page_number": page_number,
        "run_id": run_id,
        "stage": stage,
        "created_at": _utc_now_iso(),
        "storyboard_sha256": storyboard_sha256,
        "nemu_sha256": nemu_sha256,
        "layout_sha256": layout_sha256,
        "nemu_approval": nemu_approval,
        "panels": panels or [],
        "page_approval": page_approval,
    }


def write_run_record(
    chapter_out_dir: Path | str,
    run_id: str,
    page_number: int,
    record: dict[str, Any],
) -> Path:
    """Atomically persist a run ledger record, stripping any secret/tunnel fields."""
    path = run_record_path(chapter_out_dir, run_id, page_number)
    sanitized = _sanitize_ledger_obj(record)
    _atomic_write_json(path, sanitized)
    return path


def read_run_record(chapter_out_dir: Path | str, run_id: str, page_number: int) -> dict[str, Any]:
    """Read a run ledger record JSON."""
    path = run_record_path(chapter_out_dir, run_id, page_number)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Run record must be a JSON object: {path}")
    return data


def list_run_records(chapter_out_dir: Path | str) -> list[Path]:
    """Return sorted paths of all run ledger page JSON files."""
    runs_dir = Path(chapter_out_dir) / "runs"
    if not runs_dir.is_dir():
        return []
    return sorted(runs_dir.glob("*/page_*.json"))


# ---------------------------------------------------------------------------
# Story State Acceptance Guard
# ---------------------------------------------------------------------------


_MD_STATE_RE = re.compile(r"<!--\s*story_state_json:\s*(\{.*?\})\s*-->", re.DOTALL)


def _load_story_state_dict(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError(f"Story state must be a JSON object: {path}")
        return parsed

    match = _MD_STATE_RE.search(text)
    if match:
        parsed = json.loads(match.group(1))
        if isinstance(parsed, dict):
            return parsed

    accepted_match = re.search(r"(?im)^chapter_accepted\s*:\s*(true|false)\s*$", text)
    chapter_match = re.search(r"(?im)^chapter_id\s*:\s*(\S+)\s*$", text)
    return {
        "chapter_accepted": bool(accepted_match and accepted_match.group(1).lower() == "true"),
        "chapter_id": chapter_match.group(1) if chapter_match else "",
    }


def check_story_state_acceptance(
    story_state_path: Path | str,
    chapter_id: str | None = None,
) -> tuple[bool, str]:
    """Verify whether a Story_State file reflects an explicitly accepted chapter."""
    path = Path(story_state_path)
    if not path.is_file():
        return (False, f"Story state file does not exist: {path}")

    try:
        state = _load_story_state_dict(path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return (False, f"Story state unreadable: {exc}")

    if state.get("chapter_accepted") is not True:
        return (False, "Story state is not accepted (chapter_accepted != true)")

    if chapter_id is not None:
        chapters = state.get("chapters")
        if isinstance(chapters, dict):
            entry = chapters.get(chapter_id)
            if not isinstance(entry, dict) or entry.get("chapter_accepted") is not True:
                return (False, f"Chapter {chapter_id!r} is not accepted in story state")
        elif state.get("chapter_id") and state.get("chapter_id") != chapter_id:
            return (False, f"Story state chapter_id mismatch: {state.get('chapter_id')!r}")

    return (True, "Story state accepted")


def update_story_state(
    story_state_path: Path | str,
    chapter_id: str,
    *,
    chapter_accepted: bool,
    qa_passed: bool,
    approved_pages: list[int] | None = None,
    expected_pages: list[int] | None = None,
    chapter_out_dir: Path | str | None = None,
    storyboard: dict[str, Any] | None = None,
    summary: str = "",
    source_sha256: str | None = None,
) -> dict[str, Any]:
    """Update Story_State only when chapter_accepted=True, QA passed, and all pages approved."""
    if chapter_accepted is not True:
        raise ValueError("Refusing to update story state: chapter_accepted must be True")
    if qa_passed is not True:
        raise ValueError("Refusing to update story state: qa_passed must be True")

    verified_pages: list[int] = sorted(set(approved_pages or []))
    if chapter_out_dir is not None and storyboard is not None:
        pages = [p for p in storyboard.get("pages", []) if isinstance(p, dict)]
        if not pages:
            raise ValueError("Refusing to update story state: storyboard has no pages")
        verified_pages = []
        for page in pages:
            pnum = int(page["page_number"])
            ok_b, reason_b = check_gate_b(chapter_out_dir, pnum, page)
            if not ok_b:
                raise ValueError(f"Refusing to update story state: page {pnum} {reason_b}")
            verified_pages.append(pnum)
    elif expected_pages is not None:
        expected_set = set(expected_pages)
        if not expected_set or not expected_set.issubset(set(verified_pages)):
            missing = sorted(expected_set - set(verified_pages))
            raise ValueError(f"Refusing to update story state: unapproved pages {missing}")
    elif not verified_pages:
        raise ValueError("Refusing to update story state: no approved pages provided")

    path = Path(story_state_path)
    state: dict[str, Any] = {}
    if path.is_file():
        state = _load_story_state_dict(path)

    chapters = state.get("chapters")
    if not isinstance(chapters, dict):
        chapters = {}

    entry = {
        "chapter_id": chapter_id,
        "chapter_accepted": True,
        "qa_passed": True,
        "approved_pages": sorted(set(verified_pages)),
        "source_sha256": source_sha256,
        "summary": summary,
        "accepted_at": _utc_now_iso(),
    }

    # Idempotent update per chapter_id so re-running does not duplicate entries
    prev_entry = chapters.get(chapter_id)
    if (
        isinstance(prev_entry, dict)
        and prev_entry.get("approved_pages") == entry["approved_pages"]
        and prev_entry.get("source_sha256") == entry["source_sha256"]
        and prev_entry.get("summary") == entry["summary"]
    ):
        entry["accepted_at"] = prev_entry.get("accepted_at", entry["accepted_at"])

    chapters[chapter_id] = entry
    new_state: dict[str, Any] = {
        "chapter_id": chapter_id,
        "chapter_accepted": True,
        "qa_passed": True,
        "latest_accepted_chapter": chapter_id,
        "chapters": chapters,
    }

    if path.suffix.lower() == ".json":
        _atomic_write_json(path, new_state)
    else:
        lines = [
            "# Story State",
            "",
            f"chapter_id: {chapter_id}",
            "chapter_accepted: true",
            "",
        ]
        for cid, info in chapters.items():
            pages_str = ", ".join(str(p) for p in info.get("approved_pages", []))
            lines.append(f"## {cid}")
            lines.append(f"- Approved pages: [{pages_str}]")
            if info.get("source_sha256"):
                lines.append(f"- Source SHA-256: `{info['source_sha256']}`")
            if info.get("summary"):
                lines.append(f"- Summary: {info['summary']}")
            lines.append("")
        lines.append(f"<!-- story_state_json: {json.dumps(new_state, ensure_ascii=False)} -->")
        _atomic_write_text(path, "\n".join(lines) + "\n")

    return new_state


# ---------------------------------------------------------------------------
# Nēmu Wireframe PNG & HTML Renderer
# ---------------------------------------------------------------------------


def load_font(size: int) -> FontType:
    """Load a Vietnamese-capable comic/sans font or Pillow default fallback."""
    fonts_dir = REPO_ROOT / "fonts"
    if fonts_dir.is_dir():
        font_files = sorted(
            p for p in fonts_dir.iterdir() if p.is_file() and p.suffix.lower() in {".ttf", ".otf"}
        )
        for font_path in font_files:
            try:
                return ImageFont.truetype(str(font_path), size)
            except OSError:
                continue

    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def _format_action_summary(panel: dict[str, Any]) -> str:
    action = panel.get("action")
    if isinstance(action, dict):
        parts = [str(action.get(k, "")).strip() for k in ("actor", "verb", "object")]
        text = " ".join(p for p in parts if p)
        if text:
            return text
    elif isinstance(action, str) and action.strip():
        return action.strip()
    return str(panel.get("prompt_tags", "")).strip()


def _bubble_corner(bubble: dict[str, Any]) -> str:
    pos = str(bubble.get("pos", "top_right")).strip().lower()
    v = "bottom" if "bottom" in pos else "top"
    h = "right" if "right" in pos else "left"
    return f"{v}_{h}"


def _draw_nemu_bubble(
    draw: ImageDraw.ImageDraw,
    bubble: dict[str, Any],
    px0: int,
    py0: int,
    px1: int,
    py1: int,
    used_y_offset: int,
) -> tuple[int, tuple[int, int, int, int]]:
    pw = max(1, px1 - px0)
    ph = max(1, py1 - py0)
    text = str(bubble.get("text", "")).strip()
    speaker = str(bubble.get("speaker", "")).strip()
    btype = str(bubble.get("type", "speech")).lower()
    label = f"[{speaker}] {text}" if (speaker and btype != "narration") else text
    if btype == "narration":
        label = f"DẪN: {text}"

    font = load_font(20)
    max_chars = max(14, min(32, (pw - 40) // 12))
    wrapped = textwrap.fill(label, width=max_chars)
    tb = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=4)
    tw, th = int(tb[2] - tb[0]), int(tb[3] - tb[1])
    bw = min(max(60, pw - 24), tw + 26)
    bh = min(max(36, ph - 24), th + 20)

    pos = str(bubble.get("pos", "top_right"))
    if bubble.get("x") is not None and bubble.get("y") is not None:
        bx0 = int(round(px0 + float(bubble["x"]) * pw - bw / 2.0))
        by0 = int(round(py0 + float(bubble["y"]) * ph - bh / 2.0))
    else:
        bx0 = (px1 - bw - 14) if "right" in pos else (px0 + 14)
        by0 = (py1 - bh - 14 - used_y_offset) if "bottom" in pos else (py0 + 14 + used_y_offset)

    bx0 = min(max(px0 + 8, bx0), max(px0 + 8, px1 - bw - 8))
    by0 = min(max(py0 + 8, by0), max(py0 + 8, py1 - bh - 8))
    bx1 = min(px1 - 8, bx0 + bw)
    by1 = min(py1 - 8, by0 + bh)

    if btype == "narration":
        draw.rectangle([bx0, by0, bx1, by1], fill=(240, 240, 240), outline=(15, 15, 15), width=3)
    elif btype == "thought":
        draw.rounded_rectangle(
            [bx0, by0, bx1, by1], radius=14, fill=(255, 255, 255), outline=(90, 90, 90), width=2
        )
    else:
        draw.rounded_rectangle(
            [bx0, by0, bx1, by1], radius=16, fill=(255, 255, 255), outline=(15, 15, 15), width=3
        )

    draw.multiline_text((bx0 + 12, by0 + 9), wrapped, fill=(15, 15, 15), font=font, spacing=4)
    return bh + 10, (bx0, by0, bx1, by1)


def render_nemu_page(
    page_data: dict[str, Any],
    chapter_out_dir: Path | str,
    *,
    reading_order: str = "rtl",
    chapter_id: str = "",
    approval_status: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    """Render schematic B&W nēmu PNG (1600x2260) and interactive Nemu_<N>.html."""
    out_dir = Path(chapter_out_dir)
    nemu_dir = out_dir / "nemu"
    nemu_dir.mkdir(parents=True, exist_ok=True)

    page_num = int(page_data.get("page_number", 1))
    order_str = str(page_data.get("reading_order") or reading_order or "rtl").upper()
    layout_name = str(page_data.get("layout", ""))
    nemu_hash = compute_nemu_hash(page_data)

    png_path = nemu_dir / f"page_{page_num:02d}_nemu.png"
    html_path = nemu_dir / f"Nemu_{page_num}.html"

    canvas = Image.new("RGB", (PAGE_W, PAGE_H), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)

    header_font = load_font(22)
    badge_font = load_font(24)
    meta_font = load_font(19)
    sfx_font = load_font(28)

    header_text = (
        f"NĒMU · {chapter_id or 'chapter'} · Trang {page_num} · {order_str}"
        f" · Layout: {layout_name or 'custom'} · SHA: {nemu_hash[:12]}"
    )
    draw.text((MARGIN, 18), header_text, fill=(30, 30, 30), font=header_font)

    panels = [p for p in page_data.get("panels", []) if isinstance(p, dict)]
    panel_rows: list[dict[str, str]] = []

    for idx, panel in enumerate(panels, start=1):
        poly_pts = compute_panel_polygon(panel)
        x0, y0, x1, y1 = compute_panel_box(panel)

        if poly_pts is not None:
            draw.polygon(poly_pts, fill=(250, 250, 250), outline=(15, 15, 15), width=BORDER_W)
        else:
            draw.rectangle(
                [x0, y0, x1, y1], fill=(250, 250, 250), outline=(15, 15, 15), width=BORDER_W
            )

        # Subtle wireframe composition cross
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        draw.line([(x0 + 16, cy), (x1 - 16, cy)], fill=(220, 220, 220), width=1)
        draw.line([(cx, y0 + 16), (cx, y1 - 16)], fill=(220, 220, 220), width=1)

        # Reading order badge (1..N)
        badge_x0 = (x1 - 54) if order_str == "RTL" else (x0 + 12)
        badge_y0 = y0 + 12
        draw.rectangle([badge_x0, badge_y0, badge_x0 + 42, badge_y0 + 38], fill=(15, 15, 15))
        draw.text((badge_x0 + 12, badge_y0 + 5), str(idx), fill=(255, 255, 255), font=badge_font)

        comp_raw = panel.get("composition")
        comp: dict[str, Any] = comp_raw if isinstance(comp_raw, dict) else {}
        shot_type = str(panel.get("shot_type") or comp.get("shot") or "")
        camera = str(panel.get("camera") or "")
        panel_id = str(panel.get("panel_id", f"p{page_num:02d}_{idx:02d}"))
        chars = ", ".join(str(c) for c in panel.get("characters", [])) or "(none)"
        action_summary = _format_action_summary(panel)
        for group in ("state", "acting"):
            if panel.get(group):
                details = ", ".join(f"{k}={v}" for k, v in panel[group].items())
                action_summary += f" | {group}: {details}"
        must_show_raw = panel.get("must_show")
        must_show = (
            ", ".join(str(m) for m in must_show_raw)
            if isinstance(must_show_raw, list)
            else str(must_show_raw or "")
        )

        # Place dialogue bubbles before metadata so top-left bubbles push metadata down
        y_offsets: dict[str, int] = {
            "top_right": 44 if order_str == "RTL" else 0,
            "top_left": 44 if order_str == "LTR" else 0,
            "bottom_right": 0,
            "bottom_left": 0,
        }
        meta_start_y = y0 + 58
        mid_x = (x0 + x1) // 2
        bubbles_summary: list[str] = []
        for bubble in panel.get("speech_bubbles", []):
            if not isinstance(bubble, dict):
                continue
            corner = _bubble_corner(bubble)
            has_custom_pos = bubble.get("x") is not None and bubble.get("y") is not None
            delta_y, (bx0, by0, _bx1, by1) = _draw_nemu_bubble(
                draw, bubble, x0, y0, x1, y1, y_offsets[corner]
            )
            if not has_custom_pos:
                y_offsets[corner] += delta_y
            if (
                (not has_custom_pos and corner == "top_left")
                or (not has_custom_pos and corner == "top_right" and bx0 < mid_x)
                or (has_custom_pos and bx0 < mid_x and by0 < meta_start_y + 120)
            ):
                meta_start_y = max(meta_start_y, by1 + 10)
            btype = str(bubble.get("type", "speech"))
            speaker = str(bubble.get("speaker", ""))
            btext = str(bubble.get("text", ""))
            bubbles_summary.append(f"[{btype}] {speaker}: {btext}".strip())

        # Draw panel metadata text inside safe margin below any top-left bubbles
        wrap_chars = max(22, min(68, (x1 - x0 - 40) // 11))
        meta_lines = [
            f"{panel_id} | shot: {shot_type or '-'} | cam: {camera or '-'}",
            f"Chars: {chars}",
        ]
        if action_summary:
            meta_lines.append(textwrap.fill(f"Action: {action_summary}", width=wrap_chars))
        if must_show:
            meta_lines.append(textwrap.fill(f"Must show: {must_show}", width=wrap_chars))

        text_y = meta_start_y
        for block in meta_lines:
            if text_y > y1 - 32:
                break
            draw.multiline_text(
                (x0 + 18, text_y), block, fill=(40, 40, 40), font=meta_font, spacing=3
            )
            text_y += 26 * (block.count("\n") + 1)

        # SFX placeholder
        sfx = str(panel.get("sfx") or "").strip()
        if sfx:
            sfx_label = f"[SFX] {sfx}"
            sb = draw.textbbox((0, 0), sfx_label, font=sfx_font)
            sw, sh = int(sb[2] - sb[0]) + 18, int(sb[3] - sb[1]) + 12
            sx0 = x0 + 18
            sy0 = max(y0 + 16, y1 - sh - 16)
            draw.rectangle(
                [sx0, sy0, min(x1 - 12, sx0 + sw), sy0 + sh],
                fill=(255, 255, 255),
                outline=(40, 40, 40),
                width=2,
            )
            draw.text((sx0 + 9, sy0 + 5), sfx_label, fill=(20, 20, 20), font=sfx_font)
            bubbles_summary.append(f"[SFX] {sfx}")

        panel_rows.append(
            {
                "order": str(idx),
                "panel_id": panel_id,
                "beat": " / ".join(
                    p
                    for p in (str(panel.get("beat_id", "")), str(panel.get("source_ref", "")))
                    if p
                ),
                "shot_camera": " / ".join(p for p in (shot_type, camera) if p) or "-",
                "characters": chars,
                "action_must_show": " | ".join(p for p in (action_summary, must_show) if p) or "-",
                "prompt_tags": str(panel.get("prompt_tags", "")),
                "dialogue": "\n".join(bubbles_summary) if bubbles_summary else "-",
            }
        )

    canvas.save(png_path)

    # Determine Gate A badge state
    if approval_status is not None:
        gate_ok = bool(approval_status.get("approved"))
        badge_label = "GATE A: APPROVED" if gate_ok else "GATE A: PENDING"
    else:
        gate_ok, _ = check_gate_a(out_dir, page_num, page_data)
        badge_label = "GATE A: APPROVED" if gate_ok else "GATE A: PENDING"
    badge_cls = "approved" if gate_ok else "pending"

    rows_html = "\n".join(
        "<tr>"
        f"<td>{html.escape(r['order'])}</td>"
        f"<td><code>{html.escape(r['panel_id'])}</code></td>"
        f"<td>{html.escape(r['beat'] or '-')}</td>"
        f"<td>{html.escape(r['shot_camera'])}</td>"
        f"<td>{html.escape(r['characters'])}</td>"
        f"<td>{html.escape(r['action_must_show'])}</td>"
        f"<td><small>{html.escape(r['prompt_tags'])}</small></td>"
        f"<td><pre>{html.escape(r['dialogue'])}</pre></td>"
        "</tr>"
        for r in panel_rows
    )

    html_doc = f"""<!doctype html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <title>Nēmu Trang {page_num} — {html.escape(chapter_id or "MangaForge")}</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 20px; background: #f7f7f7; color: #111; }}
    .hdr {{ display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-bottom: 16px; }}
    .badge {{ padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 13px; }}
    .badge.approved {{ background: #d1fae5; color: #065f46; border: 1px solid #10b981; }}
    .badge.pending {{ background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; }}
    .grid {{
      display: grid; grid-template-columns: minmax(340px, 540px) 1fr;
      gap: 20px; align-items: start;
    }}
    .preview img {{ width: 100%; height: auto; border: 2px solid #222; background: #fff; }}
    table {{ width: 100%; border-collapse: collapse; background: #fff; font-size: 13px; }}
    th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; vertical-align: top; }}
    th {{ background: #eee; }}
    pre {{ margin: 0; white-space: pre-wrap; font-family: inherit; }}
    @media (max-width: 960px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  </style>
</head>
<body>
  <div class="hdr">
    <h1 style="margin:0;">Nēmu · {html.escape(chapter_id or "chapter")} · Trang {page_num}</h1>
    <span class="badge {badge_cls}">{html.escape(badge_label)}</span>
    <span>Reading: <strong>{html.escape(order_str)}</strong></span>
    <span>Layout: <code>{html.escape(layout_name or "custom")}</code></span>
    <span>Nēmu SHA-256: <code>{html.escape(nemu_hash[:16])}</code></span>
  </div>
  <div class="grid">
    <div class="preview">
      <img src="{html.escape(png_path.name)}" alt="Nēmu Page {page_num}">
    </div>
    <div>
      <table>
        <thead>
          <tr>
            <th>#</th><th>Panel</th><th>Beat / Ref</th><th>Shot / Cam</th>
            <th>Characters</th><th>Action / Must Show</th>
            <th>Prompt Tags</th><th>Dialogue / SFX</th>
          </tr>
        </thead>
        <tbody>
          {rows_html}
        </tbody>
      </table>
    </div>
  </div>
</body>
</html>
"""
    _atomic_write_text(html_path, html_doc)
    return (png_path, html_path)
