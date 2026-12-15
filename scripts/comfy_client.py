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
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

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
DEFAULT_NEGATIVE_BASE = (
    "color, colorful, 3d, photorealistic, blurry, lowres, worst quality, bad quality, "
    "bad anatomy, extra limbs, sketch, messy, ink wash, watercolor, dark blob, "
    "watermark, text, signature, multiple views, split screen, panel border, 4koma, comic"
)
DEFAULT_NEGATIVE_PROMPT = DEFAULT_NEGATIVE_BASE
TRANSIENT_HTTP_CODES = frozenset({502, 503, 504})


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


def ensure_manga_style_tags(prompt: str) -> str:
    """Prepend missing monochrome manga style tags and deduplicate tags."""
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
            if kind == "anime_tag":
                groups = [
                    str(entry.get("danbooru_tag", "")),
                    str(entry.get("prompt_tags", "")),
                ]
                if not is_multi_char:
                    groups.append(str(entry.get("appearance_tags", "")))
                expanded = merge_tags(*groups)
            else:
                raw_appearance = str(entry.get("appearance_tags", "")).strip()
                filtered_appearance = ", ".join(
                    tag for tag in _split_tags(raw_appearance) if tag.lower() not in tag_keys
                )
                expanded = merge_tags(
                    str(entry.get("danbooru_tag", "")),
                    str(entry.get("prompt_tags", "")),
                    filtered_appearance,
                )
            expanded_chars.append(expanded if expanded else cid)
        else:
            expanded_chars.append(cid)
    return expanded_chars


def build_panel_prompt(
    panel: dict[str, Any],
    registry: dict[str, Any] | None = None,
    content_rating: str = "sfw",
) -> str:
    """Compile a panel prompt, optionally expanding character IDs from registry.json."""
    effective_rating = str(panel.get("content_rating") or content_rating or "sfw").lower()
    cam = str(panel.get("camera", "")).strip()
    tags = str(panel.get("prompt_tags", "")).strip()

    if registry is None:
        chars = ", ".join(str(c) for c in panel.get("characters", []))
        base = merge_tags(chars, cam, tags)
        if effective_rating == "nsfw":
            return merge_tags(base, "nsfw")
        return base

    panel_chars = [str(raw_id) for raw_id in panel.get("characters", [])]
    expanded_chars = _expand_characters(panel_chars, tags, registry)
    combined = merge_tags(*expanded_chars, cam, tags)
    styled = ensure_manga_style_tags(combined)
    if effective_rating == "nsfw":
        return merge_tags(styled, "nsfw")
    return styled


def build_region_prompt(
    region: dict[str, Any],
    registry: dict[str, Any] | None = None,
) -> str:
    """Compile a region prompt expanding only that region's characters + tags + manga style."""
    region_chars = list(dict.fromkeys(str(raw_id) for raw_id in region.get("characters", [])))
    tags = str(region.get("prompt_tags", "")).strip()
    expanded_chars = _expand_characters(region_chars, tags, registry)
    return ensure_manga_style_tags(merge_tags(*expanded_chars, tags))


def build_negative_prompt(
    panel: dict[str, Any],
    default_negative: str = DEFAULT_NEGATIVE_BASE,
    content_rating: str = "sfw",
) -> str:
    """Build negative prompt from workflow defaults, panel overrides, and content rating."""
    effective_rating = str(panel.get("content_rating") or content_rating or "sfw").lower()
    base_tags = _split_tags(default_negative)
    if effective_rating == "nsfw":
        base_tags = [tag for tag in base_tags if tag.lower() != "nsfw"]
    elif "nsfw" not in {tag.lower() for tag in base_tags}:
        base_tags.append("nsfw")
    panel_neg = str(panel.get("negative_tags", "")).strip()
    return merge_tags(", ".join(base_tags), panel_neg)


def select_primary_oc_ref(
    panel: dict[str, Any],
    registry: dict[str, Any] | None,
    workspace_dir: Path,
) -> Path | None:
    """Return the first OC character's existing ref_image path for this panel (max 1 in v1.0)."""
    if not isinstance(registry, dict):
        return None
    char_map = registry.get("characters", {})
    if not isinstance(char_map, dict):
        return None

    for raw_id in panel.get("characters", []):
        entry = char_map.get(str(raw_id))
        if not isinstance(entry, dict) or entry.get("kind") != "oc":
            continue
        ref_rel = entry.get("ref_image")
        if not isinstance(ref_rel, str) or not ref_rel.strip():
            continue
        ref_path = Path(ref_rel) if Path(ref_rel).is_absolute() else workspace_dir / ref_rel
        if ref_path.is_file():
            return ref_path
    return None


