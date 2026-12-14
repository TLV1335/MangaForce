from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.sync_kaggle_dataset import (
    DEFAULT_STACK,
    MAX_BUDGET_GB,
    validate_budget,
    write_dataset_metadata,
)

ROOT = Path(__file__).resolve().parents[1]


def test_default_stack_within_kaggle_budget() -> None:
    within_budget, total_gb = validate_budget(DEFAULT_STACK)
    assert within_budget is True
    assert total_gb == pytest.approx(11.6)
    assert total_gb < MAX_BUDGET_GB
    assert len(DEFAULT_STACK) == 5


def test_budget_validator_rejects_oversized_stack() -> None:
    oversized: list[dict[str, object]] = [
        {"role": "checkpoint", "name": "huge-ckpt", "size_gb": 15.0},
        {"role": "controlnet", "name": "huge-cn", "size_gb": 6.5},
    ]
    within_budget, total_gb = validate_budget(oversized)
    assert within_budget is False
    assert total_gb == pytest.approx(21.5)


def test_write_dataset_metadata_valid_json(tmp_path: Path) -> None:
    staging_dir = tmp_path / "kaggle_dataset"
    out_path = write_dataset_metadata(
        staging_dir=staging_dir,
        owner="TLV1335",
        slug="mangaforge-models-v1",
        title="MangaForge Models v1",
    )
    assert out_path == staging_dir / "dataset-metadata.json"
    assert out_path.exists()

    raw = out_path.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["id"] == "tlv1335/mangaforge-models-v1"
    assert data["title"] == "MangaForge Models v1"
    assert data["licenses"] == [{"name": "CC0-1.0"}]

    for secret_key in ("KAGGLE_KEY", "NGROK_AUTHTOKEN", "HF_TOKEN", "KAGGLE_COMFY_URL"):
        assert secret_key not in raw


def test_cli_dry_run_exits_zero(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "sync_kaggle_dataset.py"),
            "--dry-run",
            "--owner",
            "tlv1335",
            "--staging-dir",
            str(tmp_path / "staging"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "Budget OK" in proc.stdout
    assert "tlv1335/mangaforge-models-v1" in proc.stdout
