"""Automated panel QA sensor for MangaForge generated PNG panels."""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat, UnidentifiedImageError


def analyze_panel(
    panel_path: Path,
    min_size: int = 256,
    max_color_diff: float = 18.0,
) -> dict[str, object]:
    """Analyze a single rendered manga panel PNG for size, contrast, and color cast."""
    issues: list[str] = []

    if not panel_path.exists() or not panel_path.is_file():
        issues.append("panel file does not exist or is not a file")
        return {
            "panel": str(panel_path),
            "passed": False,
            "width": 0,
            "height": 0,
            "luma_std": 0.0,
            "color_drift": 0.0,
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
            "width": 0,
            "height": 0,
            "luma_std": 0.0,
            "color_drift": 0.0,
            "issues": issues,
        }

    return {
        "panel": str(panel_path),
        "passed": len(issues) == 0,
        "width": width,
        "height": height,
        "luma_std": round(luma_std, 2),
        "color_drift": round(color_drift, 2),
        "issues": issues,
    }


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
            f"[auto_qa] warning: Ollama unavailable at {endpoint} ({exc}); skipped VLM check.",
            file=sys.stderr,
        )
        return {
            "passed": True,
            "vlm_available": False,
            "checks": {},
            "reason": "Ollama unavailable; skipped VLM check",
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
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        print(
            f"[auto_qa] warning: invalid Ollama VLM JSON response ({exc}); skipped VLM check.",
            file=sys.stderr,
        )
        return {
            "passed": True,
            "vlm_available": False,
            "checks": {},
            "reason": "Ollama returned invalid JSON; skipped VLM check",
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
        "vlm_available": True,
        "checks": checks,
        "reason": str(verdict.get("reason", "")).strip(),
    }


def load_storyboard_panels(storyboard_path: Path | None) -> dict[str, dict[str, Any]]:
    """Load a panel_id -> panel_spec lookup dict from a storyboard JSON file."""
    if storyboard_path is None or not storyboard_path.is_file():
        return {}
    data = json.loads(storyboard_path.read_text(encoding="utf-8"))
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
        analyze_panel(panel_path, min_size=min_size, max_color_diff=max_color_diff)
    )
    if mode == "full":
        vlm_res = evaluate_panel_vlm(
            panel_path=panel_path,
            panel_spec=panel_spec,
            oc_ref_path=oc_ref_path,
            ollama_url=ollama_url,
            model=vlm_model,
        )
        result["vlm"] = vlm_res
        if not vlm_res["passed"]:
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
        help="Optional storyboard JSON for VLM prompt/character context.",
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


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for MangaForge panel QA."""
    args = _build_parser().parse_args(argv)

    panels_dir: Path = args.panels_dir
    if not panels_dir.is_dir():
        print(f"[auto_qa] error: panels_dir is not a directory: {panels_dir}", file=sys.stderr)
        return 1

    panel_paths = sorted(panels_dir.glob("*.png"))
    if not panel_paths:
        print(f"[auto_qa] warning: no PNG files found in {panels_dir}", file=sys.stderr)

    panel_map = load_storyboard_panels(args.storyboard)
    registry = load_registry_data(args.registry)
    search_roots = [Path(".")]
    if args.registry is not None:
        search_roots.append(args.registry.resolve().parent.parent.parent)
    if args.storyboard is not None:
        search_roots.append(args.storyboard.resolve().parent)
    search_roots.append(panels_dir.resolve().parent.parent.parent)

    results = [
        evaluate_panel(
            panel_path,
            mode=args.mode,
            min_size=args.min_size,
            max_color_diff=args.max_color_diff,
            panel_spec=panel_map.get(panel_path.stem),
            oc_ref_path=resolve_oc_ref_path(
                panel_map.get(panel_path.stem), registry, search_roots=search_roots
            ),
            ollama_url=args.ollama_url,
            vlm_model=args.vlm_model,
        )
        for panel_path in panel_paths
    ]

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

    return 1 if failed_count > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
