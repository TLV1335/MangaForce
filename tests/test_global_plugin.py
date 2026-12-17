from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from scripts import install_plugin, reviewer_server
from scripts.manga_compositor import PAGE_H, PAGE_W

PLUGIN_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_PLUGIN_FILES = (
    "plugin.json",
    "skills/manga-storyboard/SKILL.md",
    "skills/comfyui-kaggle-ops/SKILL.md",
    "pose_bank/pose_index.json",
    "workflows/manga_panel_api.json",
    "workflows/manga_refine_api.json",
    "workflows/oc_ref_api.json",
    "scripts/pipeline_core.py",
)


def _snapshot_tree(root: Path) -> dict[str, int]:
    """Capture relative file paths and mtime_ns under root, excluding VCS/cache dirs."""
    ignored_parts = {".git", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
    snapshot: dict[str, int] = {}
    for path in root.rglob("*"):
        if any(part in ignored_parts for part in path.parts):
            continue
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            snapshot[rel] = path.stat().st_mtime_ns
    return snapshot


def _make_sample_storyboard() -> dict[str, Any]:
    return {
        "chapter_id": "ch01",
        "reading_order": "rtl",
        "content_rating": "sfw",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.5],
                        "camera": "medium_shot",
                        "pose_id": "dialogue_two_facing",
                        "characters": ["linh_oc", "hyuga_hinata"],
                        "prompt_tags": "moonlit courtyard, dramatic shadow",
                        "speech_bubbles": [
                            {
                                "speaker": "Linh",
                                "text": "Chúng ta phải rời khỏi đây ngay!",
                                "pos": "top_right",
                                "type": "speech",
                            }
                        ],
                    }
                ],
            }
        ],
    }


