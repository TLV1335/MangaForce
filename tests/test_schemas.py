from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STORYBOARD_SCHEMA_PATH = ROOT / "schemas" / "storyboard.schema.json"
REGISTRY_SCHEMA_PATH = ROOT / "schemas" / "character_registry.schema.json"
DEMO_PAGE_PATH = ROOT / "examples" / "demo_page.json"
DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _is_norm_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and 0.0 <= value <= 1.0


def _is_strict_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_norm_box(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 4 and all(_is_norm_number(v) for v in value)


def _validate_crop_anchor(anchor: Any, prefix: str) -> list[str]:
    if isinstance(anchor, list):
        if len(anchor) != 2 or not all(_is_norm_number(v) for v in anchor):
            return [f"{prefix}.crop_anchor: must be [x, y] in 0.0..1.0"]
        return []
    if isinstance(anchor, dict):
        if not _is_norm_number(anchor.get("x")) or not _is_norm_number(anchor.get("y")):
            return [f"{prefix}.crop_anchor: object must have numeric x, y in 0.0..1.0"]
        return []
    return [f"{prefix}.crop_anchor: must be [x, y] or {{x, y}}"]


def _validate_anchor_boxes(boxes: Any, prefix: str) -> list[str]:
    if not isinstance(boxes, list):
        return [f"{prefix}.anchor_boxes: must be an array"]
    errors: list[str] = []
    for idx, item in enumerate(boxes):
        item_prefix = f"{prefix}.anchor_boxes[{idx}]"
        if isinstance(item, list):
            if not _is_norm_box(item):
                errors.append(f"{item_prefix}: must be 4 numbers in 0.0..1.0")
        elif isinstance(item, dict):
            if "box" not in item or not _is_norm_box(item["box"]):
                errors.append(f"{item_prefix}.box: must be 4 numbers in 0.0..1.0")
            if "label" in item and not isinstance(item["label"], str):
                errors.append(f"{item_prefix}.label: must be a string")
            if item.get("purpose", "content") not in {"content", "dialogue", "whitespace"}:
                errors.append(f"{item_prefix}.purpose: invalid value")
        else:
            errors.append(f"{item_prefix}: must be a [x, y, w, h] array or {{box, label}} object")
    return errors


def _validate_structured_panel_intent(panel: dict[str, Any], prefix: str) -> list[str]:
    errors: list[str] = []
    for str_field in ("beat_id", "source_ref", "scene_id", "camera", "pose_id", "sfx"):
        if str_field in panel and not isinstance(panel[str_field], str):
            errors.append(f"{prefix}.{str_field}: must be a string")
    if "speedlines" in panel and not isinstance(panel["speedlines"], bool):
        errors.append(f"{prefix}.speedlines: must be a boolean")
    if "face_expected" in panel and not isinstance(panel["face_expected"], bool):
        errors.append(f"{prefix}.face_expected: must be a boolean")
    if "continuity_from" in panel:
        cont = panel["continuity_from"]
        if cont is not None and not isinstance(cont, str):
            errors.append(f"{prefix}.continuity_from: must be a string or null")
    if "must_show" in panel and not _is_str_list(panel["must_show"]):
        errors.append(f"{prefix}.must_show: must be an array of strings")

    for field, keys in (
        ("state", {"outfit", "pose", "position"}),
        ("acting", {"gaze_target", "eyes", "eyebrows", "mouth", "head", "shoulders", "expression"}),
    ):
        if field not in panel:
            continue
        value = panel[field]
        if not isinstance(value, dict):
            errors.append(f"{prefix}.{field}: must be an object")
        else:
            if not value:
                errors.append(f"{prefix}.{field}: must not be empty")
            for key, item in value.items():
                if key not in keys:
                    errors.append(f"{prefix}.{field}.{key}: unknown property")
                elif not isinstance(item, str) or not item.strip():
                    errors.append(f"{prefix}.{field}.{key}: must be a non-empty string")

    if "action" in panel:
        action = panel["action"]
        if not isinstance(action, dict):
            errors.append(f"{prefix}.action: must be an object")
        else:
            for key in ("actor", "verb", "object"):
                if key in action and not isinstance(action[key], str):
                    errors.append(f"{prefix}.action.{key}: must be a string")

    if "composition" in panel:
        comp = panel["composition"]
        if not isinstance(comp, dict):
            errors.append(f"{prefix}.composition: must be an object")
        else:
            for key in ("shot", "hand_side", "sfx_zone"):
                if key in comp and not isinstance(comp[key], str):
                    errors.append(f"{prefix}.composition.{key}: must be a string")

    if "environment" in panel:
        env = panel["environment"]
        if not isinstance(env, dict):
            errors.append(f"{prefix}.environment: must be an object")
        else:
            for key in ("place", "light"):
                if key in env and not isinstance(env[key], str):
                    errors.append(f"{prefix}.environment.{key}: must be a string")
            if "fixed_landmarks" in env and not _is_str_list(env["fixed_landmarks"]):
                errors.append(f"{prefix}.environment.fixed_landmarks: must be an array of strings")

    if "crop_anchor" in panel:
        errors.extend(_validate_crop_anchor(panel["crop_anchor"], prefix))
    if "anchor_boxes" in panel:
        errors.extend(_validate_anchor_boxes(panel["anchor_boxes"], prefix))
    return errors


def _validate_bubble(
    bubble: Any,
    bubble_schema: dict[str, Any],
    prefix: str,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(bubble, dict):
        return [f"{prefix}: bubble must be an object"]

    b_props = bubble_schema["properties"]
    for req in bubble_schema["required"]:
        if req not in bubble or not isinstance(bubble[req], str):
            errors.append(f"{prefix}: missing or non-string required field '{req}'")

    if "pos" in bubble and bubble["pos"] not in b_props["pos"]["enum"]:
        errors.append(f"{prefix}.pos: invalid value {bubble['pos']!r}")

    if "type" in bubble and bubble["type"] not in b_props["type"]["enum"]:
        errors.append(f"{prefix}.type: invalid value {bubble['type']!r}")

    for coord in ("x", "y", "tail_x", "tail_y"):
        if coord in bubble and not _is_norm_number(bubble[coord]):
            errors.append(f"{prefix}.{coord}: must be a number in 0.0..1.0")
    return errors


def _validate_region(
    region: Any,
    region_schema: dict[str, Any],
    prefix: str,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(region, dict):
        return [f"{prefix}: region must be an object"]

    for req in region_schema["required"]:
        if req not in region:
            errors.append(f"{prefix}: missing required field '{req}'")

    if "area" in region:
        area = region["area"]
        if (
            not isinstance(area, list)
            or len(area) != 4
            or not all(_is_norm_number(v) for v in area)
        ):
            errors.append(f"{prefix}.area: must be 4 numbers in 0.0..1.0")

    if "prompt_tags" in region and not isinstance(region["prompt_tags"], str):
        errors.append(f"{prefix}.prompt_tags: must be a string")

    if "characters" in region:
        chars = region["characters"]
        if not isinstance(chars, list) or not all(isinstance(c, str) for c in chars):
            errors.append(f"{prefix}.characters: must be an array of strings")

    if "strength" in region:
        strength = region["strength"]
        if (
            isinstance(strength, bool)
            or not isinstance(strength, (int, float))
            or not (0.0 <= strength <= 2.0)
        ):
            errors.append(f"{prefix}.strength: must be a number in 0.0..2.0")
    return errors


def _validate_panel(
    panel: Any,
    panel_schema: dict[str, Any],
    prefix: str,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(panel, dict):
        return [f"{prefix}: panel must be an object"]

    p_props = panel_schema["properties"]
    for req in panel_schema["required"]:
        if req not in panel:
            errors.append(f"{prefix}: missing required field '{req}'")

    if "panel_id" in panel and not isinstance(panel["panel_id"], str):
        errors.append(f"{prefix}.panel_id: must be a string")
    if "prompt_tags" in panel and not isinstance(panel["prompt_tags"], str):
        errors.append(f"{prefix}.prompt_tags: must be a string")
    if "negative_tags" in panel and not isinstance(panel["negative_tags"], str):
        errors.append(f"{prefix}.negative_tags: must be a string")
    if "seed" in panel and not _is_strict_int(panel["seed"]):
        errors.append(f"{prefix}.seed: must be an integer")
    if (
        "content_rating" in panel
        and panel["content_rating"] not in p_props["content_rating"]["enum"]
    ):
        errors.append(f"{prefix}.content_rating: invalid value {panel['content_rating']!r}")

    if "characters" in panel:
        chars = panel["characters"]
        if not isinstance(chars, list) or not all(isinstance(c, str) for c in chars):
            errors.append(f"{prefix}.characters: must be an array of strings")

    if "box" in panel:
        box = panel["box"]
        if not isinstance(box, list) or len(box) != 4 or not all(_is_norm_number(v) for v in box):
            errors.append(f"{prefix}.box: must be 4 numbers in 0.0..1.0")

    if "polygon" in panel:
        poly = panel["polygon"]
        if not isinstance(poly, list) or len(poly) < 3:
            errors.append(f"{prefix}.polygon: must be an array of at least 3 [x, y] points")
        else:
            for idx, pt in enumerate(poly):
                if (
                    not isinstance(pt, list)
                    or len(pt) != 2
                    or not all(_is_norm_number(v) for v in pt)
                ):
                    errors.append(f"{prefix}.polygon[{idx}]: must be 2 numbers in 0.0..1.0")

    if "speech_bubbles" in panel:
        bubbles = panel["speech_bubbles"]
        bubble_schema = p_props["speech_bubbles"]["items"]
        if not isinstance(bubbles, list):
            errors.append(f"{prefix}.speech_bubbles: must be an array")
        else:
            for idx, bubble in enumerate(bubbles):
                errors.extend(_validate_bubble(bubble, bubble_schema, f"{prefix}.bubbles[{idx}]"))

    if "regions" in panel:
        regions = panel["regions"]
        region_schema = p_props["regions"]["items"]
        if not isinstance(regions, list):
            errors.append(f"{prefix}.regions: must be an array")
        else:
            for idx, region in enumerate(regions):
                errors.extend(_validate_region(region, region_schema, f"{prefix}.regions[{idx}]"))

    errors.extend(_validate_structured_panel_intent(panel, prefix))
    return errors


def _validate_page_intent(page: dict[str, Any], prefix: str) -> list[str]:
    errors: list[str] = []
    for str_field in ("beat_id", "source_ref", "scene_id"):
        if str_field in page and not isinstance(page[str_field], str):
            errors.append(f"{prefix}.{str_field}: must be a string")
    if "adaptation_choices" in page and not _is_str_list(page["adaptation_choices"]):
        errors.append(f"{prefix}.adaptation_choices: must be an array of strings")
    for gate_field in ("nemu_approval", "draft_approval", "page_approval"):
        if gate_field in page:
            val = page[gate_field]
            if val is not None and not isinstance(val, bool):
                errors.append(f"{prefix}.{gate_field}: must be a boolean or null")
    return errors


def validate_storyboard(data: Any, schema: dict[str, Any]) -> list[str]:
    """Validate a storyboard payload against schemas/storyboard.schema.json."""
    if not isinstance(data, dict):
        return ["root: must be an object"]

    errors: list[str] = []
    root_props = schema["properties"]
    for req in schema["required"]:
        if req not in data:
            errors.append(f"root: missing required field '{req}'")

    if "chapter_id" in data and not isinstance(data["chapter_id"], str):
        errors.append("root.chapter_id: must be a string")
    if "reading_order" in data and data["reading_order"] not in root_props["reading_order"]["enum"]:
        errors.append(f"root.reading_order: invalid value {data['reading_order']!r}")
    if (
        "content_rating" in data
        and data["content_rating"] not in root_props["content_rating"]["enum"]
    ):
        errors.append(f"root.content_rating: invalid value {data['content_rating']!r}")

    pages = data.get("pages")
    if pages is not None:
        if not isinstance(pages, list):
            errors.append("root.pages: must be an array")
        else:
            page_schema = root_props["pages"]["items"]
            page_props = page_schema["properties"]
            panel_schema = page_props["panels"]["items"]
            for p_idx, page in enumerate(pages):
                p_prefix = f"pages[{p_idx}]"
                if not isinstance(page, dict):
                    errors.append(f"{p_prefix}: must be an object")
                    continue
                for req in page_schema["required"]:
                    if req not in page:
                        errors.append(f"{p_prefix}: missing required field '{req}'")
                if "page_number" in page and not _is_strict_int(page["page_number"]):
                    errors.append(f"{p_prefix}.page_number: must be an integer")
                if "layout" in page and page["layout"] not in page_props["layout"]["enum"]:
                    errors.append(f"{p_prefix}.layout: invalid value {page['layout']!r}")
                errors.extend(_validate_page_intent(page, p_prefix))
                if "panels" in page:
                    if not isinstance(page["panels"], list):
                        errors.append(f"{p_prefix}.panels: must be an array")
                    else:
                        for pan_idx, panel in enumerate(page["panels"]):
                            pan_prefix = f"{p_prefix}.panels[{pan_idx}]"
                            errors.extend(_validate_panel(panel, panel_schema, pan_prefix))
    return errors


def validate_reading_order(page: dict[str, Any], reading_order: str = "rtl") -> list[str]:
    """Verify panel bounds, non-overlap, and RTL/LTR reading order on a page."""
    if reading_order not in ("rtl", "ltr"):
        return [f"invalid reading_order {reading_order!r}"]

    panels = page.get("panels")
    if not isinstance(panels, list):
        return ["page.panels must be an array"]

    eps = 1e-6
    errors: list[str] = []
    parsed: list[tuple[str, float, float, float, float]] = []

    for idx, panel in enumerate(panels):
        pid = str(panel.get("panel_id", f"panels[{idx}]"))
        box = panel.get("box")
        if not _is_norm_box(box):
            errors.append(f"{pid}: invalid box {box!r}")
            continue
        x, y, w, h = (float(v) for v in box)
        if w <= eps or h <= eps:
            errors.append(f"{pid}: box width/height must be positive")
        if x + w > 1.0 + eps or y + h > 1.0 + eps:
            errors.append(f"{pid}: box overflows page bounds ({x + w:.3f}, {y + h:.3f})")
        parsed.append((pid, x, y, w, h))

    for i in range(len(parsed)):
        pid_a, ax, ay, aw, ah = parsed[i]
        for j in range(i + 1, len(parsed)):
            pid_b, bx, by, bw, bh = parsed[j]
            ix = min(ax + aw, bx + bw) - max(ax, bx)
            iy = min(ay + ah, by + bh) - max(ay, by)
            if ix > eps and iy > eps:
                errors.append(f"{pid_a} and {pid_b}: overlapping panel boxes")

    for i in range(len(parsed) - 1):
        pid_a, ax, ay, aw, ah = parsed[i]
        pid_b, bx, by, bw, bh = parsed[i + 1]
        v_overlap = min(ay + ah, by + bh) - max(ay, by)
        if v_overlap > eps:
            if reading_order == "rtl" and ax + aw <= bx + eps:
                errors.append(
                    f"{pid_a} -> {pid_b}: RTL violation (top-right must precede top-left)"
                )
            elif reading_order == "ltr" and bx + bw <= ax + eps:
                errors.append(
                    f"{pid_a} -> {pid_b}: LTR violation (top-left must precede top-right)"
                )
        elif by + bh <= ay + eps:
            errors.append(f"{pid_a} -> {pid_b}: vertical violation (top must precede bottom)")

    return errors


def validate_character_registry(data: Any, schema: dict[str, Any]) -> list[str]:
    """Validate a character registry payload against schemas/character_registry.schema.json."""
    if not isinstance(data, dict):
        return ["root: must be an object"]

    errors: list[str] = []
    root_props = schema["properties"]
    for req in schema["required"]:
        if req not in data:
            errors.append(f"root: missing required field '{req}'")
    for extra in set(data) - set(root_props):
        errors.append(f"root: unexpected property '{extra}'")

    if "story_title" in data and not isinstance(data["story_title"], str):
        errors.append("root.story_title: must be a string")

    characters = data.get("characters")
    if characters is None:
        return errors
    if not isinstance(characters, dict):
        return [*errors, "root.characters: must be an object"]

    pattern_map = root_props["characters"]["patternProperties"]
    id_pattern_str, char_schema = next(iter(pattern_map.items()))
    id_regex = re.compile(id_pattern_str)
    char_props = char_schema["properties"]
    ref_regex = re.compile(char_props["ref_image"]["pattern"])

    for char_id, entry in characters.items():
        if not isinstance(char_id, str) or not id_regex.match(char_id):
            errors.append(f"characters.{char_id}: char_id must match {id_pattern_str}")
            continue
        if not isinstance(entry, dict):
            errors.append(f"characters.{char_id}: must be an object")
            continue
        for req in char_schema["required"]:
            if req not in entry or not isinstance(entry[req], str):
                errors.append(f"characters.{char_id}: missing or non-string '{req}'")
        for extra in set(entry) - set(char_props):
            errors.append(f"characters.{char_id}: unexpected property '{extra}'")
        if "kind" in entry and entry["kind"] not in char_props["kind"]["enum"]:
            errors.append(f"characters.{char_id}.kind: invalid value {entry['kind']!r}")
        for opt_str in ("danbooru_tag", "appearance_tags", "default_outfit", "notes"):
            if opt_str in entry and not isinstance(entry[opt_str], str):
                errors.append(f"characters.{char_id}.{opt_str}: must be a string")
        if "ref_image" in entry:
            ref = entry["ref_image"]
            ref_pattern = char_props["ref_image"]["pattern"]
            if not isinstance(ref, str) or not ref_regex.match(ref):
                errors.append(f"characters.{char_id}.ref_image: must match {ref_pattern}")
    return errors


def test_storyboard_schema_structure() -> None:
    schema = _load_json(STORYBOARD_SCHEMA_PATH)
    assert schema["$schema"] == DRAFT_2020_12
    assert schema["type"] == "object"
    assert set(schema["required"]) == {"chapter_id", "reading_order", "pages"}

    root_props = schema["properties"]
    assert root_props["content_rating"]["enum"] == ["sfw", "nsfw"]

    page_props = root_props["pages"]["items"]["properties"]
    assert set(page_props["layout"]["enum"]) == {
        "2x2",
        "top_wide_2_bottom",
        "3_rows_action",
        "4_panel_climax",
        "diagonal_action",
        "custom",
    }
    for page_opt in (
        "beat_id",
        "source_ref",
        "scene_id",
        "adaptation_choices",
        "nemu_approval",
        "draft_approval",
        "page_approval",
    ):
        assert page_opt in page_props
    for gate_field in ("nemu_approval", "draft_approval", "page_approval"):
        assert page_props[gate_field]["type"] == ["boolean", "null"]

    panel_schema = page_props["panels"]["items"]
    assert set(panel_schema["required"]) == {"panel_id", "box", "prompt_tags", "characters"}
    panel_props = panel_schema["properties"]
    for panel_opt in (
        "beat_id",
        "source_ref",
        "scene_id",
        "action",
        "state",
        "acting",
        "composition",
        "environment",
        "must_show",
        "face_expected",
        "continuity_from",
        "crop_anchor",
        "anchor_boxes",
        "regions",
    ):
        assert panel_opt in panel_props
    assert panel_props["must_show"]["type"] == "array"
    assert panel_props["face_expected"]["type"] == "boolean"
    assert panel_props["continuity_from"]["type"] == ["string", "null"]
    assert panel_props["anchor_boxes"]["type"] == "array"
    for field, expected in (
        ("state", {"outfit", "pose", "position"}),
        ("acting", {"gaze_target", "eyes", "eyebrows", "mouth", "head", "shoulders", "expression"}),
    ):
        field_schema = panel_props[field]
        assert field_schema["type"] == "object"
        assert field_schema["minProperties"] == 1
        assert field_schema["additionalProperties"] is False
        assert set(field_schema["properties"]) == expected
        assert all(
            prop["type"] == "string" and prop["minLength"] == 1 and prop["pattern"] == r"\S"
            for prop in field_schema["properties"].values()
        )
    anchor_object = panel_props["anchor_boxes"]["items"]["oneOf"][1]["properties"]
    assert anchor_object["purpose"]["enum"] == ["content", "dialogue", "whitespace"]
    assert anchor_object["purpose"]["default"] == "content"
    assert panel_props["content_rating"]["enum"] == ["sfw", "nsfw"]
    assert panel_props["box"]["minItems"] == 4
    assert panel_props["box"]["maxItems"] == 4
    assert panel_props["box"]["items"]["minimum"] == 0.0
    assert panel_props["box"]["items"]["maximum"] == 1.0
    assert panel_props["polygon"]["minItems"] == 3
    assert panel_props["polygon"]["items"]["minItems"] == 2
    assert panel_props["polygon"]["items"]["maxItems"] == 2
    assert panel_props["seed"]["type"] == "integer"
    assert panel_props["negative_tags"]["type"] == "string"

    bubble_schema = panel_props["speech_bubbles"]["items"]
    assert set(bubble_schema["required"]) == {"speaker", "text", "pos"}
    bubble_props = bubble_schema["properties"]
    assert bubble_props["pos"]["enum"] == [
        "top_right",
        "top_left",
        "bottom_right",
        "bottom_left",
        "custom",
    ]
    assert bubble_props["type"]["enum"] == ["speech", "thought", "shout", "narration"]
    for coord in ("x", "y", "tail_x", "tail_y"):
        assert bubble_props[coord]["type"] == "number"
        assert bubble_props[coord]["minimum"] == 0.0
        assert bubble_props[coord]["maximum"] == 1.0

    region_schema = panel_props["regions"]["items"]
    assert set(region_schema["required"]) == {"area", "prompt_tags"}
    region_props = region_schema["properties"]
    assert region_props["area"]["minItems"] == 4
    assert region_props["area"]["maxItems"] == 4
    assert region_props["area"]["items"]["minimum"] == 0.0
    assert region_props["area"]["items"]["maximum"] == 1.0
    assert region_props["characters"]["type"] == "array"
    assert region_props["prompt_tags"]["type"] == "string"
    assert region_props["strength"]["minimum"] == 0.0
    assert region_props["strength"]["maximum"] == 2.0
    assert region_props["strength"]["default"] == 1.0


def test_character_registry_schema_structure() -> None:
    schema = _load_json(REGISTRY_SCHEMA_PATH)
    assert schema["$schema"] == DRAFT_2020_12
    assert schema["type"] == "object"
    assert set(schema["required"]) == {"story_title", "characters"}

    chars_schema = schema["properties"]["characters"]
    assert chars_schema["additionalProperties"] is False
    assert "^[a-z0-9_]+$" in chars_schema["patternProperties"]

    char_obj = chars_schema["patternProperties"]["^[a-z0-9_]+$"]
    assert set(char_obj["required"]) == {"name", "kind", "prompt_tags"}
    char_props = char_obj["properties"]
    assert char_props["kind"]["enum"] == ["anime_tag", "oc"]
    for expected in (
        "danbooru_tag",
        "appearance_tags",
        "default_outfit",
        "ref_image",
        "notes",
    ):
        assert expected in char_props


def test_demo_page_conforms_to_v1_storyboard_schema() -> None:
    schema = _load_json(STORYBOARD_SCHEMA_PATH)
    demo = _load_json(DEMO_PAGE_PATH)
    assert demo["content_rating"] == "sfw"
    errors = validate_storyboard(demo, schema)
    assert errors == [], f"Unexpected validation errors: {errors}"


def test_storyboard_v1_features_and_invalid_cases() -> None:
    schema = _load_json(STORYBOARD_SCHEMA_PATH)
    valid_v1 = {
        "chapter_id": "ch_20",
        "reading_order": "rtl",
        "content_rating": "sfw",
        "pages": [
            {
                "page_number": 1,
                "layout": "diagonal_action",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "content_rating": "nsfw",
                        "box": [0.0, 0.0, 1.0, 0.5],
                        "polygon": [[0.0, 0.0], [1.0, 0.0], [0.85, 0.5], [0.0, 0.4]],
                        "characters": ["hieu_titan_mk2"],
                        "prompt_tags": "monochrome, manga, dynamic slash",
                        "negative_tags": "color, blurry",
                        "seed": 42,
                        "speech_bubbles": [
                            {
                                "speaker": "Hiếu",
                                "text": "Cẩn thận!",
                                "pos": "custom",
                                "type": "thought",
                                "x": 0.25,
                                "y": 0.3,
                                "tail_x": 0.5,
                                "tail_y": 0.65,
                            }
                        ],
                    }
                ],
            }
        ],
    }
    assert validate_storyboard(valid_v1, schema) == []

    bad_payload = {
        "chapter_id": "ch_bad",
        "reading_order": "rtl",
        "content_rating": "r18",
        "pages": [
            {
                "page_number": 1,
                "layout": "invalid_layout",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [-0.1, 0.0, 1.2, 0.5],
                        "polygon": [[0.0, 0.0], [1.5, 0.0]],
                        "characters": ["ok"],
                        "prompt_tags": "manga",
                        "seed": True,
                        "speech_bubbles": [
                            {
                                "speaker": "A",
                                "text": "B",
                                "pos": "center",
                                "type": "whisper",
                                "x": 1.2,
                            }
                        ],
                    }
                ],
            }
        ],
    }
    errors = validate_storyboard(bad_payload, schema)
    assert any("content_rating" in e for e in errors)
    assert any("layout" in e for e in errors)
    assert any(".box" in e for e in errors)
    assert any(".polygon" in e for e in errors)
    assert any(".seed" in e for e in errors)
    assert any(".pos" in e for e in errors)
    assert any(".type" in e for e in errors)
    assert any(".x" in e for e in errors)


