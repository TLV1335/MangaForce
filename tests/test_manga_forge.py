from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

from scripts.comfy_client import build_panel_prompt
from scripts.hooks.guard_shell import check_command
from scripts.manga_compositor import PAGE_H, PAGE_W, compose_page

ROOT = Path(__file__).resolve().parents[1]


def test_demo_storyboard_boxes_normalized() -> None:
    sb = json.loads((ROOT / "examples" / "demo_page.json").read_text(encoding="utf-8"))
    assert sb["reading_order"] in {"rtl", "ltr"}
    assert len(sb["pages"]) >= 1
    for page in sb["pages"]:
        for panel in page["panels"]:
            box = panel["box"]
            assert len(box) == 4
            assert all(0.0 <= v <= 1.0 for v in box)


def test_build_panel_prompt() -> None:
    panel = {
        "characters": ["hieu_titan_mk2", "hyuga_hinata"],
        "camera": "close_up",
        "prompt_tags": "monochrome, manga, screentone",
    }
    prompt = build_panel_prompt(panel)
    assert "hieu_titan_mk2" in prompt
    assert "close_up" in prompt
    assert "monochrome" in prompt


def test_compose_page_mock_writes_b5_png(tmp_path: Path) -> None:
    sb = json.loads((ROOT / "examples" / "demo_page.json").read_text(encoding="utf-8"))
    out_file = tmp_path / "page_01.png"
    compose_page(sb["pages"][0], tmp_path, out_file, mock=True)
    assert out_file.exists()
    with Image.open(out_file) as img:
        assert img.size == (PAGE_W, PAGE_H)


def test_guard_shell_blocks_destructive_and_allows_safe() -> None:
    assert check_command("rm -rf /") is not None
    assert check_command("git push --force origin main") is not None
    assert check_command("uv run pytest") is None

    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "hooks" / "guard_shell.py")],
        input=json.dumps({"tool_input": {"command": "rm -rf /"}}),
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 2
