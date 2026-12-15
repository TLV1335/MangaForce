#!/usr/bin/env python3
"""Auto-bootstrap .mangaforge/characters/registry.json from markdown profiles or chapters."""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path

_HEADER_WORDS = frozenset(
    {
        "name",
        "character",
        "characters",
        "id",
        "char_id",
        "ten",
        "nhan vat",
        "stt",
        "no",
        "#",
    }
)

_ATTRIBUTE_LABELS = frozenset(
    {
        "vai tro",
        "ngoai hinh",
        "trang phuc",
        "mo ta",
        "ghi chu",
        "tinh cach",
        "tuoi",
        "gioi tinh",
        "ky nang",
        "vu khi",
        "role",
        "appearance",
        "appearance_tags",
        "outfit",
        "default_outfit",
        "description",
        "notes",
        "note",
        "kind",
        "danbooru",
        "danbooru_tag",
        "prompt",
        "prompt_tags",
        "tags",
        "age",
        "gender",
        "personality",
    }
)

_MD_DECORATION_RE = re.compile(r"[`*]+|_{2,}|(?<!\w)_+|_+(?!\w)")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{1,}:?$")
_BULLET_CHAR_RE = re.compile(r"^\s*[-*+]\s+\*\*(.+?)\*\*\s*(?:[:\-–—]\s*(.*))?$")
_ANY_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_HEADING_CHAR_RE = re.compile(r"^#{3,4}\s+(.+?)\s*$")
_ANY_HEADING_RE = re.compile(r"^#{1,6}\s+")
_DANBOORU_HINT_RE = re.compile(r"danbooru(?:_tag)?\s*[:=]\s*([a-z0-9_()-]+)", re.IGNORECASE)
_LABEL_PREFIX_RE = re.compile(
    r"^(?:vai trò|ngoại hình|trang phục|mô tả|ghi chú|tính cách|"
    r"role|appearance|outfit|description|notes?|prompt_tags|tags)\s*:\s*",
    re.IGNORECASE,
)


def _strip_accents_lower(text: str) -> str:
    replaced = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", replaced)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.lower()


def _clean_md_inline(text: str) -> str:
    cleaned = _MD_DECORATION_RE.sub("", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def slugify_char_id(name: str) -> str:
    """Convert a Vietnamese or Unicode character name into a lowercase ^[a-z0-9_]+$ slug."""
    ascii_lower = _strip_accents_lower(name)
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_lower).strip("_")
    return slug or "character"