def test_storyboard_regions_valid_and_invalid() -> None:
    schema = _load_json(STORYBOARD_SCHEMA_PATH)
    valid_payload = {
        "chapter_id": "ch_regions",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.5],
                        "characters": ["hieu_titan_mk2", "hyuga_hinata"],
                        "prompt_tags": "rooftop standoff",
                        "regions": [
                            {
                                "area": [0.0, 0.0, 0.5, 1.0],
                                "characters": ["hieu_titan_mk2"],
                                "prompt_tags": "1boy, glowing visor",
                                "strength": 1.2,
                            },
                            {
                                "area": [0.5, 0.0, 0.5, 1.0],
                                "prompt_tags": "moonlit sky, rooftop railing",
                            },
                        ],
                    }
                ],
            }
        ],
    }
    assert validate_storyboard(valid_payload, schema) == []

    invalid_payload = {
        "chapter_id": "ch_regions_bad",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.5],
                        "characters": [],
                        "prompt_tags": "rooftop",
                        "regions": [
                            {
                                "area": [0.0, 0.0, 1.5],
                                "characters": [123],
                                "prompt_tags": 42,
                                "strength": 2.5,
                            },
                            {
                                "strength": True,
                            },
                        ],
                    }
                ],
            }
        ],
    }
    errors = validate_storyboard(invalid_payload, schema)
    assert any("regions[0].area" in e for e in errors)
    assert any("regions[0].characters" in e for e in errors)
    assert any("regions[0].prompt_tags" in e for e in errors)
    assert any("regions[0].strength" in e for e in errors)
    assert any("regions[1]: missing required field 'area'" in e for e in errors)
    assert any("regions[1]: missing required field 'prompt_tags'" in e for e in errors)
    assert any("regions[1].strength" in e for e in errors)