def test_install_plugin_symlink_dry_run_and_force(tmp_path: Path) -> None:
    target_dir = tmp_path / "plugins" / "mangaforge"

    dry_proc = subprocess.run(
        [
            sys.executable,
            str(PLUGIN_ROOT / "scripts" / "install_plugin.py"),
            "--target-dir",
            str(target_dir),
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_proc.returncode == 0, dry_proc.stderr
    assert not target_dir.exists() and not target_dir.is_symlink()
    assert "Dry run" in dry_proc.stdout
    assert "manga-storyboard" in dry_proc.stdout
    assert "comfyui-kaggle-ops" in dry_proc.stdout

    proc = subprocess.run(
        [
            sys.executable,
            str(PLUGIN_ROOT / "scripts" / "install_plugin.py"),
            "--target-dir",
            str(target_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert target_dir.is_symlink()
    assert target_dir.resolve() == PLUGIN_ROOT.resolve()
    assert str(target_dir) in proc.stdout
    assert "manga-storyboard" in proc.stdout
    assert "comfyui-kaggle-ops" in proc.stdout

    for rel in REQUIRED_PLUGIN_FILES:
        assert (target_dir / rel).is_file(), f"Missing installed asset: {rel}"

    conflict_proc = subprocess.run(
        [
            sys.executable,
            str(PLUGIN_ROOT / "scripts" / "install_plugin.py"),
            "--target-dir",
            str(target_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert conflict_proc.returncode != 0

    force_proc = subprocess.run(
        [
            sys.executable,
            str(PLUGIN_ROOT / "scripts" / "install_plugin.py"),
            "--target-dir",
            str(target_dir),
            "--force",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert force_proc.returncode == 0, force_proc.stderr
    assert target_dir.is_symlink()


def test_install_plugin_copy_mode(tmp_path: Path) -> None:
    target_dir = tmp_path / "plugins" / "mangaforge_copy"

    proc = subprocess.run(
        [
            sys.executable,
            str(PLUGIN_ROOT / "scripts" / "install_plugin.py"),
            "--target-dir",
            str(target_dir),
            "--mode",
            "copy",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert target_dir.is_dir()
    assert not target_dir.is_symlink()

    for rel in REQUIRED_PLUGIN_FILES:
        assert (target_dir / rel).is_file(), f"Missing copied asset: {rel}"

    for excluded in (".git", ".venv", "__pycache__", "out"):
        assert not (target_dir / excluded).exists()


def test_validate_plugin_rejects_invalid_keys_and_missing_skill(tmp_path: Path) -> None:
    fake_root = tmp_path / "bad_plugin"
    (fake_root / "skills" / "manga-storyboard").mkdir(parents=True)
    (fake_root / "skills" / "comfyui-kaggle-ops").mkdir(parents=True)
    (fake_root / "skills" / "manga-storyboard" / "SKILL.md").write_text("# sb\n", encoding="utf-8")
    (fake_root / "skills" / "comfyui-kaggle-ops" / "SKILL.md").write_text(
        "# ops\n", encoding="utf-8"
    )

    (fake_root / "plugin.json").write_text(
        json.dumps(
            {
                "name": "bad",
                "description": "Valid description",
                "unsupportedKey": True,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unsupported top-level key"):
        install_plugin.validate_plugin_source(fake_root)

    (fake_root / "plugin.json").write_text(
        json.dumps({"name": "bad"}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="description"):
        install_plugin.validate_plugin_source(fake_root)

    (fake_root / "plugin.json").write_text(
        json.dumps({"name": "ok", "description": "Valid plugin"}),
        encoding="utf-8",
    )
    (fake_root / "skills" / "comfyui-kaggle-ops" / "SKILL.md").unlink()
    with pytest.raises(FileNotFoundError, match="comfyui-kaggle-ops"):
        install_plugin.validate_plugin_source(fake_root)


def test_external_novel_workspace_isolation(tmp_path: Path) -> None:
    installed_plugin = tmp_path / "global_plugins" / "mangaforge"
    install_proc = subprocess.run(
        [
            sys.executable,
            str(PLUGIN_ROOT / "scripts" / "install_plugin.py"),
            "--target-dir",
            str(installed_plugin),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert install_proc.returncode == 0, install_proc.stderr

    external_novel_dir = tmp_path / "my_external_webnovel"
    external_novel_dir.mkdir(parents=True)

    (external_novel_dir / "character.md").write_text(
        (
            "# Characters\n\n"
            "- **Linh OC**: 1girl, silver braid, dark kimono\n"
            "- **Hyuga Hinata**: anime, danbooru: hyuga_hinata, lavender eyes\n"
        ),
        encoding="utf-8",
    )
    sb_path = external_novel_dir / ".mangaforge" / "out" / "ch01" / "storyboard.json"
    sb_path.parent.mkdir(parents=True, exist_ok=True)
    sb_path.write_text(json.dumps(_make_sample_storyboard(), indent=2), encoding="utf-8")

    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    before_plugin_snapshot = _snapshot_tree(PLUGIN_ROOT)

    bootstrap_proc = subprocess.run(
        [
            sys.executable,
            str(installed_plugin / "scripts" / "bootstrap_registry.py"),
            "--workspace",
            ".",
            "--sources",
            "character.md",
        ],
        cwd=external_novel_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bootstrap_proc.returncode == 0, bootstrap_proc.stderr

    registry_path = external_novel_dir / ".mangaforge" / "characters" / "registry.json"
    assert registry_path.is_file()
    registry_data = json.loads(registry_path.read_text(encoding="utf-8"))
    assert "linh_oc" in registry_data["characters"]
    assert "hyuga_hinata" in registry_data["characters"]

    comfy_proc = subprocess.run(
        [
            sys.executable,
            str(installed_plugin / "scripts" / "comfy_client.py"),
            ".mangaforge/out/ch01/storyboard.json",
            "--dry-run",
        ],
        cwd=external_novel_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert comfy_proc.returncode == 0, comfy_proc.stderr
    assert "[p01_01]" in comfy_proc.stdout
    assert "dialogue_two_facing(bypassed)" in comfy_proc.stdout
    assert "FOUND" not in comfy_proc.stdout
    assert "silver braid" in comfy_proc.stdout
    assert "hyuga_hinata" in comfy_proc.stdout

    comp_proc = subprocess.run(
        [
            sys.executable,
            str(installed_plugin / "scripts" / "manga_compositor.py"),
            ".mangaforge/out/ch01/storyboard.json",
            "--panels-dir",
            ".mangaforge/out/ch01/panels",
            "--out-dir",
            ".mangaforge/out/ch01/pages",
            "--mock",
            "--export",
            "pdf,cbz",
        ],
        cwd=external_novel_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert comp_proc.returncode == 0, comp_proc.stderr

    pages_dir = external_novel_dir / ".mangaforge" / "out" / "ch01" / "pages"
    page_png = pages_dir / "page_01.png"
    pdf_file = pages_dir / "ch01.pdf"
    cbz_file = pages_dir / "ch01.cbz"

    assert page_png.is_file()
    with Image.open(page_png) as img:
        assert img.size == (PAGE_W, PAGE_H)

    assert pdf_file.is_file()
    assert pdf_file.read_bytes().startswith(b"%PDF")

    assert cbz_file.is_file()
    with zipfile.ZipFile(cbz_file, "r") as zf:
        assert zf.namelist() == ["page_01.png"]

    mangaforge_root = external_novel_dir / ".mangaforge"
    for generated in external_novel_dir.rglob("*"):
        if generated.is_file() and generated != external_novel_dir / "character.md":
            assert generated.is_relative_to(mangaforge_root), f"Leaked file: {generated}"

    after_plugin_snapshot = _snapshot_tree(PLUGIN_ROOT)
    assert after_plugin_snapshot == before_plugin_snapshot


def test_reviewer_server_uses_plugin_assets_and_external_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    external_novel_dir = tmp_path / "external_story"
    ch_dir = external_novel_dir / ".mangaforge" / "out" / "ch01"
    ch_dir.mkdir(parents=True)
    sb_path = ch_dir / "storyboard.json"
    sb_path.write_text(json.dumps(_make_sample_storyboard(), indent=2), encoding="utf-8")

    monkeypatch.chdir(external_novel_dir)
    server = reviewer_server.create_server(
        storyboard_path=Path(".mangaforge/out/ch01/storyboard.json"),
        panels_dir=Path(".mangaforge/out/ch01/panels"),
        pages_dir=Path(".mangaforge/out/ch01/pages"),
        host="127.0.0.1",
        port=0,
        mock=True,
        workspace_dir=external_novel_dir,
    )
    host, port = server.server_address[:2]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/", timeout=5.0) as html_resp:
            assert html_resp.status == 200
            assert "MangaForge" in html_resp.read().decode("utf-8")
        with urllib.request.urlopen(f"http://{host}:{port}/api/poses", timeout=5.0) as resp:
            poses = json.loads(resp.read().decode("utf-8"))
        assert len(poses["poses"]) == 30
        assert (ch_dir / "pages" / "page_01.png").is_file()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def test_t12_installed_plugin_refine_workflow_and_skill_sync(tmp_path: Path) -> None:
    installed_plugin = tmp_path / "global_plugins" / "mangaforge"
    install_plugin.install_plugin(target_dir=installed_plugin, mode="copy", force=True)

    for skill_name in install_plugin.REQUIRED_SKILLS:
        skill_text = (installed_plugin / "skills" / skill_name / "SKILL.md").read_text(
            encoding="utf-8"
        )
        agent_skill = installed_plugin / ".agents" / "skills" / skill_name / "SKILL.md"
        assert agent_skill.is_file()
        assert agent_skill.read_text(encoding="utf-8") == skill_text

    # Mutate .agents/skills copy in temp copy and verify sync_skills detects and repairs it
    drifted_md = installed_plugin / ".agents" / "skills" / "manga-storyboard" / "SKILL.md"
    drifted_md.write_text("# drifted\n", encoding="utf-8")
    assert install_plugin.sync_skills(installed_plugin, check_only=True) == ["manga-storyboard"]
    with pytest.raises(ValueError, match="Out-of-sync SKILL.md"):
        install_plugin.validate_plugin_source(installed_plugin)
    assert install_plugin.sync_skills(installed_plugin, check_only=False) == ["manga-storyboard"]
    assert install_plugin.sync_skills(installed_plugin, check_only=True) == []

    # External workspace running --refine --dry-run resolves workflows/manga_refine_api.json
    ext_ws = tmp_path / "ext_novel"
    ch_dir = ext_ws / ".mangaforge" / "out" / "ch01"
    ch_dir.mkdir(parents=True)
    sb = _make_sample_storyboard()
    sb["pages"][0]["panels"][0]["prompt_tags"] = (
        "1girl, standing in moonlit courtyard, holding lantern, dramatic shadow"
    )
    sb_path = ch_dir / "storyboard.json"
    sb_path.write_text(json.dumps(sb, indent=2), encoding="utf-8")

    refine_proc = subprocess.run(
        [
            sys.executable,
            str(installed_plugin / "scripts" / "comfy_client.py"),
            ".mangaforge/out/ch01/storyboard.json",
            "--refine",
            "--dry-run",
        ],
        cwd=ext_ws,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert refine_proc.returncode == 0, refine_proc.stderr
    assert "[p01_01] [refine]" in refine_proc.stdout
    assert "pose=dialogue_two_facing(bypassed)" in refine_proc.stdout
