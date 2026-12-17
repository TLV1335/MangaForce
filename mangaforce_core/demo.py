"""Phase-1 demo: build a sample project and render one readable page.

Usage:
    python -m mangaforce_core.demo [--out DIR] [--repo-root DIR]

Uses pose_bank images from the repo when present, otherwise generates
simple placeholder panels. No GPU, no network.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

from mangaforce_core.models import Anchor, Bubble, Page, Panel, PanelIntent, Project
from mangaforce_core.render import render_page
from mangaforce_core.storage import ProjectStore

_POSE_FILES = (
    "dialogue_closeup_portrait.png",
    "dialogue_two_facing.png",
    "action_jump_kick.png",
    "dialogue_stand_front.png",
)
_DIALOGUE = (
    "Cuối cùng cũng tới nơi rồi!",
    "Đừng chủ quan, phía trước có biến.",
    "Để mình xử lý cho!",
    "Xong rồi. Về thôi.",
)


def _placeholder(path: Path, shade: int, label: str) -> None:
    image = Image.new("RGB", (896, 1152), color=(shade, shade, shade))
    draw = ImageDraw.Draw(image)
    draw.ellipse((248, 220, 648, 620), outline=(40, 40, 40), width=10)
    draw.line((448, 620, 448, 950), fill=(40, 40, 40), width=10)
    draw.text((60, 60), label, fill=(30, 30, 30))
    image.save(path)


def build_demo_project(repo_root: Path, out_dir: Path) -> Project:
    panels: list[Panel] = []
    for index, (pose_file, line) in enumerate(zip(_POSE_FILES, _DIALOGUE, strict=True)):
        pose_path = repo_root / "pose_bank" / pose_file
        if pose_path.exists():
            image_path = str(pose_path.resolve())
        else:
            placeholder = out_dir / f"placeholder_{index}.png"
            _placeholder(placeholder, shade=200 - index * 30, label=f"panel {index + 1}")
            image_path = str(placeholder)
        panels.append(
            Panel(
                id=f"panel-{index + 1}",
                image_path=image_path,
                intent=PanelIntent(
                    beat=f"demo beat {index + 1}",
                    continuity="same scene, demo only",
                    must_show=("main character",),
                    anchor=Anchor(x=0.5, y=0.42),
                ),
                bubbles=(Bubble(text=line, speaker="Hiếu", x=0.5, y=0.15),),
            )
        )
    return Project(
        id="phase1-demo",
        title="MangaForce phase-1 demo",
        pages=(Page(id="page-1", template="grid4", panels=tuple(panels)),),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/phase1_demo"))
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    args = parser.parse_args(argv)

    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    project = build_demo_project(args.repo_root, out_dir)

    store = ProjectStore(out_dir / "project.json")
    expected = store.load().revision if store.path.exists() else -1
    revision = store.save(project, expected_revision=expected)

    page_image = render_page(project, project.pages[0], base_dir=out_dir)
    page_path = out_dir / "page-1.png"
    page_image.save(page_path)
    print(f"project: {store.path} (revision {revision})")
    print(f"page: {page_path} ({page_image.width}x{page_image.height}, mode {page_image.mode})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
