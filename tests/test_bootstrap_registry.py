from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.bootstrap_registry import (
    bootstrap_registry,
    main,
    parse_characters_from_markdown,
    slugify_char_id,
)
from tests.test_schemas import REGISTRY_SCHEMA_PATH, validate_character_registry


def _load_registry_schema() -> dict[str, object]:
    data = json.loads(REGISTRY_SCHEMA_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_slugify_char_id_vietnamese_and_unicode() -> None:
    assert slugify_char_id("Đỗ Hoàng Anh") == "do_hoang_anh"
    assert slugify_char_id("Hiếu (Titan MK2)") == "hieu_titan_mk2"
    assert slugify_char_id("đặng thị   hồng") == "dang_thi_hong"
    assert slugify_char_id("???") == "character"

    for sample in ("Đỗ Hoàng Anh", "Hyuga Hinata", "Võ Trần Bảo Ngọc", "Ánh-Dương 02"):
        assert re.fullmatch(r"[a-z0-9_]+", slugify_char_id(sample))


def test_parse_characters_from_table_bullets_and_headings() -> None:
    md_text = """# Hồ sơ nhân vật

| Tên nhân vật | Vai trò & Ngoại hình |
| :--- | :--- |
| **Đỗ Hoàng Anh** | Nam chính, tóc đen ngắn, áo khoác chiến thuật tối màu |
| Hyuga Hinata | Nữ chính (anime Naruto), danbooru: hyuuga_hinata, mắt oải hương |

## Nhân vật phụ

- **Trần Minh Khôi**: Bạn thân, kính cận, áo sơ mi trắng
  - **Ngoại hình**: Cao gầy, tóc nâu rối

### Lệ Băng
Nữ kiếm sĩ lạnh lùng, tóc bạc dài, sẹo nhỏ dưới mắt trái.
- **Trang phục**: Áo choàng xanh đậm
"""
    parsed = parse_characters_from_markdown(md_text)
    names = [item["name"] for item in parsed]

    assert names == ["Đỗ Hoàng Anh", "Hyuga Hinata", "Trần Minh Khôi", "Lệ Băng"]
    assert "Tên nhân vật" not in names
    assert "Ngoại hình" not in names
    assert "Trang phục" not in names
    assert "tóc đen ngắn" in parsed[0]["description"]
    assert "Cao gầy" in parsed[2]["description"]
    assert "Áo choàng xanh đậm" in parsed[3]["description"]


def test_bootstrap_registry_schema_and_classification(tmp_path: Path) -> None:
    char_md = tmp_path / "character.md"
    char_md.write_text(
        """| Character | Description |
| --- | --- |
| **Đỗ Hoàng Anh** | 1boy, short black hair, tactical coat |
| **Hyuga Hinata** | Anime Naruto, danbooru: hyuuga_hinata, lavender_eyes, long_hair |

- **Linh Chi**: 1girl, silver hair, red ribbon
""",
        encoding="utf-8",
    )

    registry = bootstrap_registry(
        workspace_dir=tmp_path,
        story_title="Bí Ẩn Học Viện",
        source_files=[char_md],
    )

    out_file = tmp_path / ".mangaforge" / "characters" / "registry.json"
    assert out_file.is_file()
    written = json.loads(out_file.read_text(encoding="utf-8"))
    assert written == registry

    schema = _load_registry_schema()
    errors = validate_character_registry(written, schema)
    assert errors == [], f"Unexpected schema validation errors: {errors}"

    chars = written["characters"]
    assert set(chars) == {"do_hoang_anh", "hyuga_hinata", "linh_chi"}

    anh = chars["do_hoang_anh"]
    assert anh["kind"] == "oc"
    assert "short black hair" in anh["prompt_tags"]
    assert "short black hair" in anh["appearance_tags"]
    assert anh["notes"] != ""

    hinata = chars["hyuga_hinata"]
    assert hinata["kind"] == "anime_tag"
    assert hinata["danbooru_tag"] == "hyuuga_hinata"
    assert "hyuuga_hinata" in hinata["prompt_tags"]


def test_bootstrap_registry_idempotent_preserves_manual_edits(tmp_path: Path) -> None:
    src1 = tmp_path / "character.md"
    src1.write_text(
        "- **Đỗ Hoàng Anh**: 1boy, black hair\n",
        encoding="utf-8",
    )

    bootstrap_registry(workspace_dir=tmp_path, story_title="Truyện Test", source_files=[src1])

    registry_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    manual_data = json.loads(registry_path.read_text(encoding="utf-8"))
    manual_data["characters"]["do_hoang_anh"]["prompt_tags"] = "1boy, custom_visor, scar"
    manual_data["characters"]["do_hoang_anh"]["ref_image"] = (
        ".mangaforge/characters/refs/do_hoang_anh.png"
    )
    manual_data["characters"]["do_hoang_anh"]["notes"] = "Edited manually"
    registry_path.write_text(
        json.dumps(manual_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    src2 = tmp_path / "ch02.md"
    src2.write_text(
        """- **Đỗ Hoàng Anh**: overwritten attempt
- **Vũ Thảo Vy**: 1girl, long brown hair, school uniform
""",
        encoding="utf-8",
    )

    updated = bootstrap_registry(
        workspace_dir=tmp_path,
        story_title="Ignored New Title",
        source_files=[src1, src2],
    )

    chars = updated["characters"]
    assert isinstance(chars, dict)
    assert updated["story_title"] == "Truyện Test"
    assert chars["do_hoang_anh"]["prompt_tags"] == "1boy, custom_visor, scar"
    assert chars["do_hoang_anh"]["ref_image"] == ".mangaforge/characters/refs/do_hoang_anh.png"
    assert chars["do_hoang_anh"]["notes"] == "Edited manually"
    assert "vu_thao_vy" in chars
    assert chars["vu_thao_vy"]["kind"] == "oc"

    schema = _load_registry_schema()
    assert validate_character_registry(updated, schema) == []


def test_cli_main_autodetects_character_md_and_out_override(tmp_path: Path) -> None:
    workspace = tmp_path / "MyNovel"
    workspace.mkdir()
    (workspace / "character.md").write_text(
        "### Hoàng Minh\n1boy, sharp eyes, dark cloak\n",
        encoding="utf-8",
    )
    custom_out = tmp_path / "custom_registry.json"

    exit_code = main(["--workspace", str(workspace), "--out", str(custom_out)])
    assert exit_code == 0
    assert custom_out.is_file()

    payload = json.loads(custom_out.read_text(encoding="utf-8"))
    assert payload["story_title"] == "MyNovel"
    assert "hoang_minh" in payload["characters"]
    assert validate_character_registry(payload, _load_registry_schema()) == []