def _is_table_line(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") or stripped.count("|") >= 2


def _split_table_cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_table_separator(cells: list[str]) -> bool:
    non_empty = [cell for cell in cells if cell]
    if not non_empty:
        return False
    return all(_TABLE_SEP_CELL_RE.fullmatch(cell) for cell in non_empty)


def _is_header_cell(raw_cell: str) -> bool:
    norm = _strip_accents_lower(_clean_md_inline(raw_cell))
    norm = re.sub(r"\s+", " ", norm).strip()
    return norm in _HEADER_WORDS


def _extract_table_character(cells: list[str]) -> dict[str, str] | None:
    if not cells:
        return None
    start_idx = 1 if len(cells) >= 2 and cells[0].isdigit() else 0
    raw_name = cells[start_idx]
    name = _clean_md_inline(raw_name).rstrip(":").strip()
    if not name or _is_header_cell(raw_name):
        return None
    desc_parts = [_clean_md_inline(cell) for cell in cells[start_idx + 1 :]]
    description = ", ".join(part for part in desc_parts if part)
    return {"name": name, "description": description}


def _is_attribute_label(name: str) -> bool:
    norm = _strip_accents_lower(name.rstrip(":")).strip()
    return norm in _ATTRIBUTE_LABELS


def parse_characters_from_markdown(md_text: str) -> list[dict[str, str]]:
    """Extract character names and descriptions from markdown tables, bullets, and ### headers."""
    characters: list[dict[str, str]] = []
    seen_ids: dict[str, int] = {}

    def _add_character(name: str, description: str) -> None:
        clean_name = name.strip()
        if not clean_name:
            return
        char_id = slugify_char_id(clean_name)
        clean_desc = re.sub(r"\s+", " ", description).strip()
        if char_id in seen_ids:
            idx = seen_ids[char_id]
            if not characters[idx]["description"] and clean_desc:
                characters[idx]["description"] = clean_desc
            return
        seen_ids[char_id] = len(characters)
        characters.append({"name": clean_name, "description": clean_desc})

    in_code_fence = False
    in_table = False
    pending_table_row: list[str] | None = None

    active_block_name: str | None = None
    active_block_lines: list[str] = []
    active_is_heading = False

    def _flush_active_block() -> None:
        nonlocal active_block_name, active_block_lines, active_is_heading
        if active_block_name is not None:
            _add_character(active_block_name, "; ".join(active_block_lines))
        active_block_name = None
        active_block_lines = []
        active_is_heading = False

    def _flush_pending_table(is_eof_or_break: bool) -> None:
        nonlocal pending_table_row
        if pending_table_row is None:
            return
        first_cell = pending_table_row[0] if pending_table_row else ""
        if not _is_header_cell(first_cell) and (not is_eof_or_break or "**" in first_cell):
            parsed = _extract_table_character(pending_table_row)
            if parsed is not None:
                _add_character(parsed["name"], parsed["description"])
        pending_table_row = None

    for raw_line in md_text.splitlines():
        stripped = raw_line.strip()

        if stripped.startswith("```"):
            _flush_active_block()
            _flush_pending_table(is_eof_or_break=True)
            in_table = False
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue

        if _is_table_line(raw_line):
            _flush_active_block()
            cells = _split_table_cells(raw_line)
            if _is_table_separator(cells):
                pending_table_row = None
                in_table = True
            elif in_table:
                parsed = _extract_table_character(cells)
                if parsed is not None:
                    _add_character(parsed["name"], parsed["description"])
            else:
                _flush_pending_table(is_eof_or_break=False)
                pending_table_row = cells
            continue

        if pending_table_row is not None or in_table:
            _flush_pending_table(is_eof_or_break=True)
            in_table = False

        heading_match = _HEADING_CHAR_RE.match(stripped)
        if heading_match:
            _flush_active_block()
            heading_name = _clean_md_inline(heading_match.group(1).rstrip("#").strip())
            if heading_name and not _is_header_cell(heading_name):
                active_block_name = heading_name
                active_block_lines = []
                active_is_heading = True
            continue

        if _ANY_HEADING_RE.match(stripped) or re.fullmatch(r"[-*_]{3,}", stripped):
            _flush_active_block()
            continue

        bullet_match = _BULLET_CHAR_RE.match(raw_line)
        if bullet_match:
            indent = len(raw_line) - len(raw_line.lstrip(" \t"))
            label = _clean_md_inline(bullet_match.group(1)).rstrip(":").strip()
            rest = _clean_md_inline(bullet_match.group(2) or "")
            if active_block_name is not None and (indent >= 2 or _is_attribute_label(label)):
                detail = f"{label}: {rest}" if rest else label
                active_block_lines.append(detail)
                continue
            _flush_active_block()
            if label and not _is_attribute_label(label):
                active_block_name = label
                active_block_lines = [rest] if rest else []
                active_is_heading = False
            continue

        if active_block_name is not None:
            if not stripped:
                if not active_is_heading:
                    _flush_active_block()
                continue
            any_bullet = _ANY_BULLET_RE.match(raw_line)
            if any_bullet:
                indent = len(raw_line) - len(raw_line.lstrip(" \t"))
                if active_is_heading or indent >= 2:
                    cleaned_bullet = _clean_md_inline(any_bullet.group(1))
                    if cleaned_bullet:
                        active_block_lines.append(cleaned_bullet)
                    continue
                _flush_active_block()
                continue
            cleaned_line = _clean_md_inline(stripped)
            if cleaned_line:
                active_block_lines.append(cleaned_line)

    _flush_active_block()
    _flush_pending_table(is_eof_or_break=True)
    return characters


def _clean_appearance_tags(description: str) -> str:
    without_danbooru = _DANBOORU_HINT_RE.sub("", description)
    parts: list[str] = []
    seen: set[str] = set()
    for chunk in re.split(r"[,;\n|]+", without_danbooru):
        cleaned = _LABEL_PREFIX_RE.sub("", _clean_md_inline(chunk)).strip(" .:-")
        if not cleaned:
            continue
        lowered = cleaned.lower()
        if lowered in {"anime", "danbooru"} or lowered in seen:
            continue
        seen.add(lowered)
        parts.append(cleaned)
    return ", ".join(parts)


def _build_character_entry(name: str, description: str) -> dict[str, str]:
    combined = f"{name} {description}"
    combined_lower = combined.lower()
    is_anime = "anime" in combined_lower or "danbooru" in combined_lower
    appearance_tags = _clean_appearance_tags(description)
    notes = description.strip()

    if is_anime:
        danbooru_match = _DANBOORU_HINT_RE.search(combined)
        danbooru_tag = danbooru_match.group(1).lower() if danbooru_match else slugify_char_id(name)
        prompt_tags = f"{danbooru_tag}, {appearance_tags}" if appearance_tags else danbooru_tag
        return {
            "name": name,
            "kind": "anime_tag",
            "prompt_tags": prompt_tags,
            "danbooru_tag": danbooru_tag,
            "appearance_tags": appearance_tags,
            "notes": notes,
        }

    prompt_tags = appearance_tags if appearance_tags else "original_character"
    return {
        "name": name,
        "kind": "oc",
        "prompt_tags": prompt_tags,
        "appearance_tags": appearance_tags,
        "notes": notes,
    }


def bootstrap_registry(
    workspace_dir: Path,
    story_title: str,
    source_files: list[Path],
    out_path: Path | None = None,
) -> dict[str, object]:
    """Bootstrap or incrementally update .mangaforge/characters/registry.json from markdown."""
    target_path = (
        out_path
        if out_path is not None
        else workspace_dir / ".mangaforge" / "characters" / "registry.json"
    )

    resolved_title = story_title
    characters: dict[str, dict[str, str]] = {}

    if target_path.is_file():
        existing_raw = json.loads(target_path.read_text(encoding="utf-8"))
        if isinstance(existing_raw, dict):
            existing_title = existing_raw.get("story_title")
            if isinstance(existing_title, str) and existing_title.strip():
                resolved_title = existing_title
            existing_chars = existing_raw.get("characters")
            if isinstance(existing_chars, dict):
                for char_id, entry in existing_chars.items():
                    if isinstance(char_id, str) and isinstance(entry, dict):
                        characters[char_id] = dict(entry)

    for src_path in source_files:
        md_text = src_path.read_text(encoding="utf-8")
        for parsed in parse_characters_from_markdown(md_text):
            char_id = slugify_char_id(parsed["name"])
            if char_id in characters:
                continue
            characters[char_id] = _build_character_entry(parsed["name"], parsed["description"])

    registry: dict[str, object] = {
        "story_title": resolved_title,
        "characters": characters,
    }
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(
        json.dumps(registry, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return registry


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Auto-bootstrap .mangaforge/characters/registry.json from markdown files."
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("."),
        help="Story workspace directory (default: current directory).",
    )
    parser.add_argument(
        "--story-title",
        type=str,
        default=None,
        help="Story title for registry.json (default: workspace folder name).",
    )
    parser.add_argument(
        "--sources",
        type=Path,
        nargs="+",
        default=None,
        help=(
            "One or more markdown files to parse (defaults to <workspace>/character.md if present)."
        ),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output registry path override.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for MangaForge character registry bootstrap."""
    args = _build_parser().parse_args(argv)
    workspace_dir = args.workspace.resolve()
    story_title = args.story_title or workspace_dir.name or "Untitled Story"

    if args.sources is not None:
        source_files = list(args.sources)
    else:
        default_char_md = workspace_dir / "character.md"
        source_files = [default_char_md] if default_char_md.is_file() else []

    out_path: Path | None = args.out
    registry = bootstrap_registry(
        workspace_dir=workspace_dir,
        story_title=story_title,
        source_files=source_files,
        out_path=out_path,
    )
    chars = registry.get("characters", {})
    count = len(chars) if isinstance(chars, dict) else 0
    dest = (
        out_path
        if out_path is not None
        else workspace_dir / ".mangaforge" / "characters" / "registry.json"
    )
    print(f"[bootstrap_registry] wrote {count} character(s) -> {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
