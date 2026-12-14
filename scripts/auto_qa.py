"""Automated panel QA sensor for MangaForge generated PNG panels."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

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


def _check_full_mode_deps() -> None:
    """Warn cleanly when optional v1.1 RTX 4050 identity-QA dependencies are absent."""
    missing = [
        pkg for pkg in ("insightface", "onnxruntime") if importlib.util.find_spec(pkg) is None
    ]
    if missing:
        joined = ", ".join(missing)
        print(
            f"[auto_qa] warning: --mode full requested, but optional v1.1 packages are missing "
            f"({joined}). Hint for RTX 4050 CUDA: `uv add insightface onnxruntime-gpu`. "
            "Continuing with basic QA checks.",
            file=sys.stderr,
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run automated QA checks on MangaForge panel PNGs."
    )
    parser.add_argument("panels_dir", type=Path, help="Directory containing panel PNG files.")
    parser.add_argument(
        "--mode",
        choices=["basic", "full"],
        default="basic",
        help="QA mode ('basic' pixel checks, or 'full' with optional v1.1 identity hook).",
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
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write a JSON QA report.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for MangaForge panel QA."""
    args = _build_parser().parse_args(argv)

    if args.mode == "full":
        _check_full_mode_deps()

    panels_dir: Path = args.panels_dir
    if not panels_dir.is_dir():
        print(f"[auto_qa] error: panels_dir is not a directory: {panels_dir}", file=sys.stderr)
        return 1

    panel_paths = sorted(panels_dir.glob("*.png"))
    if not panel_paths:
        print(f"[auto_qa] warning: no PNG files found in {panels_dir}", file=sys.stderr)

    results = [
        analyze_panel(
            panel_path,
            min_size=args.min_size,
            max_color_diff=args.max_color_diff,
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
