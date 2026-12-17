#!/usr/bin/env python3
"""
ComfyUI API Client for MangaForge.
Compiles storyboard panel prompts, uploads pose & primary OC reference images,
binds ComfyUI API workflows, queues prompts with retry, polls history, and
downloads rendered panel PNGs immediately to local storage.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import mimetypes
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image

if TYPE_CHECKING:
    from scripts import pipeline_core
else:
    try:
        from scripts import pipeline_core
    except ImportError:
        import pipeline_core

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
ROOT = PLUGIN_ROOT
PAGE_W = 1600
PAGE_H = 2260
MANGA_STYLE_TAGS: tuple[str, ...] = (
    "masterpiece",
    "best quality",
    "monochrome",
    "greyscale",
    "manga",
    "screentone",
    "clean lineart",
)
DRAFT_STYLE_SUFFIX = "manga, monochrome, greyscale, ink lineart, screentone, dramatic lighting"
DRAFT_WORD_LIMIT = 55
DEFAULT_NEGATIVE_BASE = (
    "color, colorful, 3d, photorealistic, blurry, lowres, worst quality, bad quality, "
    "bad anatomy, extra limbs, sketch, messy, ink wash, watercolor, dark blob, "
    "watermark, text, signature, multiple views, split screen, panel border, 4koma, comic"
)
DEFAULT_NEGATIVE_PROMPT = DEFAULT_NEGATIVE_BASE
TRANSIENT_HTTP_CODES = frozenset({502, 503, 504})
SETTING_KEYWORDS: frozenset[str] = frozenset(
    {
        "alley",
        "arena",
        "background",
        "balcony",
        "beach",
        "bed",
        "bedroom",
        "bridge",
        "building",
        "cafe",
        "canopy",
        "cave",
        "chair",
        "city",
        "classroom",
        "cliff",
        "coast",
        "corridor",
        "courtyard",
        "daylight",
        "deck",
        "desk",
        "dock",
        "field",
        "floor",
        "forest",
        "garden",
        "ground",
        "grove",
        "hallway",
        "harbor",
        "hill",
        "horizon",
        "hospital",
        "house",
        "indoor",
        "interior",
        "kitchen",
        "landscape",
        "library",
        "meadow",
        "mountain",
        "night",
        "ocean",
        "office",
        "orchard",
        "outdoor",
        "park",
        "path",
        "pathway",
        "porch",
        "portal",
        "river",
        "road",
        "rooftop",
        "room",
        "ruins",
        "scenery",
        "school",
        "sea",
        "shadow",
        "shop",
        "shrine",
        "sky",
        "staircase",
        "stairs",
        "station",
        "street",
        "sunset",
        "table",
        "tavern",
        "temple",
        "town",
        "village",
        "wall",
        "waterfall",
        "window",
        "woods",
    }
)
_SETTING_KEYWORD_RE = re.compile(
    r"\b(?:" + "|".join(sorted(SETTING_KEYWORDS)) + r")s?\b",
    re.IGNORECASE,
)
STYLE_BOILERPLATE_TAGS: frozenset[str] = frozenset(
    {
        "2d",
        "absurdres",
        "anime",
        "b&w",
        "best quality",
        "black and white",
        "black & white",
        "clean lineart",
        "comic",
        "crosshatching",
        "detailed",
        "grayscale",
        "greyscale",
        "halftone",
        "hatched",
        "hatching",
        "high contrast",
        "highres",
        "illustration",
        "ink",
        "inked",
        "intricate details",
        "japanese manga",
        "lineart",
        "manga",
        "manga style",
        "masterpiece",
        "monochrome",
        "newest",
        "screentone",
        "screentones",
        "source anime",
        "toned",
    }
)
_SCORE_TAG_RE = re.compile(r"^score_\d+(?:_up)?$", re.IGNORECASE)
_SUBJECT_ONLY_TAGS: frozenset[str] = frozenset(
    {
        "solo",
        "1boy",
        "1girl",
        "2boys",
        "2girls",
        "3boys",
        "3girls",
        "multiple boys",
        "multiple girls",
        "multiple others",
        "no humans",
    }
)
_ACTION_KEYWORDS: frozenset[str] = frozenset(
    {
        "activate",
        "aim",
        "ambush",
        "appear",
        "attack",
        "blink",
        "block",
        "blow",
        "bow",
        "break",
        "burn",
        "call",
        "carry",
        "cast",
        "catch",
        "charge",
        "chase",
        "clash",
        "click",
        "climb",
        "close",
        "collapse",
        "collide",
        "confront",
        "crash",
        "cross",
        "crouch",
        "cry",
        "cut",
        "dash",
        "defend",
        "dodge",
        "draw",
        "drink",
        "duck",
        "eat",
        "embrace",
        "emerge",
        "enter",
        "equip",
        "escape",
        "exit",
        "explode",
        "extend",
        "face",
        "fall",
        "fight",
        "fire",
        "flash",
        "flee",
        "float",
        "flow",
        "fly",
        "fold",
        "follow",
        "frown",
        "gasp",
        "gaze",
        "gesture",
        "glance",
        "glare",
        "glide",
        "glow",
        "grab",
        "grasp",
        "grin",
        "grip",
        "heal",
        "hide",
        "hit",
        "hold",
        "hover",
        "hug",
        "jump",
        "kick",
        "kiss",
        "kneel",
        "laugh",
        "lean",
        "leap",
        "lift",
        "listen",
        "look",
        "loom",
        "lower",
        "nod",
        "open",
        "pant",
        "parry",
        "peek",
        "point",
        "pose",
        "press",
        "protect",
        "pull",
        "punch",
        "push",
        "raise",
        "reach",
        "read",
        "rescue",
        "run",
        "rush",
        "save",
        "scream",
        "scroll",
        "shake",
        "shatter",
        "shine",
        "shoot",
        "shout",
        "sit",
        "slam",
        "slash",
        "sleep",
        "slump",
        "smile",
        "smirk",
        "spark",
        "speak",
        "spin",
        "splash",
        "spread",
        "sprint",
        "stance",
        "stand",
        "stare",
        "step",
        "stream",
        "stride",
        "strike",
        "summon",
        "sweat",
        "swing",
        "swirl",
        "talk",
        "tap",
        "tear",
        "teleport",
        "throw",
        "transform",
        "tremble",
        "trigger",
        "turn",
        "twist",
        "type",
        "unfold",
        "vanish",
        "wake",
        "walk",
        "watch",
        "wave",
        "wear",
        "weep",
        "whisper",
        "wrap",
        "write",
        "yell",
    }
)
_ACTION_KEYWORD_RE = re.compile(
    r"\b(?:" + "|".join(sorted(_ACTION_KEYWORDS)) + r")(?:s|es|ed|ing)?\b",
    re.IGNORECASE,
)
_GERUND_RE = re.compile(r"\b([a-z]{3,}ing)\b", re.IGNORECASE)
_NON_ACTION_ING_WORDS: frozenset[str] = frozenset(
    {
        "anything",
        "awning",
        "blessing",
        "building",
        "ceiling",
        "clearing",
        "clothing",
        "evening",
        "everything",
        "feeling",
        "flooring",
        "lighting",
        "meaning",
        "morning",
        "nothing",
        "painting",
        "railing",
        "setting",
        "shading",
        "something",
        "spring",
        "string",
        "thing",
        "wedding",
    }
)


def load_workflow_template(path: Path) -> dict[str, Any]:
    """Load a ComfyUI API-format workflow JSON template."""
    if not path.exists():
        raise FileNotFoundError(
            f"Missing ComfyUI API workflow template: {path}\n"
            "Export your ComfyUI graph via 'Save (API Format)' "
            "into workflows/manga_panel_api.json."
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Workflow template must be a JSON object: {path}")
    return data


def resolve_workflow_path(workflow: str | Path) -> Path:
    """Resolve workflow path from cwd or fallback to MangaForge plugin root."""
    candidate = Path(workflow)
    if candidate.is_file():
        return candidate
    root_candidate = PLUGIN_ROOT / candidate
    if root_candidate.is_file():
        return root_candidate
    return candidate


def resolve_pose_path(pose_id: str, workspace_dir: Path) -> Path | None:
    """Locate pose skeleton PNG in workspace pose_bank or global PLUGIN_ROOT/pose_bank."""
    if not pose_id:
        return None
    for base in (workspace_dir, PLUGIN_ROOT):
        candidate = base / "pose_bank" / f"{pose_id}.png"
        if candidate.is_file():
            return candidate
    return None


def deterministic_seed(key: str) -> int:
    """Derive a stable positive 31-bit integer seed from an arbitrary string key."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    val = int.from_bytes(digest[:4], "big") & 0x7FFFFFFF
    return val if val > 0 else 1