def test_character_registry_valid_and_invalid_cases() -> None:
    schema = _load_json(REGISTRY_SCHEMA_PATH)
    sample_registry = {
        "story_title": "Bí Ẩn Làng Lá",
        "characters": {
            "hyuga_hinata": {
                "name": "Hyuga Hinata",
                "kind": "anime_tag",
                "danbooru_tag": "hyuuga_hinata",
                "prompt_tags": "1girl, hyuuga_hinata, lavender_eyes, long_hair",
                "default_outfit": "purple_hoodie, dark_pants",
                "notes": "Canon Naruto character",
            },
            "hieu_titan_mk2": {
                "name": "Hiếu (Titan MK2)",
                "kind": "oc",
                "prompt_tags": "1boy, glowing_visor, tactical_coat",
                "appearance_tags": "short_black_hair, sharp_eyes, cyber_visor",
                "default_outfit": "dark_tactical_trenchcoat",
                "ref_image": ".mangaforge/characters/refs/hieu_titan_mk2.png",
                "notes": "Protagonist OC",
            },
        },
    }
    assert validate_character_registry(sample_registry, schema) == []

    bad_registry = {
        "story_title": "Test",
        "characters": {
            "Invalid-ID": {
                "name": "Bad",
                "kind": "oc",
                "prompt_tags": "1boy",
            },
            "valid_oc": {
                "name": "Bad OC",
                "kind": "lora_only",
                "prompt_tags": "1girl",
                "ref_image": "refs/outside.png",
                "unexpected": "nope",
            },
        },
    }
    errors = validate_character_registry(bad_registry, schema)
    assert any("Invalid-ID" in e for e in errors)
    assert any("valid_oc.kind" in e for e in errors)
    assert any("valid_oc.ref_image" in e for e in errors)
    assert any("unexpected property" in e for e in errors)