def compute_panel_dimensions(panel: dict[str, Any]) -> tuple[int, int]:
    """Map panel aspect ratio to SDXL-native latent resolution buckets."""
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
                "text": build_region_prompt(reg, registry=registry),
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

    if "7" in wf and isinstance(wf["7"].get("inputs"), dict):
        wf["7"]["inputs"]["positive"] = [current_cond_id, 0]
    else:
        if "12" in wf and isinstance(wf["12"].get("inputs"), dict):
            wf["12"]["inputs"]["positive"] = [current_cond_id, 0]
        if "15" in wf and isinstance(wf["15"].get("inputs"), dict):
            wf["15"]["inputs"]["positive"] = [current_cond_id, 0]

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


def download_output_image(
    server_url: str,
    filename: str,
    subfolder: str,
    image_type: str,
    dest: Path,
) -> Path:
    """Download a rendered image from ComfyUI /view directly to dest."""
    query = urllib.parse.urlencode(
        {"filename": filename, "subfolder": subfolder, "type": image_type}
    )
    req = urllib.request.Request(f"{server_url.rstrip('/')}/view?{query}", method="GET")
    image_bytes = request_with_retry(req)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(image_bytes)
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
) -> list[Path]:
    """Render all panels (or a single filtered panel) of a storyboard via ComfyUI API."""
    sb = json.loads(storyboard_path.read_text(encoding="utf-8"))
    chapter_rating = str(sb.get("content_rating", "sfw")).lower()
    registry = _load_registry(registry_path, workspace_dir)
    resolved_wf_path = resolve_workflow_path(workflow_path)
    wf_template = load_workflow_template(resolved_wf_path)
    wf_neg = str(wf_template.get("3", {}).get("inputs", {}).get("text", ""))
    default_neg = merge_tags(wf_neg, DEFAULT_NEGATIVE_BASE)
    bypass_eps_adapters = (enable_eps_adapters is False) or (
        enable_eps_adapters is None and is_vpred_workflow(wf_template)
    )

    use_facedetailer = True
    if not dry_run:
        check_server_health(server_url)
        if "14" in wf_template and "15" in wf_template:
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

    rendered_paths: list[Path] = []
    matched_any = False

    for page in sb.get("pages", []):
        for panel in page.get("panels", []):
            pid = str(panel["panel_id"])
            if panel_id_filter is not None and pid != panel_id_filter:
                continue
            matched_any = True

            positive_prompt = ensure_manga_style_tags(
                build_panel_prompt(panel, registry=registry, content_rating=chapter_rating)
            )
            negative_prompt = build_negative_prompt(
                panel, default_negative=default_neg, content_rating=chapter_rating
            )
            width, height = compute_panel_dimensions(panel)
            raw_seed = seed_override if seed_override is not None else panel.get("seed")
            seed = int(raw_seed) if raw_seed is not None else deterministic_seed(pid)

            pose_id = str(panel.get("pose_id", "")).strip()
            pose_path = resolve_pose_path(pose_id, workspace_dir)
            oc_ref_path = select_primary_oc_ref(panel, registry, workspace_dir)

            if dry_run:
                pose_label = f"{pose_id}({'FOUND' if pose_path else 'NONE'})"
                oc_label = oc_ref_path.name if oc_ref_path else "NONE"
                print(
                    f"[{pid}] {width}x{height} seed={seed} pose={pose_label} "
                    f"oc_ref={oc_label} | prompt={positive_prompt}"
                )
                continue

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
            if not use_facedetailer:
                bound_wf.pop("14", None)
                bound_wf.pop("15", None)
                if "16" in bound_wf and isinstance(bound_wf["16"].get("inputs"), dict):
                    bound_wf["16"]["inputs"]["images"] = ["13", 0]
            regions = panel.get("regions")
            if isinstance(regions, list) and regions:
                apply_regional_conditioning(bound_wf, regions, registry, width, height)

            queued = queue_prompt(server_url, bound_wf)
            prompt_id = str(queued["prompt_id"])
            history_entry = poll_history(
                server_url,
                prompt_id,
                timeout_s=timeout_s,
                poll_interval=poll_interval,
            )
            img_info = extract_output_image(history_entry, preferred_node_id="16")
            dest = download_output_image(
                server_url,
                filename=img_info["filename"],
                subfolder=img_info["subfolder"],
                image_type=img_info["type"],
                dest=out_dir / f"{pid}.png",
            )
            rendered_paths.append(dest)
            print(f"[{pid}] saved -> {dest}")

    if panel_id_filter is not None and not matched_any:
        raise ValueError(f"Panel {panel_id_filter!r} not found in {storyboard_path}")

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
        default=False,
        help="Keep SDXL-1.0 eps ControlNet and IP-Adapter nodes enabled on V-pred workflows",
    )
    return parser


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
    wf_candidate = (
        args.workflow
        if args.workflow.is_absolute() or not (workspace_dir / args.workflow).is_file()
        else (workspace_dir / args.workflow).resolve()
    )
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
    )


if __name__ == "__main__":
    main()
