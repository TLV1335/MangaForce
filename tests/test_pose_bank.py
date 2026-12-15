from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from PIL import Image

from scripts.generate_pose_bank import (
    ASPECT_DIMS,
    COCO18_KEYPOINTS,
    LIMB_PAIRS,
    OPENPOSE_COLORS,
    generate_pose_bank,
)

ROOT = Path(__file__).resolve().parents[1]
POSE_BANK_DIR = ROOT / "pose_bank"
REQUIRED_KEYS = {
    "pose_id",
    "file",
    "category",
    "subjects",
    "aspect",
    "width",
    "height",
    "description",
}


def test_openpose_coco18_constants() -> None:
    assert len(COCO18_KEYPOINTS) == 18
    assert len(LIMB_PAIRS) == 17
    assert len(OPENPOSE_COLORS) == 18


def test_pose_index_counts_and_schema() -> None:
    index_path = POSE_BANK_DIR / "pose_index.json"
    assert index_path.exists()
    data = json.loads(index_path.read_text(encoding="utf-8"))

    assert data["version"] == "1.0"
    assert data["count"] == 30
    poses = data["poses"]
    assert isinstance(poses, list)
    assert len(poses) == 30

    counts = Counter(p["category"] for p in poses)
    assert counts == {"dialogue": 10, "action": 10, "intimate": 10}

    seen_ids: set[str] = set()
    for entry in poses:
        assert REQUIRED_KEYS.issubset(entry.keys())
        pose_id = entry["pose_id"]
        assert pose_id not in seen_ids
        seen_ids.add(pose_id)
        assert entry["file"] == f"{pose_id}.png"
        assert entry["subjects"] in {1, 2}
        assert entry["aspect"] in ASPECT_DIMS
        assert (entry["width"], entry["height"]) == ASPECT_DIMS[entry["aspect"]]
        assert isinstance(entry["description"], str) and len(entry["description"]) > 10
        if entry["category"] == "intimate":
            assert entry["subjects"] == 2


def test_pose_pngs_exist_dimensions_and_pixels() -> None:
    data = json.loads((POSE_BANK_DIR / "pose_index.json").read_text(encoding="utf-8"))
    for entry in data["poses"]:
        png_path = POSE_BANK_DIR / entry["file"]
        assert png_path.exists(), f"Missing pose PNG: {png_path}"

        with Image.open(png_path) as img:
            assert img.mode == "RGB"
            w, h = img.size
            assert (w, h) == (entry["width"], entry["height"])

            # All 4 corners must be pure black (0, 0, 0).
            for corner in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
                assert img.getpixel(corner) == (0, 0, 0)

            # Image must contain non-black colored skeleton pixels.
            bbox = img.getbbox()
            assert bbox is not None, f"Blank pose image: {png_path}"
            colors = img.getcolors(maxcolors=256)
            # Every rendered skeleton has multiple distinct colors + black background.
            assert colors is None or len(colors) >= 6


def test_generate_pose_bank_deterministic_and_cli_flags(tmp_path: Path) -> None:
    dry_dir = tmp_path / "dry"
    planned = generate_pose_bank(dry_dir, dry_run=True)
    assert len(planned) == 31
    assert not dry_dir.exists()

    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"
    written_a = generate_pose_bank(out_a)
    written_b = generate_pose_bank(out_b)
    assert len(written_a) == 31
    assert len(written_b) == 31

    assert (out_a / "pose_index.json").read_bytes() == (out_b / "pose_index.json").read_bytes()
    for path_a in sorted(out_a.glob("*.png")):
        assert path_a.read_bytes() == (out_b / path_a.name).read_bytes()

    # Without --overwrite, second run skips already-existing files.
    skipped = generate_pose_bank(out_a, overwrite=False)
    assert skipped == []

    # CLI execution with --out-dir and --overwrite succeeds cleanly.
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "generate_pose_bank.py"),
            "--out-dir",
            str(out_a),
            "--overwrite",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Generated 31 artifact(s)" in proc.stdout
