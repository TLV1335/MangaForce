"""Automated panel QA sensor for MangaForge generated PNG panels."""

from __future__ import annotations

import argparse
import base64
import http.client
import importlib
import json
import math
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageStat, UnidentifiedImageError

if TYPE_CHECKING:
    from scripts import pipeline_core
else:
    try:
        from scripts import pipeline_core
    except ImportError:
        import pipeline_core

_face_analyzer: Any = None


def evaluate_oc_identity(
    panel_path: Path,
    ref_path: Path,
    threshold: float = 0.45,
    face_expected: bool = True,
) -> dict[str, Any]:
    """Compare the sole detected panel face to its OC reference using InsightFace.

    InsightFace and its ONNX Runtime provider are optional local dependencies. Missing
    models/providers are reported as unavailable, never as a successful identity check.
    """
    if not face_expected:
        return {
            "available": True,
            "passed": True,
            "status": "not_applicable",
            "similarity": None,
            "reason": "face_expected=False; skipped OC face check",
        }
    global _face_analyzer
    try:
        np = importlib.import_module("numpy")
        if _face_analyzer is None:
            ort = importlib.import_module("onnxruntime")
            if "CUDAExecutionProvider" not in ort.get_available_providers():
                raise RuntimeError("ONNX Runtime CUDAExecutionProvider is unavailable")
            app_module = importlib.import_module("insightface.app")
            analyzer = app_module.FaceAnalysis(providers=["CUDAExecutionProvider"])
            analyzer.prepare(ctx_id=0, det_size=(640, 640))
            _face_analyzer = analyzer

        faces = []
        for path in (panel_path, ref_path):
            with Image.open(path) as image:
                rgb = np.asarray(image.convert("RGB"))
                # InsightFace expects an OpenCV-style BGR array.
                faces.append(_face_analyzer.get(np.ascontiguousarray(rgb[:, :, ::-1])))
        if len(faces[0]) != 1 or len(faces[1]) != 1:
            return {
                "available": True,
                "passed": False,
                "status": "failed",
                "similarity": None,
                "reason": "expected exactly one detectable face in panel and reference",
            }
        first = np.asarray(faces[0][0].normed_embedding)
        second = np.asarray(faces[1][0].normed_embedding)
        score = float(np.dot(first, second))
        if not math.isfinite(score):
            raise ValueError("non-finite face similarity")
        passed = score >= threshold
        return {
            "available": True,
            "passed": passed,
            "status": "passed" if passed else "failed",
            "similarity": score,
            "reason": "",
        }
    except (ImportError, OSError, RuntimeError, ValueError, AttributeError) as exc:
        return {
            "available": False,
            "passed": False,
            "status": "unavailable",
            "similarity": None,
            "reason": str(exc),
        }


