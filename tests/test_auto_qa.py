"""Unit tests for scripts.auto_qa panel analysis."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from scripts.auto_qa import analyze_panel


def test_analyze_panel_passes_clean_monochrome(tmp_path: Path) -> None:
    """A crisp 300x300 black-and-white checkerboard PNG passes all checks."""
    panel = tmp_path / "clean_bw.png"
    img = Image.new("RGB", (300, 300), (255, 255, 255))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (16, 16, 16)
    img.save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is True
    assert result["width"] == 300
    assert result["height"] == 300
    assert result["issues"] == []


def test_analyze_panel_fails_blank_image(tmp_path: Path) -> None:
    """A 300x300 solid white PNG fails due to near-zero luma standard deviation."""
    panel = tmp_path / "blank.png"
    Image.new("RGB", (300, 300), (255, 255, 255)).save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert len(issues) >= 1


def test_analyze_panel_flags_strong_color_cast(tmp_path: Path) -> None:
    """A 300x300 bright red/green patterned PNG fails with a color-related issue."""
    panel = tmp_path / "color_cast.png"
    img = Image.new("RGB", (300, 300), (255, 0, 0))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (0, 255, 0)
    img.save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert "color" in " ".join(str(item) for item in issues).lower()


def test_analyze_panel_missing_file(tmp_path: Path) -> None:
    """A non-existent file returns passed=False without raising."""
    missing = tmp_path / "does_not_exist.png"

    result = analyze_panel(missing)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert len(issues) >= 1