def test_t02_structured_intent_fields_valid_and_invalid() -> None:
    """T02: Validate structured page/panel intent fields and reject invalid types."""
    schema = _load_json(STORYBOARD_SCHEMA_PATH)
    valid_payload = {
        "chapter_id": "chuong_1",
        "reading_order": "rtl",
        "content_rating": "sfw",
        "pages": [
            {
                "page_number": 1,
                "layout": "custom",
                "beat_id": "opening_isekai_trigger",
                "source_ref": "chuong_1/D1-D5",
                "scene_id": "room_01",
                "adaptation_choices": ["computer_mouse", "silent_transition_panel"],
                "nemu_approval": True,
                "draft_approval": None,
                "page_approval": False,
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "beat_id": "establish_room",
                        "source_ref": "chuong_1/D1",
                        "scene_id": "room_01",
                        "box": [0.0, 0.0, 1.0, 0.25],
                        "camera": "wide_establishing",
                        "characters": ["ho_anh_hieu"],
                        "action": {
                            "actor": "ho_anh_hieu",
                            "verb": "read",
                            "object": "manga_monitor",
                        },
                        "composition": {
                            "shot": "wide_establishing",
                            "hand_side": "right",
                            "sfx_zone": "top_left",
                        },
                        "environment": {
                            "place": "small_room",
                            "fixed_landmarks": ["desk_edge", "window"],
                            "light": "monitor",
                        },
                        "must_show": ["monitor", "desk_edge"],
                        "face_expected": True,
                        "continuity_from": None,
                        "crop_anchor": [0.5, 0.45],
                        "anchor_boxes": [[0.1, 0.2, 0.3, 0.5]],
                        "prompt_tags": (
                            "monochrome, greyscale, manga, screentone, clean lineart, "
                            "small_room, desk_edge, boy sitting before glowing monitor"
                        ),
                    },
                    {
                        "panel_id": "p01_02",
                        "beat_id": "activate_interface",
                        "source_ref": "chuong_1/D2",
                        "scene_id": "room_01",
                        "box": [0.58, 0.27, 0.42, 0.22],
                        "camera": "close_up",
                        "characters": ["ho_anh_hieu"],
                        "action": {
                            "actor": "ho_anh_hieu",
                            "verb": "click",
                            "object": "computer_mouse",
                        },
                        "composition": {
                            "shot": "hand_closeup",
                            "hand_side": "right",
                            "sfx_zone": "top_left",
                        },
                        "environment": {
                            "place": "small_room",
                            "fixed_landmarks": ["desk_edge"],
                            "light": "monitor",
                        },
                        "must_show": ["finger_pressing_mouse_button", "desk_edge"],
                        "state": {"outfit": "casual shirt", "position": "right of monitor"},
                        "acting": {"gaze_target": "mouse", "mouth": "asymmetric smirk"},
                        "face_expected": False,
                        "continuity_from": "p01_01",
                        "crop_anchor": {"x": 0.6, "y": 0.5},
                        "anchor_boxes": [
                            {"label": "mouse", "box": [0.4, 0.4, 0.3, 0.3], "purpose": "content"}
                        ],
                        "regions": [
                            {
                                "area": [0.0, 0.0, 1.0, 1.0],
                                "characters": ["ho_anh_hieu"],
                                "prompt_tags": "hand pressing computer_mouse, desk_edge",
                                "strength": 1.0,
                            }
                        ],
                        "prompt_tags": (
                            "monochrome, greyscale, manga, screentone, clean lineart, "
                            "small_room, hand_closeup pressing computer_mouse on desk_edge"
                        ),
                    },
                ],
            }
        ],
    }
    assert validate_storyboard(valid_payload, schema) == []

    invalid_payload = {
        "chapter_id": "chuong_1_bad",
        "reading_order": "rtl",
        "pages": [
            {
                "page_number": 1,
                "layout": "custom",
                "beat_id": 101,
                "source_ref": ["D1"],
                "scene_id": False,
                "adaptation_choices": "computer_mouse",
                "nemu_approval": "approved",
                "draft_approval": 1,
                "page_approval": {},
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "beat_id": 202,
                        "source_ref": True,
                        "scene_id": 99,
                        "box": [0.0, 0.0, 1.0, 0.5],
                        "characters": ["ho_anh_hieu"],
                        "action": {"actor": 123, "verb": ["click"], "object": False},
                        "composition": "wide",
                        "environment": {"place": 5, "fixed_landmarks": "desk_edge", "light": 9},
                        "must_show": [42],
                        "face_expected": "no",
                        "continuity_from": 123,
                        "crop_anchor": [1.5, 0.5],
                        "anchor_boxes": [{"label": 7, "box": [0.1, 0.2, 1.5]}],
                        "prompt_tags": "monochrome, manga, room, sitting",
                    }
                ],
            }
        ],
    }
    errors = validate_storyboard(invalid_payload, schema)
    for expected_substr in (
        "pages[0].beat_id",
        "pages[0].source_ref",
        "pages[0].scene_id",
        "pages[0].adaptation_choices",
        "pages[0].nemu_approval",
        "pages[0].draft_approval",
        "pages[0].page_approval",
        "panels[0].beat_id",
        "panels[0].source_ref",
        "panels[0].scene_id",
        "panels[0].action.actor",
        "panels[0].action.verb",
        "panels[0].action.object",
        "panels[0].composition",
        "panels[0].environment.place",
        "panels[0].environment.fixed_landmarks",
        "panels[0].environment.light",
        "panels[0].must_show",
        "panels[0].face_expected",
        "panels[0].continuity_from",
        "panels[0].crop_anchor",
        "panels[0].anchor_boxes[0].box",
        "panels[0].anchor_boxes[0].label",
    ):
        assert any(expected_substr in err for err in errors), (
            f"Missing error for {expected_substr}: {errors}"
        )