def analyze_panel(
    panel_path: Path,
    min_size: int = 256,
    max_color_diff: float = 18.0,
    *,
    panel_spec: dict[str, Any] | None = None,
) -> dict[str, object]:
    """Analyze a single rendered manga panel PNG for size, contrast, exposure, and color cast."""
    issues: list[str] = []

    if not panel_path.exists() or not panel_path.is_file():
        issues.append("panel file does not exist or is not a file")
        return {
            "panel": str(panel_path),
            "passed": False,
            "status": "missing",
            "width": 0,
            "height": 0,
            "luma_std": 0.0,
            "color_drift": 0.0,
            "dark_ratio": 0.0,
            "bright_ratio": 0.0,
            "issues": issues,
        }

    try:
        with Image.open(panel_path) as img:
            img.load()
            width, height = img.size

            if width < min_size or height < min_size:
                issues.append(f"dimensions {width}x{height} below min_size {min_size}")

            luma = img.convert("L")
            luma_std = float(ImageStat.Stat(luma).stddev[0])
            if luma_std < 5.0:
                issues.append(f"luma_std {luma_std:.2f} < 5.0 (blank or corrupted image)")

            hist = luma.histogram()
            total_pixels = sum(hist)
            dark_ratio = (sum(hist[:11]) / total_pixels) if total_pixels > 0 else 0.0
            bright_ratio = (sum(hist[245:]) / total_pixels) if total_pixels > 0 else 0.0
            if dark_ratio >= 0.95:
                issues.append(
                    f"extreme_dark_exposure: dark_ratio {dark_ratio:.3f} >= 0.95 (pixels <= 10)"
                )
            if bright_ratio >= 0.95:
                issues.append(
                    f"extreme_bright_exposure: bright_ratio {bright_ratio:.3f} >= 0.95 "
                    "(pixels >= 245)"
                )

            anchor_results = _analyze_anchor_regions(luma, panel_spec)
            issues.extend(anchor_results["issues"])

            rgb_small = img.convert("RGB").resize((128, 128), Image.Resampling.BILINEAR)
            raw = rgb_small.tobytes()
            pixel_count = len(raw) // 3
            total_diff = sum(
                max(
                    abs(raw[i] - raw[i + 1]),
                    abs(raw[i + 1] - raw[i + 2]),
                    abs(raw[i] - raw[i + 2]),
                )
                for i in range(0, len(raw), 3)
            )
            color_drift = total_diff / pixel_count if pixel_count > 0 else 0.0
            if color_drift > max_color_diff:
                issues.append(
                    f"color_drift {color_drift:.2f} > {max_color_diff:.2f} (strong color cast)"
                )
    except (OSError, UnidentifiedImageError, ValueError) as exc:
        issues.append(f"unreadable image: {exc}")
        return {
            "panel": str(panel_path),
            "passed": False,
            "status": "failed",
            "width": 0,
            "height": 0,
            "luma_std": 0.0,
            "color_drift": 0.0,
            "dark_ratio": 0.0,
            "bright_ratio": 0.0,
            "issues": issues,
        }

    passed = len(issues) == 0
    return {
        "panel": str(panel_path),
        "passed": passed,
        "status": "passed" if passed else "failed",
        "width": width,
        "height": height,
        "luma_std": round(luma_std, 2),
        "color_drift": round(color_drift, 2),
        "dark_ratio": round(dark_ratio, 4),
        "bright_ratio": round(bright_ratio, 4),
        "anchor_regions": anchor_results["regions"],
        "issues": issues,
    }


_ANCHOR_EXEMPT_LABELS = {
    "speech_bubble",
    "dialogue",
    "bubble",
    "whitespace",
    "negative_space",
    "reserved_space",
    "text_reserve",
    "speech_reserve",
}


def _analyze_anchor_regions(luma: Image.Image, panel_spec: dict[str, Any] | None) -> dict[str, Any]:
    """Flag content anchors whose local grayscale contrast is nearly flat."""
    raw_boxes = panel_spec.get("anchor_boxes", []) if isinstance(panel_spec, dict) else []
    issues: list[str] = []
    regions: list[dict[str, Any]] = []
    if not isinstance(raw_boxes, list):
        return {"issues": ["anchor_boxes must be a list"], "regions": regions}

    width, height = luma.size
    for index, item in enumerate(raw_boxes):
        label = item.get("label") if isinstance(item, dict) else None
        label = str(label).strip() if label is not None else f"index {index}"
        purpose = str(item.get("purpose", "")).strip().lower() if isinstance(item, dict) else ""
        normalized_label = label.lower()
        exempt = purpose in {"dialogue", "whitespace"} or (
            purpose != "content" and normalized_label in _ANCHOR_EXEMPT_LABELS
        )
        if exempt:
            continue
        try:
            x, y, w, h = pipeline_core.anchor_box_xywh(item)
            left = math.floor(x * width)
            top = math.floor(y * height)
            right = math.ceil((x + w) * width)
            bottom = math.ceil((y + h) * height)
            region = luma.crop((left, top, right, bottom))
            stddev = float(ImageStat.Stat(region).stddev[0])
        except (TypeError, ValueError, IndexError) as exc:
            issues.append(f"anchor {label}: invalid box ({exc})")
            continue
        region_result = {"label": label, "luma_std": round(stddev, 2)}
        regions.append(region_result)
        if stddev < 5.0:
            issues.append(f"anchor {label}: luma_std {stddev:.2f} < 5.0 (locally blank or flat)")
    return {"issues": issues, "regions": regions}


