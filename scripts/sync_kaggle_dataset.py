#!/usr/bin/env python3
"""Stage and sync MangaForge v1.0 ComfyUI models as a private Kaggle Dataset."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

MAX_BUDGET_GB: float = 20.0

DEFAULT_STACK: list[dict[str, object]] = [
    {
        "role": "checkpoint",
        "name": "Illustrious/NoobAI-XL",
        "target_subdir": "checkpoints",
        "size_gb": 6.5,
    },
    {
        "role": "controlnet",
        "name": "SDXL OpenPose",
        "target_subdir": "controlnet",
        "size_gb": 2.5,
    },
    {
        "role": "ipadapter",
        "name": "IP-Adapter Plus Face SDXL",
        "target_subdir": "ipadapter",
        "size_gb": 1.5,
    },
    {
        "role": "clip_vision",
        "name": "CLIP-ViT-H",
        "target_subdir": "clip_vision",
        "size_gb": 1.0,
    },
    {
        "role": "facedetailer",
        "name": "face_yolov8m.pt",
        "target_subdir": "ultralytics/bbox",
        "size_gb": 0.1,
    },
]


def validate_budget(
    models: list[dict[str, object]], max_gb: float = MAX_BUDGET_GB
) -> tuple[bool, float]:
    """Return (within_budget, total_gb) for a list of model artifact specs."""
    total_gb = 0.0
    for model in models:
        raw_size = model.get("size_gb", 0.0)
        if isinstance(raw_size, bool) or not isinstance(raw_size, int | float | str):
            raise TypeError(f"Invalid size_gb value: {raw_size!r}")
        total_gb += float(raw_size)
    rounded_total = round(total_gb, 4)
    return rounded_total <= max_gb, rounded_total


def build_dataset_metadata(owner: str, slug: str, title: str) -> dict[str, object]:
    """Build a Kaggle dataset-metadata.json dictionary."""
    clean_owner = owner.strip()
    clean_slug = slug.strip()
    if not clean_owner or not clean_slug:
        raise ValueError("Both 'owner' and 'slug' must be non-empty.")
    return {
        "title": title,
        "id": f"{clean_owner.lower()}/{clean_slug}",
        "licenses": [{"name": "CC0-1.0"}],
    }


def write_dataset_metadata(staging_dir: Path, owner: str, slug: str, title: str) -> Path:
    """Create staging_dir if needed and write dataset-metadata.json inside it."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    metadata = build_dataset_metadata(owner=owner, slug=slug, title=title)
    metadata_path = staging_dir / "dataset-metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata_path


def push_dataset(staging_dir: Path, dataset_id: str) -> None:
    """Create a new Kaggle dataset or upload a new version if it already exists."""
    status = subprocess.run(
        ["kaggle", "datasets", "status", dataset_id],
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode == 0:
        cmd = ["kaggle", "datasets", "version", "-p", str(staging_dir), "-m", "Update models"]
    else:
        cmd = ["kaggle", "datasets", "create", "-p", str(staging_dir)]
    subprocess.run(cmd, check=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for Kaggle dataset staging and sync."""
    parser = argparse.ArgumentParser(
        description="Validate MangaForge model stack budget and sync Kaggle Dataset metadata."
    )
    parser.add_argument(
        "--staging-dir",
        type=Path,
        default=Path(".mangaforge/kaggle_dataset"),
        help="Local staging directory for models and dataset-metadata.json",
    )
    parser.add_argument(
        "--owner",
        default=os.environ.get("KAGGLE_USERNAME", ""),
        help="Kaggle username (defaults to KAGGLE_USERNAME env var)",
    )
    parser.add_argument(
        "--slug",
        default="mangaforge-models-v1",
        help="Kaggle dataset slug",
    )
    parser.add_argument(
        "--title",
        default="MangaForge Models v1",
        help="Kaggle dataset display title",
    )
    parser.add_argument(
        "--init-metadata",
        action="store_true",
        help="Write dataset-metadata.json in --staging-dir",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="Create or update the dataset via the kaggle CLI",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate budget and print planned actions without writing or pushing",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for Kaggle model dataset synchronization."""
    args = parse_args(argv)
    within_budget, total_gb = validate_budget(DEFAULT_STACK)
    if not within_budget:
        print(
            f"ERROR: Model stack ({total_gb:.2f} GB) exceeds "
            f"MAX_BUDGET_GB ({MAX_BUDGET_GB:.2f} GB).",
            file=sys.stderr,
        )
        return 1

    print(
        f"Budget OK: {total_gb:.2f} GB / {MAX_BUDGET_GB:.2f} GB across {len(DEFAULT_STACK)} models."
    )

    if args.dry_run:
        if args.owner.strip():
            preview = build_dataset_metadata(owner=args.owner, slug=args.slug, title=args.title)
            print(f"[dry-run] metadata={json.dumps(preview)}")
        else:
            print("[dry-run] no --owner or KAGGLE_USERNAME provided; skipping metadata preview.")
        if args.init_metadata:
            print(f"[dry-run] would write {args.staging_dir / 'dataset-metadata.json'}")
        if args.push:
            print(f"[dry-run] would sync {args.staging_dir} via kaggle datasets create/version")
        return 0

    if (args.init_metadata or args.push) and not args.owner.strip():
        print(
            "ERROR: --owner or KAGGLE_USERNAME is required for --init-metadata or --push.",
            file=sys.stderr,
        )
        return 1

    if args.init_metadata:
        written = write_dataset_metadata(
            staging_dir=args.staging_dir,
            owner=args.owner,
            slug=args.slug,
            title=args.title,
        )
        print(f"Wrote {written}")

    if args.push:
        metadata_file = args.staging_dir / "dataset-metadata.json"
        if not metadata_file.exists():
            write_dataset_metadata(
                staging_dir=args.staging_dir,
                owner=args.owner,
                slug=args.slug,
                title=args.title,
            )
        dataset_id = str(
            build_dataset_metadata(owner=args.owner, slug=args.slug, title=args.title)["id"]
        )
        push_dataset(staging_dir=args.staging_dir, dataset_id=dataset_id)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
