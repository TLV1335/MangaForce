"""Phase-1 core tests. Runnable with both pytest and unittest."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image

from mangaforce_core import (
    Anchor,
    Bubble,
    Page,
    Panel,
    PanelIntent,
    Project,
    ProjectStore,
    RevisionConflict,
    ValidationError,
    render_page,
    slots_for,
)


def _make_image(path: Path, shade: int) -> None:
    image = Image.new("RGB", (800, 1000), color=(shade, shade // 2, 255 - shade))
    image.save(path)


def _make_project(base: Path, template: str = "grid4", count: int = 4) -> Project:
    panels = []
    for index in range(count):
        image_path = base / f"panel_{index}.png"
        _make_image(image_path, shade=60 + index * 40)
        panels.append(
            Panel(
                id=f"p{index + 1}",
                image_path=image_path.name,
                intent=PanelIntent(
                    beat=f"beat {index + 1}",
                    continuity="demo",
                    must_show=("hero",),
                    anchor=Anchor(x=0.5, y=0.4),
                ),
                bubbles=(Bubble(text=f"Thoại số {index + 1} đây nhé!", speaker="Hiếu"),),
            )
        )
    return Project(
        id="demo",
        title="Demo",
        pages=(Page(id="page-1", template=template, panels=tuple(panels)),),
    )


class TestModelsAndStorage(unittest.TestCase):
    def test_roundtrip_preserves_intent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = _make_project(base)
            store = ProjectStore(base / "project.json")
            self.assertEqual(store.save(project, expected_revision=-1), 0)
            loaded = store.load()
            self.assertEqual(loaded.revision, 0)
            self.assertEqual(loaded.pages[0].panels[0].intent.must_show, ("hero",))
            self.assertEqual(loaded.pages[0].panels[0].bubbles[0].speaker, "Hiếu")
            raw = json.loads((base / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(raw["schema_version"], 1)

    def test_cas_conflict_rejects_stale_writer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = ProjectStore(base / "project.json")
            store.save(_make_project(base), expected_revision=-1)
            first = store.load()
            second = store.load()
            first.title = "first writer"
            self.assertEqual(store.save(first, expected_revision=0), 1)
            second.title = "stale writer"
            with self.assertRaises(RevisionConflict):
                store.save(second, expected_revision=0)
            self.assertEqual(store.load().title, "first writer")

    def test_concurrent_writers_one_wins_no_corruption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            store = ProjectStore(base / "project.json")
            store.save(_make_project(base), expected_revision=-1)
            results: list[str] = []

            def writer(name: str) -> None:
                project = store.load()
                project.title = name
                try:
                    store.save(project, expected_revision=0)
                    results.append(f"{name}:ok")
                except RevisionConflict:
                    results.append(f"{name}:conflict")

            threads = [threading.Thread(target=writer, args=(name,)) for name in ("a", "b")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(sorted(r.split(":")[1] for r in results), ["conflict", "ok"])
            loaded = store.load()  # file is still valid JSON, not torn
            self.assertEqual(loaded.revision, 1)
            self.assertIn(loaded.title, ("a", "b"))

    def test_invalid_data_rejected_clearly(self) -> None:
        with self.assertRaises(ValidationError):
            Project.from_dict({"id": "x", "title": "t", "schema_version": 99})
        with self.assertRaises(ValidationError):
            Bubble(text="  ").validate("bubble")
        with self.assertRaises(ValidationError):
            Anchor(x=2.0).validate("panel")


class TestTemplates(unittest.TestCase):
    def test_grid4_rtl_reads_right_column_first(self) -> None:
        slots = slots_for("grid4", "rtl")
        self.assertEqual(slots[0], (0.5, 0.0, 0.5, 0.5))  # top-right first
        self.assertEqual(slots[1], (0.0, 0.0, 0.5, 0.5))
        self.assertEqual(slots_for("grid4", "ltr")[0], (0.0, 0.0, 0.5, 0.5))

    def test_unknown_template_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            slots_for("nope")


class TestRender(unittest.TestCase):
    def test_render_exact_size_grayscale_not_blank(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = _make_project(base)
            image = render_page(project, project.pages[0], base_dir=base)
            self.assertEqual(image.size, (1600, 2260))
            self.assertEqual(image.mode, "L")
            extrema = image.getextrema()
            self.assertLess(extrema[0], 100)  # has dark content
            self.assertEqual(extrema[1], 255)

    def test_render_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = _make_project(base)
            hashes = []
            for _ in range(2):
                buffer = io.BytesIO()
                render_page(project, project.pages[0], base_dir=base).save(buffer, format="PNG")
                hashes.append(hashlib.sha256(buffer.getvalue()).hexdigest())
            self.assertEqual(hashes[0], hashes[1])

    def test_long_bubble_text_wraps_without_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = _make_project(base, template="splash1", count=1)
            long_text = "Đây là một câu thoại rất dài " * 12
            panel = project.pages[0].panels[0]
            project.pages = (
                Page(
                    id="page-1",
                    template="splash1",
                    panels=(
                        Panel(
                            id=panel.id,
                            image_path=panel.image_path,
                            intent=panel.intent,
                            bubbles=(Bubble(text=long_text),),
                        ),
                    ),
                ),
            )
            image = render_page(project, project.pages[0], base_dir=base)
            self.assertEqual(image.size, (1600, 2260))

    def test_wrong_panel_count_and_missing_image_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = _make_project(base, template="grid4", count=3)
            with self.assertRaises(ValidationError):
                render_page(project, project.pages[0], base_dir=base)
            project = _make_project(base)
            panel = project.pages[0].panels[0]
            project.pages = (
                Page(
                    id="page-1",
                    template="splash1",
                    panels=(Panel(id=panel.id, image_path="missing.png"),),
                ),
            )
            with self.assertRaises(ValidationError):
                render_page(project, project.pages[0], base_dir=base)


if __name__ == "__main__":
    unittest.main()