def _strip_code_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    fence_match = re.match(
        r"^```(?:json)?\s*\n?(.*?)\n?```$",
        cleaned,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


def _coerce_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "pass", "yes", "1"}:
            return True
        if lowered in {"false", "fail", "no", "0"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _build_vlm_prompt(panel_spec: dict[str, Any] | None, has_oc_ref: bool) -> str:
    spec_lines: list[str] = []
    if panel_spec:
        chars = panel_spec.get("characters", [])
        if isinstance(chars, list):
            char_names = ", ".join(str(c) for c in chars) or "none"
            spec_lines.append(f"- Expected characters ({len(chars)}): {char_names}")
        prompt_tags = str(panel_spec.get("prompt_tags", "")).strip()
        if prompt_tags:
            spec_lines.append(f"- Expected prompt_tags: {prompt_tags}")
        camera = str(panel_spec.get("camera", "")).strip()
        if camera:
            spec_lines.append(f"- Expected camera: {camera}")
        must_show = panel_spec.get("must_show")
        if isinstance(must_show, list) and must_show:
            spec_lines.append(f"- Must show (must_show): {', '.join(str(x) for x in must_show)}")
        elif isinstance(must_show, str) and must_show.strip():
            spec_lines.append(f"- Must show (must_show): {must_show.strip()}")
        if "face_expected" in panel_spec and panel_spec.get("face_expected") is not None:
            face_flag = bool(panel_spec["face_expected"])
            spec_lines.append(f"- Face expected (face_expected): {str(face_flag).lower()}")
        regions = panel_spec.get("regions")
        if isinstance(regions, list) and regions:
            region_parts: list[str] = []
            for idx, reg in enumerate(regions, start=1):
                if not isinstance(reg, dict):
                    continue
                area = reg.get("area")
                reg_chars = reg.get("characters", [])
                chars_str = (
                    ", ".join(str(c) for c in reg_chars)
                    if isinstance(reg_chars, list) and reg_chars
                    else "none"
                )
                reg_tags = str(reg.get("prompt_tags", "")).strip()
                region_parts.append(f"#{idx} area={area} chars=[{chars_str}] tags={reg_tags}")
            if region_parts:
                spec_lines.append(f"- Expected regions: {'; '.join(region_parts)}")

    spec_block = "\n".join(spec_lines) if spec_lines else "- No extra panel spec provided."
    oc_clause = (
        '\n  (4) "oc_match_ok": does the main character in image 1 match the OC reference in '
        "image 2?"
        if has_oc_ref
        else ""
    )
    oc_json_field = ' "oc_match_ok": bool,' if has_oc_ref else ""

    return (
        "You are a strict manga panel QA judge. Evaluate image 1 (a black-and-white manga panel).\n"
        f"Panel expectations:\n{spec_block}\n"
        "Check these binary PASS/FAIL criteria:\n"
        '  (1) "character_count_ok": does visible character count match expectations?\n'
        '  (2) "action_anchor_ok": do visible action and anchor objects match prompt_tags?\n'
        '  (3) "visual_clean_ok": is the image free of severe anatomy distortion, large black '
        "blobs, or accidental extra split-panel borders?"
        f"{oc_clause}\n"
        f'Return ONLY JSON: {{"character_count_ok": bool, "action_anchor_ok": bool, '
        f'"visual_clean_ok": bool,{oc_json_field} "reason": "short summary"}}'
    )


def evaluate_panel_vlm(
    panel_path: Path,
    panel_spec: dict[str, Any] | None = None,
    oc_ref_path: Path | None = None,
    ollama_url: str = "http://127.0.0.1:11434",
    model: str = "qwen2.5vl:3b",
    timeout: float = 45.0,
) -> dict[str, Any]:
    """Evaluate a panel PNG via local Ollama VLM chat API with graceful offline fallback."""
    if not panel_path.is_file():
        return {
            "passed": False,
            "status": "missing",
            "vlm_available": False,
            "checks": {},
            "reason": f"panel file not found: {panel_path}",
        }

    panel_b64 = base64.b64encode(panel_path.read_bytes()).decode("ascii")
    images = [panel_b64]
    has_oc_ref = oc_ref_path is not None and oc_ref_path.is_file()
    if oc_ref_path is not None and oc_ref_path.is_file():
        images.append(base64.b64encode(oc_ref_path.read_bytes()).decode("ascii"))

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "messages": [
            {
                "role": "user",
                "content": _build_vlm_prompt(panel_spec, has_oc_ref=has_oc_ref),
                "images": images,
            }
        ],
    }
    endpoint = f"{ollama_url.rstrip('/')}/api/chat"
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_resp = resp.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        print(
            f"[auto_qa] warning: Ollama unavailable at {endpoint} ({exc}); VLM QA unavailable.",
            file=sys.stderr,
        )
        return {
            "passed": False,
            "status": "unavailable",
            "vlm_available": False,
            "checks": {},
            "reason": "Ollama unavailable; VLM check unavailable",
        }

    try:
        resp_data = json.loads(raw_resp)
        raw_content = ""
        if isinstance(resp_data, dict):
            message = resp_data.get("message")
            if isinstance(message, dict):
                raw_content = str(message.get("content", ""))
            elif "response" in resp_data:
                raw_content = str(resp_data.get("response", ""))
        verdict = json.loads(_strip_code_fences(raw_content))
        if not isinstance(verdict, dict):
            raise ValueError("VLM verdict must be a JSON object")
        required_checks = ["character_count_ok", "action_anchor_ok", "visual_clean_ok"]
        if has_oc_ref:
            required_checks.append("oc_match_ok")
        if any(not isinstance(verdict.get(key), bool) for key in required_checks):
            raise ValueError("VLM verdict must include all required boolean checks")
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        print(
            f"[auto_qa] warning: invalid Ollama VLM JSON response ({exc}); VLM QA unavailable.",
            file=sys.stderr,
        )
        return {
            "passed": False,
            "status": "unavailable",
            "vlm_available": False,
            "checks": {},
            "reason": "Ollama returned invalid JSON; VLM check unavailable",
        }

    checks: dict[str, bool] = {
        "character_count_ok": _coerce_bool(verdict.get("character_count_ok"), True),
        "action_anchor_ok": _coerce_bool(verdict.get("action_anchor_ok"), True),
        "visual_clean_ok": _coerce_bool(verdict.get("visual_clean_ok"), True),
    }
    if has_oc_ref or "oc_match_ok" in verdict:
        checks["oc_match_ok"] = _coerce_bool(verdict.get("oc_match_ok"), True)

    passed = bool(
        checks["character_count_ok"]
        and checks["action_anchor_ok"]
        and checks["visual_clean_ok"]
        and (checks.get("oc_match_ok", True) if has_oc_ref else True)
    )
    return {
        "passed": passed,
        "status": "passed" if passed else "failed",
        "vlm_available": True,
        "checks": checks,
        "reason": str(verdict.get("reason", "")).strip(),
    }