def test_t15_rtl_reading_order_and_overlap_detection() -> None:
    """T15: Verify RTL (top-right -> top-left, top -> bottom) vs malformed/overlapping layouts."""
    schema = _load_json(STORYBOARD_SCHEMA_PATH)
    demo = _load_json(DEMO_PAGE_PATH)
    assert validate_reading_order(demo["pages"][0], demo["reading_order"]) == []

    # 5-panel Nemu RTL layout:
    # Row 1: p1 (full)
    # Row 2: p2 (right, hand closeup, face_expected=False), p3 (left, armor)
    # Row 3: p4 (full, portal transition)
    # Row 4: p5 (full, wide arrival)
    rtl_panels: list[dict[str, Any]] = [
        {
            "panel_id": "p01_01",
            "box": [0.0, 0.0, 1.0, 0.22],
            "characters": ["ho_anh_hieu"],
            "face_expected": True,
            "prompt_tags": "monochrome, manga, room, wide establishing",
        },
        {
            "panel_id": "p01_02",
            "box": [0.58, 0.23, 0.42, 0.19],
            "characters": ["ho_anh_hieu"],
            "face_expected": False,
            "prompt_tags": "monochrome, manga, room, hand closeup mouse",
        },
        {
            "panel_id": "p01_03",
            "box": [0.0, 0.23, 0.56, 0.19],
            "characters": ["ho_anh_hieu"],
            "face_expected": True,
            "prompt_tags": "monochrome, manga, room, armor appearing",
        },
        {
            "panel_id": "p01_04",
            "box": [0.0, 0.43, 1.0, 0.21],
            "characters": ["ho_anh_hieu"],
            "face_expected": True,
            "prompt_tags": "monochrome, manga, portal boundary, stepping through",
        },
        {
            "panel_id": "p01_05",
            "box": [0.0, 0.65, 1.0, 0.35],
            "characters": ["ho_anh_hieu"],
            "face_expected": True,
            "prompt_tags": "monochrome, manga, sky ocean orchard, wings open",
        },
    ]
    rtl_page: dict[str, Any] = {
        "page_number": 1,
        "layout": "custom",
        "panels": rtl_panels,
    }
    rtl_5panel_sb: dict[str, Any] = {
        "chapter_id": "chuong_1_nemu",
        "reading_order": "rtl",
        "pages": [rtl_page],
    }
    assert validate_storyboard(rtl_5panel_sb, schema) == []
    assert validate_reading_order(rtl_page, "rtl") == []

    # Swap Row 2 order (left panel before right panel) -> must trigger RTL violation
    swapped_row2: dict[str, Any] = {
        "panels": [
            rtl_panels[0],
            rtl_panels[2],
            rtl_panels[1],
            rtl_panels[3],
            rtl_panels[4],
        ]
    }
    rtl_errors = validate_reading_order(swapped_row2, "rtl")
    assert any("RTL violation" in e for e in rtl_errors)
    # Same left-before-right order IS valid in LTR
    assert validate_reading_order(swapped_row2, "ltr") == []

    # Swap vertical order (bottom panel before top panel) -> must trigger vertical violation
    swapped_vertical: dict[str, Any] = {
        "panels": [
            rtl_panels[4],
            rtl_panels[0],
        ]
    }
    vert_errors = validate_reading_order(swapped_vertical, "rtl")
    assert any("vertical violation" in e for e in vert_errors)

    # Overlapping panels and out-of-bounds panel
    overlapping_page = {
        "panels": [
            {"panel_id": "p01_01", "box": [0.40, 0.0, 0.60, 0.30]},
            {"panel_id": "p01_02", "box": [0.0, 0.0, 0.55, 0.30]},
            {"panel_id": "p01_03", "box": [0.60, 0.40, 0.50, 0.30]},
        ]
    }
    overlap_errors = validate_reading_order(overlapping_page, "rtl")
    assert any("overlapping panel boxes" in e for e in overlap_errors)
    assert any("overflows page bounds" in e for e in overlap_errors)