def _split_tags(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


def _normalize_tag_text(tag: str) -> str:
    return " ".join(tag.lower().replace("_", " ").replace("-", " ").split())


def _is_style_boilerplate(tag: str) -> bool:
    norm = _normalize_tag_text(tag)
    if not norm:
        return True
    if norm in STYLE_BOILERPLATE_TAGS:
        return True
    return bool(_SCORE_TAG_RE.fullmatch(tag.strip()))


def _has_action_cue(text: str) -> bool:
    normalized = text.replace("_", " ").replace("-", " ")
    if _ACTION_KEYWORD_RE.search(normalized):
        return True
    for match in _GERUND_RE.finditer(normalized):
        word = match.group(1).lower()
        if word not in _NON_ACTION_ING_WORDS:
            return True
    return False


def _visual_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not (text := " ".join(value.replace("_", " ").split())):
        raise ValueError(f"{field} must be a non-empty visual cue")
    return text


def _cue_list(values: Any, field: str) -> list[str]:
    if not isinstance(values, list) or (field == "must_show" and not values):
        raise ValueError(f"{field} must be a list of visual cues")
    return [_visual_text(value, field) for value in values]


def _structured_cues(panel: dict[str, Any], *, compact: bool = False) -> tuple[str, bool, bool]:
    """Return the exact transmitted cues and whether they supply action and setting."""
    action = panel.get("action", {})
    env = panel.get("environment", {})
    if isinstance(action, str):
        action = {"description": action}
    if isinstance(env, str):
        env = {"place": env}
    if not isinstance(action, dict) or not isinstance(env, dict):
        raise ValueError("action and environment must be objects")
    unknown_action = action.keys() - {"actor", "verb", "object", "description"}
    unknown_env = env.keys() - {"place", "setting", "fixed_landmarks", "light"}
    if unknown_action or unknown_env:
        raise ValueError(
            f"unsupported action/environment cues: {sorted(unknown_action | unknown_env)}"
        )
    chars = panel.get("characters", [])
    actor = action.get("actor", "")
    if "actor" in action and (not isinstance(actor, str) or not actor or actor not in chars):
        raise ValueError(f"action.actor {actor!r} not in panel.characters")
    if not actor and len(chars) == 1:
        actor = chars[0]
    if not actor and ("state" in panel or "acting" in panel):
        raise ValueError("state and acting require action.actor or a single character")

    movement = " ".join(
        _visual_text(action[key], f"action.{key}")
        for key in ("verb", "object", "description")
        if key in action
    )
    if "action" in panel and not ("verb" in action or "description" in action):
        raise ValueError("action requires a verb or description")
    cues = [movement] if movement else []
    for group, fields in (
        ("state", ("outfit", "pose", "position")),
        ("acting", ("gaze_target", "eyes", "eyebrows", "mouth", "head", "shoulders", "expression")),
    ):
        if group not in panel:
            continue
        values = panel[group]
        if not isinstance(values, dict) or not values or values.keys() - set(fields):
            raise ValueError(f"{group} requires known visual fields")
        for key in fields:
            if key in values:
                cue = _visual_text(values[key], f"{group}.{key}")
                label = "looking at" if key == "gaze_target" else key
                cues.append(cue if compact and key != "gaze_target" else f"{label} {cue}")
    if len(chars) > 1 and actor and cues:
        cues[0] = f"{_visual_text(actor, 'action.actor')} {cues[0]}"

    setting = [_visual_text(env[k], f"environment.{k}") for k in ("place", "setting") if k in env]
    setting.extend(_cue_list(env.get("fixed_landmarks", []), "environment.fixed_landmarks"))
    if "environment" in panel and not setting and "light" not in env:
        raise ValueError("environment requires a visual setting")
    cues.extend(setting)
    if "light" in env:
        cues.append(_visual_text(env["light"], "environment.light"))
    if "must_show" in panel:
        cues.extend(
            item if compact else f"visible {item}"
            for item in _cue_list(panel["must_show"], "must_show")
        )
    return merge_tags(*cues), bool(movement), bool(setting)


def validate_prompt_detail(panel: dict[str, Any]) -> list[str]:
    """Validate that a panel specifies concrete action/subject and environment beyond style tags."""
    raw_tags = str(panel.get("prompt_tags") or "").strip()
    region_tags_list: list[str] = []
    regions = panel.get("regions")
    if isinstance(regions, list):
        for reg in regions:
            if isinstance(reg, dict) and isinstance(reg.get("prompt_tags"), str):
                region_tags_list.append(reg["prompt_tags"])

    try:
        structured, has_struct_action, has_struct_env = _structured_cues(panel)
    except ValueError as exc:
        return [str(exc)]
    combined_tags = _split_tags(merge_tags(structured, raw_tags))
    for rtags in region_tags_list:
        combined_tags.extend(_split_tags(rtags))

    content_tags = [tag for tag in combined_tags if not _is_style_boilerplate(tag)]

    issues: list[str] = []
    if len(content_tags) < 3 and not (has_struct_action and has_struct_env):
        issues.append(
            f"prompt_tags too sparse after stripping style tags "
            f"({len(content_tags)} < 3 content tags)"
        )

    normalized_content = ", ".join(content_tags).replace("_", " ").replace("-", " ")
    non_subject_content = [
        tag for tag in content_tags if _normalize_tag_text(tag) not in _SUBJECT_ONLY_TAGS
    ]
    has_action = has_struct_action or (
        bool(non_subject_content) and _has_action_cue(normalized_content)
    )
    if not has_action:
        issues.append("missing concrete action/subject detail (action or prompt_tags)")

    has_env = has_struct_env or bool(_SETTING_KEYWORD_RE.search(normalized_content))
    if not has_env:
        issues.append(
            "lacks environment/setting detail (environment or prompt_tags, e.g. room, street, sky)"
        )
    return issues


def _extract_norm_box_for_validation(
    panel: dict[str, Any],
) -> tuple[tuple[float, float, float, float] | None, list[str]]:
    errors: list[str] = []
    pid = str(panel.get("panel_id", "")).strip() or "<unknown>"

    raw_poly = panel.get("polygon")
    if raw_poly is not None:
        if not isinstance(raw_poly, list) or len(raw_poly) < 3:
            return None, [f"[{pid}] polygon must contain at least 3 [x, y] points"]
        xs: list[float] = []
        ys: list[float] = []
        for idx, pt in enumerate(raw_poly):
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                errors.append(f"[{pid}] polygon[{idx}] must be [x, y]")
                continue
            fx, fy = float(pt[0]), float(pt[1])
            if not (0.0 <= fx <= 1.001 and 0.0 <= fy <= 1.001):
                errors.append(f"[{pid}] polygon[{idx}] coordinates out of [0, 1] bounds: {pt}")
            xs.append(fx)
            ys.append(fy)
        if xs and ys:
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            if max_x <= min_x or max_y <= min_y:
                errors.append(f"[{pid}] polygon has zero width or height")
            return (min_x, min_y, max_x - min_x, max_y - min_y), errors
        return None, errors

    raw_box = panel.get("bbox") if panel.get("bbox") is not None else panel.get("box")
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        return None, [f"[{pid}] box must be [x, y, w, h]"]
    xp, yp, wp, hp = (float(v) for v in raw_box)
    if xp < 0.0 or yp < 0.0 or wp <= 0.0 or hp <= 0.0 or xp + wp > 1.001 or yp + hp > 1.001:
        errors.append(f"[{pid}] box out of [0, 1] bounds: {list(raw_box)}")
    return (xp, yp, wp, hp), errors


def validate_storyboard_semantics(storyboard: dict[str, Any]) -> list[str]:
    """Validate storyboard prompt detail, bounds, reading order (RTL/LTR), and visual anchors."""
    if not isinstance(storyboard, dict):
        return ["storyboard must be a JSON object"]

    pages = storyboard.get("pages")
    if not isinstance(pages, list) or not pages:
        return ["storyboard must contain a non-empty 'pages' list"]

    errors: list[str] = []
    seen_ids: set[str] = set()
    chapter_order = str(storyboard.get("reading_order", "rtl")).strip().lower()

    for page in pages:
        if not isinstance(page, dict):
            errors.append("page entry must be a JSON object")
            continue
        pnum = page.get("page_number", "?")
        page_order = str(page.get("reading_order") or chapter_order or "rtl").strip().lower()
        panels = page.get("panels")
        if not isinstance(panels, list) or not panels:
            errors.append(f"page {pnum}: must contain a non-empty 'panels' list")
            continue

        page_boxes: list[tuple[str, float, float, float, float]] = []
        for panel in panels:
            if not isinstance(panel, dict):
                errors.append(f"page {pnum}: panel entry must be a JSON object")
                continue
            pid = str(panel.get("panel_id", "")).strip()
            if not pid:
                errors.append(f"page {pnum}: panel missing panel_id")
                pid = "<missing>"
            elif pid in seen_ids:
                errors.append(f"[{pid}] duplicate panel_id")
            else:
                seen_ids.add(pid)

            for issue in validate_prompt_detail(panel):
                errors.append(f"[{pid}] {issue}")

            box, box_errors = _extract_norm_box_for_validation(panel)
            errors.extend(box_errors)
            if box is not None:
                page_boxes.append((pid, *box))

            panel_chars = (
                [str(c) for c in panel["characters"]]
                if isinstance(panel.get("characters"), list)
                else []
            )
            anchor_boxes = panel.get("anchor_boxes")
            if anchor_boxes is not None:
                if not isinstance(anchor_boxes, list):
                    errors.append(f"[{pid}] anchor_boxes must be a list")
                else:
                    for a_idx, item in enumerate(anchor_boxes):
                        try:
                            pipeline_core.anchor_box_xywh(item)
                        except ValueError as exc:
                            errors.append(f"[{pid}] anchor_boxes[{a_idx}] {exc}")

            regions = panel.get("regions")
            if isinstance(regions, list):
                for r_idx, reg in enumerate(regions):
                    if not isinstance(reg, dict):
                        errors.append(f"[{pid}] regions[{r_idx}] must be an object")
                        continue
                    area = reg.get("area")
                    if not isinstance(area, (list, tuple)) or len(area) != 4:
                        errors.append(f"[{pid}] regions[{r_idx}].area must be [x, y, w, h]")
                    else:
                        rx, ry, rw, rh = (float(v) for v in area)
                        if (
                            rx < 0.0
                            or ry < 0.0
                            or rw <= 0.0
                            or rh <= 0.0
                            or rx + rw > 1.001
                            or ry + rh > 1.001
                        ):
                            errors.append(
                                f"[{pid}] regions[{r_idx}].area out of [0, 1] bounds: {area}"
                            )
                    reg_chars = reg.get("characters")
                    if isinstance(reg_chars, list) and panel_chars:
                        for rc in reg_chars:
                            if str(rc) not in panel_chars:
                                errors.append(
                                    f"[{pid}] regions[{r_idx}] character {rc!r} "
                                    "not in panel.characters"
                                )

        if page_order in {"rtl", "ltr"}:
            for idx_a in range(len(page_boxes)):
                pid_a, xa, ya, wa, ha = page_boxes[idx_a]
                for idx_b in range(idx_a + 1, len(page_boxes)):
                    pid_b, xb, yb, wb, hb = page_boxes[idx_b]
                    y_overlap = min(ya + ha, yb + hb) - max(ya, yb)
                    x_overlap = min(xa + wa, xb + wb) - max(xa, xb)
                    if y_overlap >= 0.5 * min(ha, hb) and x_overlap < 0.5 * min(wa, wb):
                        xca = xa + wa / 2.0
                        xcb = xb + wb / 2.0
                        if page_order == "rtl" and xca + 1e-4 < xcb:
                            errors.append(
                                f"page {pnum}: RTL reading order violation ({pid_a} before {pid_b})"
                            )
                        elif page_order == "ltr" and xca - 1e-4 > xcb:
                            errors.append(
                                f"page {pnum}: LTR reading order violation ({pid_a} before {pid_b})"
                            )
                    elif yb + hb <= ya + 1e-4 and y_overlap <= 0.0:
                        errors.append(
                            f"page {pnum}: reading order moves upward ({pid_a} -> {pid_b})"
                        )

    return errors


def merge_tags(*groups: str) -> str:
    """Merge comma-separated tag groups while preserving order and removing duplicates."""
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for tag in _split_tags(group):
            key = tag.lower()
            if key not in seen:
                seen.add(key)
                merged.append(tag)
    return ", ".join(merged)


def _draft_prompt(required: str, extras: str, *, macro: bool, rating: str = "sfw") -> str:
    """Keep authored cues and fit supplementary tags into the remaining word budget."""

    def normalize(group: str) -> list[str]:
        return [t.replace("_", " ").strip() for t in _split_tags(group)]

    suffix = merge_tags(
        DRAFT_STYLE_SUFFIX,
        "" if macro else "detailed background",
        "nsfw" if rating == "nsfw" else "",
    )
    style = set(_split_tags(merge_tags("masterpiece, best quality", suffix)))
    required_tags = [tag for tag in normalize(required) if tag.lower() not in style]
    content = merge_tags(*required_tags)

    def assemble() -> str:
        return merge_tags("masterpiece, best quality", content, suffix)

    if len(assemble().split()) > DRAFT_WORD_LIMIT:
        raise ValueError("Required draft tags exceed 55 words; shorten structured visual cues")
    for tag in normalize(extras):
        if tag.lower() in style or tag.lower() in {t.lower() for t in _split_tags(content)}:
            continue
        if len(assemble().split()) + len(tag.split()) <= DRAFT_WORD_LIMIT:
            content = merge_tags(content, tag)
    return assemble()


def ensure_manga_style_tags(prompt: str, mode: str = "final") -> str:
    """Apply the style for the selected rendering stage."""
    if mode == "draft":
        return _draft_prompt(prompt, "", macro=False)
    existing = {tag.lower() for tag in _split_tags(prompt)}
    missing = [tag for tag in MANGA_STYLE_TAGS if tag.lower() not in existing]
    return merge_tags(*missing, prompt) if missing else merge_tags(prompt)


def _expand_characters(
    char_ids: list[str],
    tags: str,
    registry: dict[str, Any] | None,
) -> list[str]:
    """Expand character IDs against registry.json with multi-character tag filtering."""
    if registry is None:
        return list(char_ids)
    char_map = registry.get("characters", {}) if isinstance(registry, dict) else {}
    is_multi_char = len(char_ids) >= 2
    tag_keys = {tag.lower() for tag in _split_tags(tags)}
    expanded_chars: list[str] = []
    for cid in char_ids:
        entry = char_map.get(cid) if isinstance(char_map, dict) else None
        if isinstance(entry, dict):
            kind = str(entry.get("kind", "")).lower()
            # Older registries sometimes stored temporary expressions as identity tags.
            appearance = ", ".join(
                tag
                for tag in _split_tags(str(entry.get("appearance_tags", "")))
                if not _normalize_tag_text(tag).endswith(" expression")
                and (kind == "anime_tag" or tag.lower() not in tag_keys)
            )
            expanded = merge_tags(
                str(entry.get("danbooru_tag", "")),
                str(entry.get("prompt_tags", "")),
                "" if is_multi_char and kind == "anime_tag" else appearance,
            )
            expanded_chars.append(expanded if expanded else cid)
        else:
            expanded_chars.append(cid)
    return expanded_chars


def build_panel_prompt(
    panel: dict[str, Any],
    registry: dict[str, Any] | None = None,
    content_rating: str = "sfw",
    mode: str = "final",
) -> str:
    """Compile a panel prompt, optionally expanding character IDs from registry.json."""
    effective_rating = str(panel.get("content_rating") or content_rating or "sfw").lower()
    cam = str(panel.get("camera", "")).strip()
    tags = str(panel.get("prompt_tags", "")).strip()
    suppress_chars = panel.get("face_expected") is False
    panel_chars = [] if suppress_chars else [str(raw_id) for raw_id in panel.get("characters", [])]

    structured, _, _ = _structured_cues(panel, compact=mode == "draft")
    expanded_chars = _expand_characters(panel_chars, "" if mode == "draft" else tags, registry)
    if mode == "draft":
        macro = suppress_chars and (
            "close" in cam or "macro" in cam or "close-up" in tags or "macro" in tags
        )
        # Introduce the subject of a close-up before its action and setting.
        subject = merge_tags(*panel.get("must_show", [])[:2]) if macro else ""
        return _draft_prompt(
            merge_tags(*expanded_chars, cam, subject, structured),
            tags,
            macro=macro,
            rating=effective_rating,
        )
    styled = ensure_manga_style_tags(merge_tags(*expanded_chars, cam, structured, tags), mode=mode)
    if effective_rating == "nsfw":
        return merge_tags(styled, "nsfw")
    return styled


def build_region_prompt(
    region: dict[str, Any],
    registry: dict[str, Any] | None = None,
    mode: str = "final",
) -> str:
    """Compile a region prompt expanding only that region's characters + tags + manga style."""
    suppress_chars = region.get("face_expected") is False
    region_chars = (
        []
        if suppress_chars
        else list(dict.fromkeys(str(raw_id) for raw_id in region.get("characters", [])))
    )
    tags = str(region.get("prompt_tags", "")).strip()
    expanded_chars = _expand_characters(region_chars, tags, registry)
    return ensure_manga_style_tags(merge_tags(*expanded_chars, tags), mode=mode)


def build_negative_prompt(
    panel: dict[str, Any],
    default_negative: str = DEFAULT_NEGATIVE_BASE,
    content_rating: str = "sfw",
    mode: str = "final",
) -> str:
    """Build negative prompt from workflow defaults, panel overrides, and content rating."""
    effective_rating = str(panel.get("content_rating") or content_rating or "sfw").lower()
    base_tags = _split_tags(default_negative)
    if mode == "draft":
        base_tags = [tag for tag in base_tags if tag.lower() != "sketch"]
    if effective_rating == "nsfw":
        base_tags = [tag for tag in base_tags if tag.lower() != "nsfw"]
    elif "nsfw" not in {tag.lower() for tag in base_tags}:
        base_tags.append("nsfw")
    panel_neg = str(panel.get("negative_tags", "")).strip()
    return merge_tags(", ".join(base_tags), panel_neg)


def _resolve_oc_ref_for_char_id(
    char_id: str,
    char_map: dict[str, Any],
    workspace_dir: Path,
) -> Path | None:
    entry = char_map.get(char_id)
    if not isinstance(entry, dict) or entry.get("kind") != "oc":
        return None
    ref_rel = entry.get("ref_image")
    if not isinstance(ref_rel, str) or not ref_rel.strip():
        return None
    ref_path = Path(ref_rel) if Path(ref_rel).is_absolute() else workspace_dir / ref_rel
    return ref_path if ref_path.is_file() else None


def select_regional_oc_refs(
    panel: dict[str, Any],
    registry: dict[str, Any] | None,
    workspace_dir: Path,
) -> dict[int, Path]:
    """Resolve existing OC ref_image paths per single-OC region index."""
    if not isinstance(registry, dict):
        return {}
    char_map = registry.get("characters", {})
    if not isinstance(char_map, dict):
        return {}
    regions = panel.get("regions")
    if not isinstance(regions, list):
        return {}

    resolved: dict[int, Path] = {}
    for idx, region in enumerate(regions):
        if not isinstance(region, dict):
            continue
        reg_chars = [str(c) for c in region.get("characters", [])]
        if len(reg_chars) != 1:
            continue
        ref_path = _resolve_oc_ref_for_char_id(reg_chars[0], char_map, workspace_dir)
        if ref_path is not None:
            resolved[idx] = ref_path
    return resolved


def select_primary_oc_ref(
    panel: dict[str, Any],
    registry: dict[str, Any] | None,
    workspace_dir: Path,
    *,
    allow_multi_char: bool = False,
    include_regions: bool = True,
) -> Path | None:
    """Return primary or regional OC ref_image path.

    Plain multi-character panels without ``regions``, ``primary_oc``, or
    ``allow_multi_char=True`` return ``None`` to avoid cross-character IP-Adapter bleed.
    """
    if not isinstance(registry, dict):
        return None
    char_map = registry.get("characters", {})
    if not isinstance(char_map, dict):
        return None

    panel_chars = [str(raw_id) for raw_id in panel.get("characters", [])]
    primary_oc = str(panel.get("primary_oc") or panel.get("oc_ref_id") or "").strip()
    if primary_oc:
        ref_path = _resolve_oc_ref_for_char_id(primary_oc, char_map, workspace_dir)
        if ref_path is not None:
            return ref_path

    if len(panel_chars) == 1:
        return _resolve_oc_ref_for_char_id(panel_chars[0], char_map, workspace_dir)

    if include_regions and isinstance(panel.get("regions"), list) and panel["regions"]:
        regional_refs = select_regional_oc_refs(panel, registry, workspace_dir)
        if regional_refs:
            action = panel.get("action")
            actor = str(action.get("actor", "")).strip() if isinstance(action, dict) else ""
            if actor:
                for idx, reg in enumerate(panel["regions"]):
                    if (
                        idx in regional_refs
                        and isinstance(reg, dict)
                        and actor in [str(c) for c in reg.get("characters", [])]
                    ):
                        return regional_refs[idx]
            return regional_refs[min(regional_refs)]

    if allow_multi_char:
        for cid in panel_chars:
            ref_path = _resolve_oc_ref_for_char_id(cid, char_map, workspace_dir)
            if ref_path is not None:
                return ref_path

    return None


def compute_panel_dimensions(panel: dict[str, Any]) -> tuple[int, int]:
    """Legacy fixed buckets for callers of the original API only, never used for dispatch."""
    box = panel.get("box", [0.0, 0.0, 0.5, 0.5])
    w_pct = max(float(box[2]), 0.1) if len(box) >= 4 else 0.5
    h_pct = max(float(box[3]), 0.1) if len(box) >= 4 else 0.5
    pixel_w = w_pct * PAGE_W
    pixel_h = h_pct * PAGE_H
    ratio = pixel_w / pixel_h
    if ratio >= 1.55:
        return (1344, 768)
    if ratio >= 1.18:
        return (1152, 896)
    if ratio >= 0.85:
        return (1024, 1024)
    if ratio >= 0.65:
        return (896, 1152)
    return (768, 1344)


def compute_draft_dimensions(width: int, height: int) -> tuple[int, int]:
    """Use the same frame-aware sizing as draft dispatch."""
    return pipeline_core.choose_render_dimensions(width, height, tier="draft")


def request_with_retry(
    req: urllib.request.Request,
    timeout: float = 30.0,
    max_retries: int = 3,
    backoff_base: float = 0.5,
) -> bytes:
    """Execute an HTTP request, retrying transient 502/503/504 and network timeouts."""
    for attempt in range(max_retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return bytes(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code not in TRANSIENT_HTTP_CODES or attempt >= max_retries:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt >= max_retries:
                raise
        time.sleep(backoff_base * (2**attempt))
    raise RuntimeError("Unreachable retry loop exit")


def check_server_health(server_url: str, timeout: float = 10.0) -> dict[str, object]:
    """Verify ComfyUI tunnel liveness via GET /system_stats."""
    url = f"{server_url.rstrip('/')}/system_stats"
    req = urllib.request.Request(url, method="GET")
    raw = request_with_retry(req, timeout=timeout)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected /system_stats response: {data!r}")
    return data


def _build_multipart_body(
    image_path: Path,
    subfolder: str,
    boundary: str,
) -> bytes:
    mime_type = mimetypes.guess_type(image_path.name)[0] or "application/octet-stream"
    chunks: list[bytes] = []

    def add_field(name: str, value: str) -> None:
        chunks.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            ).encode()
        )

    add_field("overwrite", "true")
    add_field("type", "input")
    if subfolder:
        add_field("subfolder", subfolder)

    chunks.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{image_path.name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode()
    )
    chunks.append(image_path.read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(chunks)


def upload_image(server_url: str, image_path: Path, subfolder: str = "") -> str:
    """Upload a local image to ComfyUI via multipart/form-data POST /upload/image."""
    if not image_path.is_file():
        raise FileNotFoundError(f"Image to upload does not exist: {image_path}")

    boundary = f"----MangaForge{uuid.uuid4().hex}"
    body = _build_multipart_body(image_path, subfolder, boundary)
    req = urllib.request.Request(
        f"{server_url.rstrip('/')}/upload/image",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    raw = request_with_retry(req)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"]:
        raise RuntimeError(f"Unexpected /upload/image response: {data!r}")
    return str(data["name"])


def is_vpred_workflow(workflow: dict[str, Any]) -> bool:
    """Return True when any node uses ModelSamplingDiscrete with v_prediction sampling."""
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        if node.get("class_type") != "ModelSamplingDiscrete":
            continue
        inputs = node.get("inputs")
        if isinstance(inputs, dict) and inputs.get("sampling") == "v_prediction":
            return True
    return False


def _bypass_eps_adapters(wf: dict[str, Any]) -> None:
    """Bypass SDXL-1.0 eps ControlNet (5..7) and IP-Adapter (8..11) on a bound workflow."""
    for node_id in ("5", "6", "7", "8", "9", "10", "11"):
        wf.pop(node_id, None)
    model_src = "18" if "18" in wf else ("17" if "17" in wf else "1")
    for target_id in ("12", "15"):
        node = wf.get(target_id)
        if isinstance(node, dict) and isinstance(node.get("inputs"), dict):
            node["inputs"]["model"] = [model_src, 0]
            node["inputs"]["positive"] = ["2", 0]
            node["inputs"]["negative"] = ["3", 0]


def _snap_region_coords(
    area: list[float] | tuple[float, ...],
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    """Convert normalized [x, y, w, h] into multiples-of-8 pixel bounds (>=64, within canvas)."""

    def _snap8(val: float) -> int:
        return int(round(val / 8.0)) * 8

    def _clamp_axis(pos_norm: float, size_norm: float, limit: int) -> tuple[int, int]:
        limit8 = max(8, (limit // 8) * 8)
        min_size = min(64, limit8)
        p_norm = min(max(float(pos_norm), 0.0), 1.0)
        s_norm = min(max(float(size_norm), 0.0), 1.0)
        size = max(min_size, min(_snap8(s_norm * limit), limit8))
        pos = max(0, _snap8(p_norm * limit))
        if pos > limit8 - min_size:
            pos = limit8 - min_size
        if pos + size > limit8:
            size = max(min_size, ((limit8 - pos) // 8) * 8)
        return pos, size

    rx, rw = _clamp_axis(area[0], area[2], width)
    ry, rh = _clamp_axis(area[1], area[3], height)
    return rx, ry, rw, rh


def apply_regional_conditioning(
    wf: dict[str, Any],
    regions: list[dict[str, Any]],
    registry: dict[str, Any] | None,
    width: int,
    height: int,
    mode: str = "final",
) -> str:
    """Create ConditioningSetArea + ConditioningCombine DAG for panel regions and wire positive."""
    if not regions:
        return "2"

    wf["100"] = {
        "class_type": "ConditioningSetArea",
        "inputs": {
            "conditioning": ["2", 0],
            "width": width,
            "height": height,
            "x": 0,
            "y": 0,
            "strength": 0.6,
        },
        "_meta": {"title": "Base Regional Conditioning"},
    }

    current_cond_id = "100"
    for idx, reg in enumerate(regions):
        rx, ry, rw, rh = _snap_region_coords(reg["area"], width, height)
        text_node_id = str(101 + idx * 2)
        area_node_id = str(102 + idx * 2)
        combine_node_id = str(200 + idx)

        wf[text_node_id] = {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": build_region_prompt(reg, registry=registry, mode=mode),
                "clip": ["1", 1],
            },
            "_meta": {"title": f"Region {idx + 1} Prompt"},
        }
        wf[area_node_id] = {
            "class_type": "ConditioningSetArea",
            "inputs": {
                "conditioning": [text_node_id, 0],
                "width": rw,
                "height": rh,
                "x": rx,
                "y": ry,
                "strength": float(reg.get("strength", 1.0)),
            },
            "_meta": {"title": f"Region {idx + 1} Area"},
        }
        wf[combine_node_id] = {
            "class_type": "ConditioningCombine",
            "inputs": {
                "conditioning_1": [current_cond_id, 0],
                "conditioning_2": [area_node_id, 0],
            },
            "_meta": {"title": f"Combine Region {idx + 1}"},
        }
        current_cond_id = combine_node_id

    if (
        "7" in wf
        and isinstance(wf["7"], dict)
        and wf["7"].get("class_type") == "ControlNetApplyAdvanced"
        and isinstance(wf["7"].get("inputs"), dict)
    ):
        wf["7"]["inputs"]["positive"] = [current_cond_id, 0]
    else:
        for node in wf.values():
            if (
                isinstance(node, dict)
                and node.get("class_type") in {"KSampler", "FaceDetailer"}
                and isinstance(node.get("inputs"), dict)
                and "positive" in node["inputs"]
            ):
                node["inputs"]["positive"] = [current_cond_id, 0]

    return current_cond_id


def bind_panel_workflow(
    workflow: dict[str, Any],
    panel: dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
    width: int,
    height: int,
    seed: int,
    pose_filename: str | None = None,
    oc_ref_filename: str | None = None,
    oc_weight: float = 0.75,
) -> dict[str, Any]:
    """Deep-copy manga_panel_api workflow and bind prompt, pose, OC ref, and sampler nodes."""
    wf = copy.deepcopy(workflow)
    wf["2"]["inputs"]["text"] = positive_prompt
    wf["3"]["inputs"]["text"] = negative_prompt
    wf["4"]["inputs"]["width"] = width
    wf["4"]["inputs"]["height"] = height
    if "5" in wf:
        if pose_filename:
            wf["5"]["inputs"]["image"] = pose_filename
        elif oc_ref_filename:
            wf["5"]["inputs"]["image"] = oc_ref_filename
    if "7" in wf:
        wf["7"]["inputs"]["strength"] = 0.85 if pose_filename else 0.0
    if "10" in wf:
        if oc_ref_filename:
            wf["10"]["inputs"]["image"] = oc_ref_filename
        elif pose_filename:
            wf["10"]["inputs"]["image"] = pose_filename
    if "11" in wf:
        wf["11"]["inputs"]["weight"] = oc_weight if oc_ref_filename else 0.0
    if "12" in wf:
        wf["12"]["inputs"]["seed"] = seed
    if "15" in wf:
        wf["15"]["inputs"]["seed"] = seed
    panel_id = str(panel.get("panel_id", "panel"))
    wf["16"]["inputs"]["filename_prefix"] = f"mangaforge_{panel_id}"
    return wf


def bind_refine_workflow(
    workflow: dict[str, Any],
    panel: dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
    draft_filename: str,
    width: int,
    height: int,
    seed: int,
    denoise: float = 0.5,
) -> dict[str, Any]:
    """Deep-copy manga_refine_api workflow and bind prompts, draft image, scale, and sampler."""
    wf = copy.deepcopy(workflow)
    wf["2"]["inputs"]["text"] = positive_prompt
    wf["3"]["inputs"]["text"] = negative_prompt
    wf["4"]["inputs"]["image"] = draft_filename
    wf["5"]["inputs"]["width"] = width
    wf["5"]["inputs"]["height"] = height
    wf["9"]["inputs"]["seed"] = seed
    wf["9"]["inputs"]["denoise"] = denoise
    if "15" in wf:
        wf["15"]["inputs"]["seed"] = seed
    panel_id = str(panel.get("panel_id", "panel"))
    wf["11"]["inputs"]["filename_prefix"] = f"mangaforge_{panel_id}_refined"
    return wf


def queue_prompt(
    server_url: str,
    workflow: dict[str, Any],
    client_id: str | None = None,
) -> dict[str, Any]:
    """Queue a bound ComfyUI API workflow via POST /prompt."""
    resolved_client_id = client_id or uuid.uuid4().hex
    payload = json.dumps({"prompt": workflow, "client_id": resolved_client_id}).encode("utf-8")
    req = urllib.request.Request(
        f"{server_url.rstrip('/')}/prompt",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    raw = request_with_retry(req)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"Unexpected /prompt response: {data!r}")
    return data


def poll_history(
    server_url: str,
    prompt_id: str,
    timeout_s: float = 120.0,
    poll_interval: float = 1.0,
) -> dict[str, Any]:
    """Poll GET /history/<prompt_id> with exponential backoff until outputs appear."""
    deadline = time.monotonic() + timeout_s
    delay = max(0.01, poll_interval)
    max_delay = delay * 4.0
    url = f"{server_url.rstrip('/')}/history/{urllib.parse.quote(prompt_id)}"

    while True:
        req = urllib.request.Request(url, method="GET")
        raw = request_with_retry(req, timeout=min(30.0, max(5.0, timeout_s)))
        data = json.loads(raw.decode("utf-8"))
        if isinstance(data, dict):
            entry = data.get(prompt_id)
            if isinstance(entry, dict):
                status = entry.get("status")
                if isinstance(status, dict) and status.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI execution error for {prompt_id}: {status}")
                if entry.get("outputs"):
                    return entry

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"Timed out waiting for ComfyUI prompt {prompt_id} after {timeout_s}s"
            )
        time.sleep(min(delay, remaining))
        delay = min(delay * 2.0, max_delay)


def extract_output_image(
    history_entry: dict[str, Any],
    preferred_node_id: str | None = None,
) -> dict[str, str]:
    """Extract the first output image descriptor from a ComfyUI history entry."""
    outputs = history_entry.get("outputs", {})
    if not isinstance(outputs, dict):
        raise RuntimeError(f"Invalid history outputs: {history_entry!r}")

    ordered_nodes: list[Any] = []
    if preferred_node_id and preferred_node_id in outputs:
        ordered_nodes.append(outputs[preferred_node_id])
    ordered_nodes.extend(v for k, v in outputs.items() if k != preferred_node_id)

    for node_out in ordered_nodes:
        if not isinstance(node_out, dict):
            continue
        images = node_out.get("images")
        if isinstance(images, list) and images:
            first = images[0]
            if isinstance(first, dict) and isinstance(first.get("filename"), str):
                return {
                    "filename": str(first["filename"]),
                    "subfolder": str(first.get("subfolder", "")),
                    "type": str(first.get("type", "output")),
                }

    raise RuntimeError(f"No output images found in history entry: {history_entry!r}")


_REV_FILE_RE = re.compile(r"^r(\d+)\.png$")


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _next_revision_path(revisions_root: Path, panel_id: str) -> tuple[int, Path]:
    panel_rev_dir = revisions_root / panel_id
    max_rev = 0
    if panel_rev_dir.is_dir():
        for entry in panel_rev_dir.iterdir():
            match = _REV_FILE_RE.fullmatch(entry.name)
            if match:
                max_rev = max(max_rev, int(match.group(1)))
    next_rev = max_rev + 1
    return next_rev, panel_rev_dir / f"r{next_rev:02d}.png"


def resolve_drafts_dir(out_dir: Path, drafts_dir: Path | None = None) -> Path:
    """Resolve draft PNG directory consistently across draft and refine modes.

    If ``drafts_dir`` is provided, return it unchanged. Otherwise, when ``out_dir``
    points to a stage directory (``panels``, ``refine``, or ``final``), return the
    sibling ``drafts`` directory (``out_dir.parent / "drafts"``); otherwise return
    ``out_dir`` directly.
    """
    if drafts_dir is not None:
        return drafts_dir
    if out_dir.name in {"panels", "refine", "final"}:
        return out_dir.parent / "drafts"
    return out_dir


def _panel_requests_oc(panel: dict[str, Any], registry: dict[str, Any] | None) -> bool:
    if not isinstance(registry, dict):
        return False
    char_map = registry.get("characters", {})
    if not isinstance(char_map, dict):
        return False

    explicit = str(panel.get("primary_oc") or panel.get("oc_ref_id") or "").strip()
    if explicit:
        entry = char_map.get(explicit)
        if isinstance(entry, dict) and entry.get("kind") == "oc":
            return True

    candidate_ids = [str(c) for c in panel.get("characters", [])]
    regions = panel.get("regions")
    if isinstance(regions, list):
        for reg in regions:
            if isinstance(reg, dict):
                candidate_ids.extend(str(c) for c in reg.get("characters", []))

    for cid in candidate_ids:
        entry = char_map.get(cid)
        if isinstance(entry, dict) and entry.get("kind") == "oc":
            return True
    return False


def get_panel_adapter_states(
    panel: dict[str, Any],
    registry: dict[str, Any] | None,
    workspace_dir: Path,
    wf_template: dict[str, Any],
    *,
    mode: str,
    bypass_eps_adapters: bool,
) -> dict[str, Any]:
    """Return 4-state adapter status ('applied'|'bypassed'|'missing'|'not_requested')."""
    pose_id = str(panel.get("pose_id", "")).strip()
    pose_path = resolve_pose_path(pose_id, workspace_dir) if pose_id else None
    if not pose_id:
        pose_state = "not_requested"
    elif pose_path is None:
        pose_state = "missing"
    elif mode == "refine" or bypass_eps_adapters or "7" not in wf_template:
        pose_state = "bypassed"
    else:
        pose_state = "applied"

    oc_ref_path = select_primary_oc_ref(panel, registry, workspace_dir)
    oc_requested = _panel_requests_oc(panel, registry)
    if not oc_requested:
        oc_state = "not_requested"
    elif oc_ref_path is None:
        multi_ref = select_primary_oc_ref(panel, registry, workspace_dir, allow_multi_char=True)
        oc_state = "bypassed" if multi_ref is not None else "missing"
    elif mode == "refine" or bypass_eps_adapters or "11" not in wf_template:
        oc_state = "bypassed"
    else:
        oc_state = "applied"

    return {
        "pose_id": pose_id,
        "pose_path": pose_path,
        "pose_state": pose_state,
        "oc_ref_path": oc_ref_path,
        "oc_state": oc_state,
    }


def download_output_image(
    server_url: str,
    filename: str,
    subfolder: str,
    image_type: str,
    dest: Path,
) -> Path:
    """Download a rendered image from ComfyUI /view atomically via a .tmp file."""
    query = urllib.parse.urlencode(
        {"filename": filename, "subfolder": subfolder, "type": image_type}
    )
    req = urllib.request.Request(f"{server_url.rstrip('/')}/view?{query}", method="GET")
    image_bytes = request_with_retry(req)
    if not image_bytes:
        raise RuntimeError(f"Empty image response from /view for {filename}")
    _atomic_write_bytes(dest, image_bytes)
    return dest


def _load_registry(registry_path: Path | None, workspace_dir: Path) -> dict[str, Any] | None:
    if registry_path is not None:
        if not registry_path.is_file():
            raise FileNotFoundError(f"Registry file not found: {registry_path}")
        data = json.loads(registry_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Registry JSON must be an object: {registry_path}")
        return data

    default_path = workspace_dir / ".mangaforge" / "characters" / "registry.json"
    if default_path.is_file():
        data = json.loads(default_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    return None


def _resolve_approved_source_path(
    chapter_dir: Path,
    entry: str | Path | dict[str, Any],
    panel_id: str,
) -> tuple[Path, str]:
    if isinstance(entry, dict):
        raw_png = entry.get("source_png") or entry.get("path")
        expected_sha = entry.get("source_sha256") or entry.get("sha256")
    else:
        raw_png = entry
        expected_sha = None
    if not raw_png:
        raise ValueError(f"[{panel_id}] Approved source entry is missing 'source_png'")
    src_path = Path(str(raw_png))
    resolved = src_path if src_path.is_absolute() else (chapter_dir / src_path)
    if not resolved.is_file():
        raise FileNotFoundError(f"[{panel_id}] Approved source PNG not found: {resolved}")
    actual_sha = pipeline_core.sha256_file(resolved)
    if expected_sha is not None and actual_sha != str(expected_sha):
        raise ValueError(
            f"[{panel_id}] Approved source SHA-256 mismatch: "
            f"expected {expected_sha}, got {actual_sha}"
        )
    return resolved, actual_sha


def _resolve_chapter_dir(chapter_out_dir: Path | None, out_dir: Path) -> Path | None:
    if chapter_out_dir is not None:
        return chapter_out_dir
    if out_dir.name in {"panels", "drafts", "refine", "final"}:
        return out_dir.parent
    return None


def render_storyboard(
    storyboard_path: Path,
    server_url: str,
    workflow_path: Path = PLUGIN_ROOT / "workflows" / "manga_panel_api.json",
    registry_path: Path | None = None,
    workspace_dir: Path = Path("."),
    out_dir: Path = Path("out/panels"),
    panel_id_filter: str | None = None,
    seed_override: int | None = None,
    dry_run: bool = False,
    timeout_s: float = 120.0,
    poll_interval: float = 1.0,
    enable_eps_adapters: bool | None = None,
    mode: str = "final",
    page_filter: int | None = None,
    drafts_dir: Path | None = None,
    refine_workflow_path: Path | None = None,
    strict_prompts: bool | None = None,
    require_approval: bool = False,
    chapter_out_dir: Path | None = None,
    approved_sources: dict[str, Any] | None = None,
    select_revision: bool = True,
    run_id: str | None = None,
) -> list[Path]:
    """Render all panels (or filtered page/panel) of a storyboard via ComfyUI API."""
    if mode not in {"draft", "refine", "final"}:
        raise ValueError(f"Invalid render mode {mode!r}; expected 'draft', 'refine', or 'final'")

    effective_strict = (mode in {"draft", "refine"}) if strict_prompts is None else strict_prompts

    sb = json.loads(storyboard_path.read_text(encoding="utf-8"))
    chapter_rating = str(sb.get("content_rating", "sfw")).lower()
    registry = _load_registry(registry_path, workspace_dir)
    if mode == "refine":
        raw_refine_wf = (
            refine_workflow_path
            if refine_workflow_path is not None
            else PLUGIN_ROOT / "workflows" / "manga_refine_api.json"
        )
        resolved_wf_path = resolve_workflow_path(raw_refine_wf)
    else:
        resolved_wf_path = resolve_workflow_path(workflow_path)
    wf_template = load_workflow_template(resolved_wf_path)
    wf_neg = str(wf_template.get("3", {}).get("inputs", {}).get("text", ""))
    default_neg = merge_tags(wf_neg, DEFAULT_NEGATIVE_BASE)
    bypass_eps_adapters = mode != "refine" and (
        (enable_eps_adapters is False)
        or (enable_eps_adapters is None and is_vpred_workflow(wf_template))
    )

    selected_pages: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for page in sb.get("pages", []):
        if page_filter is not None and page.get("page_number") != page_filter:
            continue
        matched_panels = [
            panel
            for panel in page.get("panels", [])
            if panel_id_filter is None or str(panel["panel_id"]) == panel_id_filter
        ]
        if matched_panels:
            selected_pages.append((page, matched_panels))

    if panel_id_filter is not None and not selected_pages:
        raise ValueError(f"Panel {panel_id_filter!r} not found in {storyboard_path}")
    if page_filter is not None and not selected_pages:
        raise ValueError(f"Page {page_filter} not found in {storyboard_path}")

    # Validate the entire selection before any network request, so a late bad panel
    # cannot leave a partially submitted page.
    tier = "draft" if mode == "draft" else "final"
    prepared: dict[str, tuple[str, int, int, int, int]] = {}
    for _, matched_panels in selected_pages:
        for panel in matched_panels:
            pid = str(panel["panel_id"])
            if pid in prepared:
                raise ValueError(f"[{pid}] duplicate panel_id")
            issues = validate_prompt_detail(panel)
            if issues:
                joined = "; ".join(issues)
                if effective_strict:
                    raise ValueError(f"[{pid}] Prompt detail check failed: {joined}")
                print(f"[prompt_warn] [{pid}] {joined}")
            # The compiler refuses invalid structured data even in legacy non-strict mode.
            prompt = build_panel_prompt(
                panel, registry=registry, content_rating=chapter_rating, mode=mode
            )
            x0, y0, x1, y1 = pipeline_core.compute_panel_box(panel)
            frame_w, frame_h = x1 - x0, y1 - y0
            width, height = pipeline_core.choose_render_dimensions(frame_w, frame_h, tier=tier)
            pipeline_core.cover_crop(
                (width, height),
                (frame_w, frame_h),
                panel.get("crop_anchor"),
                panel.get("anchor_boxes"),
                panel_id=pid,
                polygon=pipeline_core.compute_panel_polygon(panel),
            )
            prepared[pid] = (prompt, frame_w, frame_h, width, height)

    resolved_chapter_dir = _resolve_chapter_dir(chapter_out_dir, out_dir)
    approved_draft_paths: dict[str, Path] = {}
    page_approvals_cache: dict[int, dict[str, Any]] = {}

    if require_approval:
        if resolved_chapter_dir is None:
            raise ValueError("chapter_out_dir is required when require_approval=True")
        for page, matched_panels in selected_pages:
            page_num = int(page["page_number"])
            if mode in {"draft", "final"}:
                ok_a, reason_a = pipeline_core.check_gate_a(resolved_chapter_dir, page_num, page)
                if not ok_a:
                    raise ValueError(f"Page {page_num} blocked by Gate A: {reason_a}")
                page_approvals_cache[page_num] = pipeline_core.load_page_approval(
                    resolved_chapter_dir, page_num
                )
            else:
                ok_b, reason_b = pipeline_core.check_gate_b(resolved_chapter_dir, page_num, page)
                if not ok_b:
                    raise ValueError(f"Page {page_num} blocked by Gate B: {reason_b}")
                approval_rec = pipeline_core.load_page_approval(resolved_chapter_dir, page_num)
                page_approvals_cache[page_num] = approval_rec
                b_rec = (
                    approval_rec.get("page_approval") or approval_rec.get("draft_approval") or {}
                )
                recorded_sources = (
                    b_rec.get("approved_sources") or approval_rec.get("approved_sources") or {}
                )
                for panel in matched_panels:
                    pid = str(panel["panel_id"])
                    gate_entry = recorded_sources.get(pid)
                    if not isinstance(gate_entry, dict):
                        raise ValueError(f"[{pid}] Gate B missing approved source entry")
                    gate_sha = str(gate_entry.get("source_sha256", ""))
                    if approved_sources is not None:
                        if pid not in approved_sources:
                            raise ValueError(f"[{pid}] Missing panel in approved_sources")
                        src_path, src_sha = _resolve_approved_source_path(
                            resolved_chapter_dir, approved_sources[pid], pid
                        )
                        if src_sha != gate_sha:
                            raise ValueError(
                                f"[{pid}] approved_sources SHA-256 mismatch with Gate B approval"
                            )
                        approved_draft_paths[pid] = src_path
                    else:
                        src_path, _ = _resolve_approved_source_path(
                            resolved_chapter_dir, gate_entry, pid
                        )
                        approved_draft_paths[pid] = src_path

    use_facedetailer = mode != "draft" and "14" in wf_template and "15" in wf_template
    if not dry_run:
        check_server_health(server_url)
        if use_facedetailer:
            try:
                info_req = urllib.request.Request(
                    f"{server_url.rstrip('/')}/object_info/UltralyticsDetectorProvider"
                )
                info_raw = request_with_retry(info_req, timeout=10.0, max_retries=1)
                info_data = json.loads(info_raw.decode("utf-8"))
                if isinstance(info_data, dict) and "UltralyticsDetectorProvider" not in info_data:
                    use_facedetailer = False
            except Exception:
                use_facedetailer = True
            if not use_facedetailer:
                print(
                    "[comfy_client] UltralyticsDetectorProvider not found on server; "
                    "bypassing FaceDetailer (nodes 14/15)."
                )

    effective_drafts_dir = resolve_drafts_dir(out_dir, drafts_dir)
    stage_out_dir = effective_drafts_dir if mode == "draft" else out_dir
    revisions_root = stage_out_dir / "revisions"
    effective_run_id = run_id or f"{mode}-{uuid.uuid4().hex[:8]}"
    storyboard_sha = (
        pipeline_core.sha256_file(storyboard_path)
        if chapter_out_dir is not None and not dry_run
        else None
    )

    rendered_paths: list[Path] = []
    for page, matched_panels in selected_pages:
        page_num = int(page["page_number"])
        page_panel_records: list[dict[str, Any]] = []

        for panel in matched_panels:
            pid = str(panel["panel_id"])
            positive_prompt, frame_w, frame_h, width, height = prepared[pid]
            negative_prompt = build_negative_prompt(
                panel,
                default_negative=default_neg,
                content_rating=chapter_rating,
                mode=mode,
            )
            raw_seed = seed_override if seed_override is not None else panel.get("seed")
            seed = int(raw_seed) if raw_seed is not None else deterministic_seed(pid)

            adapters = get_panel_adapter_states(
                panel,
                registry,
                workspace_dir,
                wf_template,
                mode=mode,
                bypass_eps_adapters=bypass_eps_adapters,
            )
            pose_id = adapters["pose_id"]
            pose_path = adapters["pose_path"]
            pose_state = adapters["pose_state"]
            oc_ref_path = adapters["oc_ref_path"]
            oc_state = adapters["oc_state"]
            pose_label = f"{pose_id or 'none'}({pose_state})"
            oc_label = f"{oc_ref_path.name if oc_ref_path else 'none'}({oc_state})"

            if pose_state in ("missing", "bypassed") or oc_state in ("missing", "bypassed"):
                reason = (
                    "V-pred default bypass"
                    if (bypass_eps_adapters and enable_eps_adapters is None)
                    else "disabled or unavailable"
                )
                print(
                    f"[adapter_warn] [{pid}] {reason}: ControlNet={pose_state}, "
                    f"IP-Adapter={oc_state}",
                    file=sys.stderr,
                )

            draft_path = approved_draft_paths.get(pid, effective_drafts_dir / f"{pid}.png")
            if mode == "refine" and draft_path.is_file() and panel.get("anchor_boxes"):
                # ImageScale uses a fixed center crop, including for older approved PNGs.
                with Image.open(draft_path) as source:
                    pipeline_core.cover_crop(
                        source.size,
                        (width, height),
                        anchor_boxes=panel["anchor_boxes"],
                        panel_id=pid,
                        fixed_center=True,
                    )
            if dry_run:
                if mode == "refine":
                    draft_label = (
                        draft_path.name if draft_path.is_file() else f"MISSING({draft_path})"
                    )
                    print(
                        f"[{pid}] [refine] {width}x{height} seed={seed} draft={draft_label} "
                        f"pose={pose_label} oc_ref={oc_label} | prompt={positive_prompt}"
                    )
                else:
                    print(
                        f"[{pid}] [{mode}] {width}x{height} seed={seed} pose={pose_label} "
                        f"oc_ref={oc_label} | prompt={positive_prompt}"
                    )
                continue

            regions = panel.get("regions")
            if mode == "refine":
                if not draft_path.is_file():
                    raise FileNotFoundError(f"Missing draft image for refine mode: {draft_path}")
                uploaded_draft = upload_image(server_url, draft_path)
                bound_wf = bind_refine_workflow(
                    workflow=wf_template,
                    panel=panel,
                    positive_prompt=positive_prompt,
                    negative_prompt=negative_prompt,
                    draft_filename=uploaded_draft,
                    width=width,
                    height=height,
                    seed=seed,
                    denoise=0.5,
                )
                if not use_facedetailer:
                    bound_wf.pop("14", None)
                    bound_wf.pop("15", None)
                    bound_wf["11"]["inputs"]["images"] = ["10", 0]
                if isinstance(regions, list) and regions:
                    apply_regional_conditioning(
                        bound_wf, regions, registry, width, height, mode=mode
                    )
                preferred_out_node = "11"
            else:
                if bypass_eps_adapters:
                    pose_filename = None
                    oc_ref_filename = None
                else:
                    pose_filename = upload_image(server_url, pose_path) if pose_path else None
                    oc_ref_filename = upload_image(server_url, oc_ref_path) if oc_ref_path else None
                oc_weight = 0.45 if len(panel.get("characters", [])) >= 2 else 0.75
                bound_wf = bind_panel_workflow(
                    workflow=wf_template,
                    panel=panel,
                    positive_prompt=positive_prompt,
                    negative_prompt=negative_prompt,
                    width=width,
                    height=height,
                    seed=seed,
                    pose_filename=pose_filename,
                    oc_ref_filename=oc_ref_filename,
                    oc_weight=oc_weight,
                )
                if bypass_eps_adapters:
                    _bypass_eps_adapters(bound_wf)
                if (
                    mode == "draft"
                    and "12" in bound_wf
                    and isinstance(bound_wf["12"].get("inputs"), dict)
                ):
                    bound_wf["12"]["inputs"]["steps"] = 28
                if not use_facedetailer:
                    bound_wf.pop("14", None)
                    bound_wf.pop("15", None)
                    if "16" in bound_wf and isinstance(bound_wf["16"].get("inputs"), dict):
                        bound_wf["16"]["inputs"]["images"] = ["13", 0]
                if isinstance(regions, list) and regions:
                    apply_regional_conditioning(
                        bound_wf, regions, registry, width, height, mode=mode
                    )
                preferred_out_node = "16"

            queued = queue_prompt(server_url, bound_wf)
            prompt_id = str(queued["prompt_id"])
            history_entry = poll_history(
                server_url,
                prompt_id,
                timeout_s=timeout_s,
                poll_interval=poll_interval,
            )
            img_info = extract_output_image(history_entry, preferred_node_id=preferred_out_node)
            rev_num, rev_path = _next_revision_path(revisions_root, pid)
            download_output_image(
                server_url,
                filename=img_info["filename"],
                subfolder=img_info["subfolder"],
                image_type=img_info["type"],
                dest=rev_path,
            )
            active_path = stage_out_dir / f"{pid}.png"
            if select_revision:
                _atomic_write_bytes(active_path, rev_path.read_bytes())
                returned_path = active_path
            else:
                returned_path = rev_path

            rendered_paths.append(returned_path)
            print(f"[{pid}] saved -> {returned_path} (rev={rev_num})")

            if chapter_out_dir is not None:
                page_panel_records.append(
                    {
                        "panel_id": pid,
                        "revision": rev_num,
                        "revision_png": str(rev_path),
                        "active_png": str(active_path) if select_revision else None,
                        "selected": select_revision,
                        "sha256": pipeline_core.sha256_file(rev_path),
                        "seed_requested": raw_seed,
                        "seed_effective": seed,
                        "prompt_id": prompt_id,
                        "render_size": [width, height],
                        "frame_size": [frame_w, frame_h],
                        "pose_state": pose_state,
                        "oc_state": oc_state,
                        "prompt_effective": positive_prompt,
                    }
                )

        if chapter_out_dir is not None and not dry_run and page_panel_records:
            approval_rec = page_approvals_cache.get(page_num) or pipeline_core.load_page_approval(
                chapter_out_dir, page_num
            )
            record = pipeline_core.create_run_record(
                chapter_id=str(sb.get("chapter_id", "")),
                page_number=page_num,
                run_id=effective_run_id,
                stage=mode,
                storyboard_sha256=storyboard_sha,
                nemu_sha256=pipeline_core.compute_nemu_hash(page),
                layout_sha256=pipeline_core.compute_layout_hash(page),
                nemu_approval=approval_rec.get("nemu_approval"),
                page_approval=approval_rec.get("page_approval"),
                panels=page_panel_records,
            )
            pipeline_core.write_run_record(chapter_out_dir, effective_run_id, page_num, record)

    return rendered_paths


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Dispatch manga storyboard panels to ComfyUI API (local or Kaggle tunnel)."
    )
    parser.add_argument("storyboard", type=Path, help="Path to storyboard JSON")
    parser.add_argument(
        "--server",
        default=os.environ.get("KAGGLE_COMFY_URL", "http://127.0.0.1:8188"),
        help="ComfyUI server URL (default: $KAGGLE_COMFY_URL or http://127.0.0.1:8188)",
    )
    parser.add_argument(
        "--workflow",
        type=Path,
        default=Path("workflows/manga_panel_api.json"),
        help="ComfyUI API workflow JSON (default: workflows/manga_panel_api.json)",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=None,
        help="Optional path to .mangaforge/characters/registry.json",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("."),
        help="Story workspace directory (default: .)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("out/panels"),
        help="Output directory for downloaded panel PNGs (default: out/panels)",
    )
    parser.add_argument(
        "--panel-id",
        type=str,
        default=None,
        help="Render only a single panel ID (for targeted re-rolls)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Override KSampler/FaceDetailer seed for rendered panel(s)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print compiled prompts without calling ComfyUI",
    )
    parser.add_argument(
        "--enable-eps-adapters",
        action="store_true",
        default=None,
        help="Keep SDXL-1.0 eps ControlNet and IP-Adapter nodes enabled on V-pred workflows",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--draft",
        action="store_true",
        help="Render 1 MP 28-step drafts without FaceDetailer",
    )
    mode_group.add_argument(
        "--refine",
        action="store_true",
        help="Refine draft PNGs via Img2Img (manga_refine_api.json)",
    )
    parser.add_argument(
        "--page",
        type=int,
        default=None,
        help="Render only panels from a single page_number",
    )
    parser.add_argument(
        "--drafts-dir",
        type=Path,
        default=None,
        help="Directory for draft PNGs (default: <out-dir>/../drafts)",
    )
    parser.add_argument(
        "--refine-workflow",
        type=Path,
        default=Path("workflows/manga_refine_api.json"),
        help="ComfyUI Img2Img refine workflow JSON (default: workflows/manga_refine_api.json)",
    )
    parser.add_argument(
        "--strict-prompts",
        action="store_true",
        help="Fail on sparse or setting-less panel prompt_tags instead of warning",
    )
    return parser


def _resolve_workflow_arg(wf_arg: Path, workspace_dir: Path) -> Path:
    return (
        wf_arg
        if wf_arg.is_absolute() or not (workspace_dir / wf_arg).is_file()
        else (workspace_dir / wf_arg).resolve()
    )


def _resolve_user_path(path: Path, base_dir: Path) -> Path:
    return path if path.is_absolute() else (base_dir / path).resolve()


def _resolve_input_path(path: Path, workspace_dir: Path) -> Path:
    if path.is_absolute():
        return path
    ws_candidate = (workspace_dir / path).resolve()
    if ws_candidate.exists():
        return ws_candidate
    cwd_candidate = (Path.cwd() / path).resolve()
    if cwd_candidate.exists():
        return cwd_candidate
    return ws_candidate


def main() -> None:
    """CLI entry point for MangaForge ComfyUI client."""
    args = _build_parser().parse_args()
    workspace_dir = _resolve_user_path(args.workspace, Path.cwd())
    storyboard_path = _resolve_input_path(args.storyboard, workspace_dir)
    registry_path = (
        _resolve_input_path(args.registry, workspace_dir) if args.registry is not None else None
    )
    out_dir = _resolve_user_path(args.out_dir, workspace_dir)
    drafts_dir = (
        _resolve_user_path(args.drafts_dir, workspace_dir)
        if args.drafts_dir is not None
        else resolve_drafts_dir(out_dir)
    )
    wf_candidate = _resolve_workflow_arg(args.workflow, workspace_dir)
    refine_wf_candidate = _resolve_workflow_arg(args.refine_workflow, workspace_dir)
    mode = "draft" if args.draft else ("refine" if args.refine else "final")
    render_storyboard(
        storyboard_path=storyboard_path,
        server_url=args.server,
        workflow_path=wf_candidate,
        registry_path=registry_path,
        workspace_dir=workspace_dir,
        out_dir=out_dir,
        panel_id_filter=args.panel_id,
        seed_override=args.seed,
        dry_run=args.dry_run,
        enable_eps_adapters=args.enable_eps_adapters,
        mode=mode,
        page_filter=args.page,
        drafts_dir=drafts_dir,
        refine_workflow_path=refine_wf_candidate,
        strict_prompts=True if args.strict_prompts else None,
    )


if __name__ == "__main__":
    main()