def load_storyboard_panels_from_data(data: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Build an ordered panel_id -> panel_spec lookup dict from parsed storyboard data."""
    if not isinstance(data, dict):
        return {}
    panel_map: dict[str, dict[str, Any]] = {}
    for page in data.get("pages", []):
        if not isinstance(page, dict):
            continue
        for panel in page.get("panels", []):
            if isinstance(panel, dict) and panel.get("panel_id"):
                panel_map[str(panel["panel_id"])] = panel
    return panel_map


def load_storyboard_panels(storyboard_path: Path | None) -> dict[str, dict[str, Any]]:
    """Load a panel_id -> panel_spec lookup dict from a storyboard JSON file."""
    if storyboard_path is None or not storyboard_path.is_file():
        return {}
    data = json.loads(storyboard_path.read_text(encoding="utf-8"))
    return load_storyboard_panels_from_data(data if isinstance(data, dict) else None)


def load_registry_data(registry_path: Path | None) -> dict[str, Any] | None:
    """Load character registry JSON when present."""
    if registry_path is None or not registry_path.is_file():
        return None
    data = json.loads(registry_path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def resolve_oc_ref_path(
    panel_spec: dict[str, Any] | None,
    registry: dict[str, Any] | None,
    search_roots: list[Path] | None = None,
) -> Path | None:
    """Return the first existing OC ref_image path for a panel from registry.json."""
    if not isinstance(panel_spec, dict) or not isinstance(registry, dict):
        return None
    char_map = registry.get("characters", {})
    if not isinstance(char_map, dict):
        return None

    roots = search_roots or [Path(".")]
    for raw_id in panel_spec.get("characters", []):
        entry = char_map.get(str(raw_id))
        if not isinstance(entry, dict) or entry.get("kind") != "oc":
            continue
        ref_rel = entry.get("ref_image")
        if not isinstance(ref_rel, str) or not ref_rel.strip():
            continue
        ref_candidate = Path(ref_rel)
        if ref_candidate.is_absolute():
            if ref_candidate.is_file():
                return ref_candidate
            continue
        for root in roots:
            resolved = root / ref_candidate
            if resolved.is_file():
                return resolved
    return None


def evaluate_panel(
    panel_path: Path,
    mode: str = "basic",
    min_size: int = 256,
    max_color_diff: float = 18.0,
    panel_spec: dict[str, Any] | None = None,
    oc_ref_path: Path | None = None,
    ollama_url: str = "http://127.0.0.1:11434",
    vlm_model: str = "qwen2.5vl:3b",
) -> dict[str, Any]:
    """Run basic pixel QA and optional Ollama VLM QA on a single panel PNG."""
    result: dict[str, Any] = dict(
        analyze_panel(
            panel_path,
            min_size=min_size,
            max_color_diff=max_color_diff,
            panel_spec=panel_spec,
        )
    )
    pixel_passed = bool(result["passed"])
    if mode == "full":
        vlm_res = evaluate_panel_vlm(
            panel_path=panel_path,
            panel_spec=panel_spec,
            oc_ref_path=oc_ref_path,
            ollama_url=ollama_url,
            model=vlm_model,
        )
        result["vlm"] = vlm_res
        if not vlm_res.get("vlm_available"):
            result["qa_unavailable"] = True
            result["issues"].append("vlm_unavailable: " + str(vlm_res.get("reason", "")))
            result["passed"] = False
        elif not vlm_res.get("passed"):
            checks = vlm_res.get("checks", {})
            failed_checks = [k for k, ok in checks.items() if not ok]
            reason = str(vlm_res.get("reason", "")).strip()
            msg = f"vlm_fail ({', '.join(failed_checks)})" if failed_checks else "vlm_fail"
            if reason:
                msg = f"{msg}: {reason}"
            issues = result.get("issues")
            if isinstance(issues, list):
                issues.append(msg)
            else:
                result["issues"] = [msg]
            result["passed"] = False

        face_expected = (
            True
            if not isinstance(panel_spec, dict) or panel_spec.get("face_expected") is None
            else bool(panel_spec["face_expected"])
        )
        identity: dict[str, Any] | None = None
        if oc_ref_path is not None:
            if not face_expected:
                result["identity"] = {
                    "available": True,
                    "passed": True,
                    "status": "not_applicable",
                    "similarity": None,
                    "reason": "face_expected=False; skipped OC face check",
                }
            else:
                identity = evaluate_oc_identity(panel_path, oc_ref_path)
                result["identity"] = identity
                if not identity.get("available"):
                    result["qa_unavailable"] = True
                    reason_text = identity.get("reason") or "InsightFace unavailable"
                    result["issues"].append(f"identity_unavailable: {reason_text}")
                if not identity.get("passed"):
                    result["passed"] = False
                    if identity.get("available"):
                        result["issues"].append(
                            f"identity_fail: {identity.get('reason') or identity.get('similarity')}"
                        )

        has_hard_failure = (
            not pixel_passed
            or (bool(vlm_res.get("vlm_available")) and not bool(vlm_res.get("passed")))
            or (
                identity is not None
                and bool(identity.get("available"))
                and not bool(identity.get("passed"))
            )
        )
        if result["passed"]:
            result["status"] = "passed"
        elif result.get("qa_unavailable") and not has_hard_failure:
            result["status"] = "unavailable"
        else:
            result["status"] = "failed"
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run automated QA checks on MangaForge panel PNGs."
    )
    parser.add_argument("panels_dir", type=Path, help="Directory containing panel PNG files.")
    parser.add_argument(
        "--mode",
        choices=["basic", "full"],
        default="basic",
        help="QA mode ('basic' pixel checks, or 'full' with local Ollama VLM judge).",
    )
    parser.add_argument(
        "--min-size",
        type=int,
        default=256,
        help="Minimum allowed width and height in pixels (default: 256).",
    )
    parser.add_argument(
        "--max-color-diff",
        type=float,
        default=18.0,
        help="Maximum allowed mean RGB channel drift for monochrome panels (default: 18.0).",
    )
    parser.add_argument(
        "--storyboard",
        type=Path,
        default=None,
        help="Storyboard JSON for anchor contrast checks (basic/full) and VLM context (full).",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=None,
        help="Optional character registry JSON for OC reference lookup.",
    )
    parser.add_argument(
        "--ollama-url",
        type=str,
        default="http://127.0.0.1:11434",
        help="Ollama base URL for --mode full (default: http://127.0.0.1:11434).",
    )
    parser.add_argument(
        "--vlm-model",
        type=str,
        default="qwen2.5vl:3b",
        help="Ollama VLM model name for --mode full (default: qwen2.5vl:3b).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write a JSON QA report.",
    )
    return parser


def evaluate_panels_dir(
    panels_dir: Path,
    mode: str = "basic",
    min_size: int = 256,
    max_color_diff: float = 18.0,
    storyboard_data: dict[str, Any] | None = None,
    expected_panels: dict[str, dict[str, Any]] | None = None,
    registry: dict[str, Any] | None = None,
    search_roots: list[Path] | None = None,
    ollama_url: str = "http://127.0.0.1:11434",
    vlm_model: str = "qwen2.5vl:3b",
) -> tuple[list[dict[str, Any]], bool]:
    """Evaluate all PNGs in panels_dir and check completeness against expected panels."""
    panel_paths = sorted(panels_dir.glob("*.png"))
    panel_map = (
        expected_panels
        if expected_panels is not None
        else load_storyboard_panels_from_data(storyboard_data)
    )
    roots = search_roots or [Path("."), panels_dir.resolve().parent.parent.parent]

    results: list[dict[str, Any]] = []
    if panel_map:
        expected_paths: set[Path] = set()
        for pid, panel_spec in panel_map.items():
            panel_path = panels_dir / f"{pid}.png"
            if not panel_path.is_file():
                results.append(
                    {
                        "panel": str(panel_path),
                        "panel_id": pid,
                        "status": "missing",
                        "passed": False,
                        "width": 0,
                        "height": 0,
                        "luma_std": 0.0,
                        "color_drift": 0.0,
                        "dark_ratio": 0.0,
                        "bright_ratio": 0.0,
                        "issues": [f"missing expected panel PNG: {panel_path.name}"],
                    }
                )
                continue
            expected_paths.add(panel_path.resolve())
            entry = evaluate_panel(
                panel_path,
                mode=mode,
                min_size=min_size,
                max_color_diff=max_color_diff,
                panel_spec=panel_spec,
                oc_ref_path=resolve_oc_ref_path(panel_spec, registry, search_roots=roots),
                ollama_url=ollama_url,
                vlm_model=vlm_model,
            )
            entry["panel_id"] = pid
            results.append(entry)

        for panel_path in panel_paths:
            if panel_path.resolve() not in expected_paths:
                entry = evaluate_panel(
                    panel_path,
                    mode=mode,
                    min_size=min_size,
                    max_color_diff=max_color_diff,
                    panel_spec=None,
                    oc_ref_path=None,
                    ollama_url=ollama_url,
                    vlm_model=vlm_model,
                )
                entry["panel_id"] = panel_path.stem
                results.append(entry)
    else:
        for panel_path in panel_paths:
            entry = evaluate_panel(
                panel_path,
                mode=mode,
                min_size=min_size,
                max_color_diff=max_color_diff,
                panel_spec=None,
                oc_ref_path=None,
                ollama_url=ollama_url,
                vlm_model=vlm_model,
            )
            entry["panel_id"] = panel_path.stem
            results.append(entry)

    return results, len(panel_paths) == 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for MangaForge panel QA."""
    args = _build_parser().parse_args(argv)

    panels_dir: Path = args.panels_dir
    if not panels_dir.is_dir():
        print(f"[auto_qa] error: panels_dir is not a directory: {panels_dir}", file=sys.stderr)
        return 1

    panel_map = load_storyboard_panels(args.storyboard)
    registry = load_registry_data(args.registry)
    search_roots = [Path(".")]
    if args.registry is not None:
        search_roots.append(args.registry.resolve().parent.parent.parent)
    if args.storyboard is not None:
        search_roots.append(args.storyboard.resolve().parent)
    search_roots.append(panels_dir.resolve().parent.parent.parent)

    results, is_empty_dir = evaluate_panels_dir(
        panels_dir,
        mode=args.mode,
        min_size=args.min_size,
        max_color_diff=args.max_color_diff,
        expected_panels=panel_map,
        registry=registry,
        search_roots=search_roots,
        ollama_url=args.ollama_url,
        vlm_model=args.vlm_model,
    )
    if is_empty_dir:
        print(f"[auto_qa] error: no PNG files found in {panels_dir}", file=sys.stderr)

    passed_count = sum(1 for r in results if r["passed"])
    failed_count = len(results) - passed_count

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mode": args.mode,
            "panels_dir": str(panels_dir),
            "total": len(results),
            "passed": passed_count,
            "failed": failed_count,
            "results": results,
        }
        args.json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(f"[auto_qa] checked={len(results)} passed={passed_count} failed={failed_count}")
    for result in results:
        if not result["passed"]:
            issues_list = result["issues"]
            issues_str = "; ".join(issues_list) if isinstance(issues_list, list) else ""
            print(f"[auto_qa] FAIL {result['panel']}: {issues_str}", file=sys.stderr)

    return 1 if (failed_count > 0 or is_empty_dir) else 0


if __name__ == "__main__":
    raise SystemExit(main())