def test_panel_state_acting_and_anchor_purposes() -> None:
    schema = _load_json(STORYBOARD_SCHEMA_PATH)
    panel = {
        "panel_id": "p01_01",
        "box": [0.0, 0.0, 1.0, 1.0],
        "prompt_tags": "a person in a room reading a book",
        "characters": ["hero"],
        "action": {"actor": "hero", "verb": "reading", "object": "book"},
        "state": {"outfit": "dark coat", "pose": "standing"},
        "acting": {"gaze_target": "book", "mouth": "small smile"},
        "anchor_boxes": [{"label": "face", "box": [0.1, 0.1, 0.2, 0.2]}],
    }

    def payload(value: dict[str, Any]) -> dict[str, Any]:
        return {
            "chapter_id": "test",
            "reading_order": "rtl",
            "pages": [{"page_number": 1, "layout": "custom", "panels": [value]}],
        }

    assert validate_storyboard(payload(panel), schema) == []
    for purpose in ("content", "dialogue", "whitespace"):
        candidate = {
            **panel,
            "anchor_boxes": [{"label": "region", "box": [0.1, 0.1, 0.2, 0.2], "purpose": purpose}],
        }
        assert validate_storyboard(payload(candidate), schema) == []

    invalid_cases = [
        {**panel, "state": {}},
        {**panel, "state": {"mood": "happy"}},
        {**panel, "state": {"outfit": "  "}},
        {**panel, "acting": []},
        {**panel, "acting": {"mouth": ""}},
        {**panel, "acting": {"face": "smile"}},
        {
            **panel,
            "anchor_boxes": [
                {"label": "region", "box": [0.1, 0.1, 0.2, 0.2], "purpose": "caption"}
            ],
        },
    ]
    for candidate in invalid_cases:
        assert validate_storyboard(payload(candidate), schema)
