#!/usr/bin/env python3
"""Validate and install MangaForge as a global Antigravity plugin."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
ROOT = PLUGIN_ROOT

DEFAULT_TARGET_DIR = Path("~/.gemini/config/plugins/mangaforge")
REQUIRED_SKILLS: tuple[str, ...] = ("manga-storyboard", "comfyui-kaggle-ops")
REQUIRED_PLUGIN_KEYS: frozenset[str] = frozenset({"name", "description"})
VALID_PLUGIN_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "displayName",
        "version",
        "description",
        "logo",
        "suggestedPrompts",
        "author",
        "homepage",
        "repository",
        "license",
        "keywords",
    }
)
COPY_IGNORE_PATTERNS: tuple[str, ...] = (
    ".git",
    ".venv",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    ".mangaforge",
    "out",
    ".env",
    ".env.*",
    "*.pyc",
)


@dataclass(frozen=True)
class PluginInfo:
    """Validated MangaForge plugin manifest and discovered skill metadata."""

    name: str
    description: str
    skills: tuple[str, ...]


def sync_skills(plugin_root: Path = PLUGIN_ROOT, *, check_only: bool = False) -> list[str]:
    """Ensure .agents/skills/<name>/SKILL.md matches skills/<name>/SKILL.md.

    Returns the list of skill names that were out of sync (and updated when
    ``check_only=False``).
    """
    skills_dir = plugin_root / "skills"
    agents_skills_dir = plugin_root / ".agents" / "skills"
    if not skills_dir.is_dir() or not agents_skills_dir.is_dir():
        return []

    changed: list[str] = []
    for entry in sorted(skills_dir.iterdir()):
        src_md = entry / "SKILL.md"
        if not entry.is_dir() or not src_md.is_file():
            continue
        dst_md = agents_skills_dir / entry.name / "SKILL.md"
        src_text = src_md.read_text(encoding="utf-8")
        dst_text = dst_md.read_text(encoding="utf-8") if dst_md.is_file() else None
        if dst_text != src_text:
            changed.append(entry.name)
            if not check_only:
                dst_md.parent.mkdir(parents=True, exist_ok=True)
                dst_md.write_text(src_text, encoding="utf-8")
    return changed


def validate_plugin_source(plugin_root: Path = PLUGIN_ROOT) -> PluginInfo:
    """Validate plugin.json top-level keys/required fields and required skill files."""
    manifest_path = plugin_root / "plugin.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing plugin manifest: {manifest_path}")

    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"plugin.json must be a JSON object: {manifest_path}")

    unknown_keys = sorted(set(raw.keys()) - VALID_PLUGIN_KEYS)
    if unknown_keys:
        raise ValueError(f"Unsupported top-level key(s) in plugin.json: {unknown_keys}")

    for req_key in sorted(REQUIRED_PLUGIN_KEYS):
        val = raw.get(req_key)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"plugin.json missing required non-empty string field '{req_key}'")

    skills_dir = plugin_root / "skills"
    if not skills_dir.is_dir():
        raise FileNotFoundError(f"Missing skills directory: {skills_dir}")

    for skill_name in REQUIRED_SKILLS:
        skill_md = skills_dir / skill_name / "SKILL.md"
        if not skill_md.is_file():
            raise FileNotFoundError(f"Missing required skill file: {skill_md}")

    drifted_skills = [
        name
        for name in sync_skills(plugin_root, check_only=True)
        if name in REQUIRED_SKILLS
        or (plugin_root / ".agents" / "skills" / name / "SKILL.md").is_file()
    ]
    if drifted_skills:
        raise ValueError(
            f"Out-of-sync SKILL.md between skills/ and .agents/skills/: {drifted_skills}"
        )

    discovered = tuple(
        sorted(
            entry.name
            for entry in skills_dir.iterdir()
            if entry.is_dir() and (entry / "SKILL.md").is_file()
        )
    )
    return PluginInfo(
        name=str(raw["name"]).strip(),
        description=str(raw["description"]).strip(),
        skills=discovered,
    )


def _remove_existing_target(target_dir: Path) -> None:
    if target_dir.is_symlink() or target_dir.is_file():
        target_dir.unlink()
    elif target_dir.is_dir():
        shutil.rmtree(target_dir)


def install_plugin(
    target_dir: Path = DEFAULT_TARGET_DIR,
    mode: str = "symlink",
    force: bool = False,
    dry_run: bool = False,
    plugin_root: Path = PLUGIN_ROOT,
) -> PluginInfo:
    """Install MangaForge into target_dir via symlink or clean directory copy."""
    if mode not in {"symlink", "copy"}:
        raise ValueError(f"Unsupported install mode: {mode!r} (expected 'symlink' or 'copy')")

    source_root = plugin_root.resolve()
    info = validate_plugin_source(source_root)
    resolved_target = target_dir.expanduser()
    if not resolved_target.is_absolute():
        resolved_target = (Path.cwd() / resolved_target).resolve()

    abs_target = Path(os.path.abspath(resolved_target))
    if abs_target == source_root:
        raise ValueError(f"Target directory cannot be the plugin source itself: {abs_target}")
    if mode == "copy" and abs_target.is_relative_to(source_root):
        raise ValueError(f"Copy target cannot be nested inside plugin source: {abs_target}")

    exists = resolved_target.exists() or resolved_target.is_symlink()
    if exists and not force:
        raise FileExistsError(
            f"Target already exists: {resolved_target}. Use --force to replace it."
        )

    if dry_run:
        return info

    resolved_target.parent.mkdir(parents=True, exist_ok=True)
    if exists:
        _remove_existing_target(resolved_target)

    if mode == "symlink":
        resolved_target.symlink_to(source_root, target_is_directory=True)
    else:
        shutil.copytree(
            source_root,
            resolved_target,
            ignore=shutil.ignore_patterns(*COPY_IGNORE_PATTERNS),
        )
        sync_skills(resolved_target, check_only=False)

    return info


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install MangaForge as a global Antigravity plugin."
    )
    parser.add_argument(
        "--target-dir",
        type=Path,
        default=DEFAULT_TARGET_DIR,
        help=f"Plugin installation directory (default: {DEFAULT_TARGET_DIR})",
    )
    parser.add_argument(
        "--mode",
        choices=("symlink", "copy"),
        default="symlink",
        help="Install via symlink (default) or clean directory copy",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing symlink or directory at --target-dir",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate manifest/skills and print planned install without modifying disk",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for installing MangaForge as a global Antigravity plugin."""
    args = _build_parser().parse_args(argv)
    target = args.target_dir.expanduser()
    if not target.is_absolute():
        target = (Path.cwd() / target).resolve()

    try:
        info = install_plugin(
            target_dir=target,
            mode=args.mode,
            force=args.force,
            dry_run=args.dry_run,
        )
    except (FileExistsError, FileNotFoundError, ValueError, OSError) as exc:
        print(f"[install_plugin] Error: {exc}", file=sys.stderr)
        return 1

    skills_list = ", ".join(info.skills) if info.skills else "none"
    if args.dry_run:
        print(f"[install_plugin] Dry run ({args.mode}): would install '{info.name}' -> {target}")
    else:
        print(f"[install_plugin] Installed '{info.name}' ({args.mode}) -> {target}")
    print(f"[install_plugin] Discovered skills ({len(info.skills)}): {skills_list}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
