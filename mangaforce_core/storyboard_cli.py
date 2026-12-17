"""Phase-3 CLI: chapter -> storyboard -> validate -> Gate A -> batch.

Examples:
    python -m mangaforce_core.storyboard_cli create \
        --chapter examples/sample_chapter_01.md \
        --characters examples/sample_character.md \
        --out out/phase3_demo/storyboard.json
    python -m mangaforce_core.storyboard_cli validate --board out/.../storyboard.json
    python -m mangaforce_core.storyboard_cli show --board out/.../storyboard.json
    python -m mangaforce_core.storyboard_cli approve --board out/.../storyboard.json
    python -m mangaforce_core.storyboard_cli prepare --board out/.../storyboard.json \
        --out out/phase3_demo/batch   # fake provider, Gate A enforced
    python -m mangaforce_core.storyboard_cli demo --out out/phase3_demo
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mangaforce_core.fake_provider import FakeProvider
from mangaforce_core.gate import approve, mark_validated, reject, run_fake_batch
from mangaforce_core.heuristic import build_storyboard_heuristic, parse_character_table
from mangaforce_core.llm import OpenAICompatibleLLM, build_storyboard_llm
from mangaforce_core.prompts import (
    DEFAULT_MODEL,
    PromptOptions,
    build_prompt_detailed,
    demo_swordsman,
)
from mangaforce_core.storyboard import GateError, Storyboard, StoryboardStore
from mangaforce_core.validate import validate_storyboard


def _load_characters(path: Path | None) -> tuple:
    if path is None:
        return ()
    return parse_character_table(path.read_text(encoding="utf-8"))


def _summary(board: Storyboard) -> str:
    estimate = board.estimate()
    lines = [
        f"chapter: {board.chapter_id} — {board.title}",
        f"created_by: {board.created_by}  gate: {board.gate_status.value} "
        f"(current={board.gate_is_current})",
        f"scenes={estimate['scenes']} panels={estimate['panels']} "
        f"pages={estimate['pages']} generations={estimate['generations']} "
        f"estimated_gpu={estimate['estimated_gpu_seconds']:.0f}s "
        f"({estimate['estimate_basis']})",
    ]
    if board.llm_usage:
        lines.append(f"llm_usage: {board.llm_usage}")
    for scene in board.scenes:
        lines.append(f"  {scene.id}: {scene.title} ({len(scene.panel_ids)} panels)")
    for panel in board.panels:
        dialogue = "; ".join(
            f"{line.speaker or '?'}: {line.text}" for line in panel.dialogue
        )
        lines.append(
            f"  {panel.id} [{panel.shot}] chars={','.join(panel.characters) or '-'} "
            f"beat={panel.intent.beat[:80]}"
            + (f" | {dialogue[:100]}" if dialogue else "")
        )
    return "\n".join(lines)


def _create(args: argparse.Namespace) -> Storyboard:
    markdown = args.chapter.read_text(encoding="utf-8")
    characters = _load_characters(args.characters)
    if args.llm:
        board = build_storyboard_llm(
            markdown,
            OpenAICompatibleLLM(timeout=args.timeout),
            chapter_id=args.chapter_id,
            characters=characters,
            source_path=str(args.chapter),
        )
    else:
        board = build_storyboard_heuristic(
            markdown,
            chapter_id=args.chapter_id,
            characters=characters,
            source_path=str(args.chapter),
        )
    store = StoryboardStore(args.out)
    store.save(board, expected_revision=-1 if not args.out.exists() else board.revision)
    return board


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="chapter markdown -> storyboard.json")
    create.add_argument("--chapter", type=Path, required=True)
    create.add_argument("--characters", type=Path, default=None)
    create.add_argument("--chapter-id", default="")
    create.add_argument("--out", type=Path, default=Path("out/storyboard.json"))
    create.add_argument("--llm", action="store_true", help="use LLM env config")
    create.add_argument("--timeout", type=float, default=120.0)

    for name, help_text in (
        ("validate", "semantic validation report"),
        ("show", "storyboard + Gate A summary"),
        ("approve", "approve at Gate A (validation must pass)"),
        ("reject", "reject at Gate A"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--board", type=Path, required=True)
        command.add_argument("--note", default="")

    prompt_demo = sub.add_parser(
        "prompt-demo", help="print builder-v2 prompt for the swordsman scene"
    )
    prompt_demo.add_argument("--model", default=DEFAULT_MODEL)
    prompt_demo.add_argument("--prompt-format", default="")
    prompt_demo.add_argument("--pony-score-tags", action="store_true")

    prompts = sub.add_parser(
        "prompts", help="dry-run: print final prompt per panel, no generation"
    )
    prompts.add_argument("--board", type=Path, required=True)
    prompts.add_argument("--model", default=DEFAULT_MODEL)
    prompts.add_argument("--prompt-format", default="")
    prompts.add_argument("--pony-score-tags", action="store_true")

    prepare = sub.add_parser("prepare", help="approved storyboard -> fake batch")
    prepare.add_argument("--board", type=Path, required=True)
    prepare.add_argument("--out", type=Path, default=Path("out/phase3_batch"))
    prepare.add_argument("--variants", type=int, default=1)
    prepare.add_argument(
        "--bypass-gate",
        action="store_true",
        help="explicit test-only bypass; recorded in the gate note",
    )

    demo = sub.add_parser("demo", help="sample chapter end to end, fake provider")
    demo.add_argument("--chapter", type=Path, default=Path("examples/sample_chapter_01.md"))
    demo.add_argument(
        "--characters", type=Path, default=Path("examples/sample_character.md")
    )
    demo.add_argument("--out", type=Path, default=Path("out/phase3_demo"))

    args = parser.parse_args(argv)
    try:
        if args.command == "prompt-demo":
            panel, registry = demo_swordsman()
            built = build_prompt_detailed(
                panel,
                registry,
                PromptOptions(
                    model=args.model,
                    format_override=args.prompt_format,
                    pony_score_tags=args.pony_score_tags,
                ),
            )
            print(f"model: {built.model} family={built.model_family.value} "
                  f"format={built.prompt_format.value}")
            print(f"recipe: {built.recipe.to_dict()}")
            for name, text in built.blocks:
                print(f"[{name}] {text}")
            print(f"prompt: {built.prompt}")
            print(f"negative: {built.negative_prompt}")
            print(f"warnings: {list(built.warnings)}")
            return 0
        if args.command == "prompts":
            board = StoryboardStore(args.board).load()
            registry = {char.id: char for char in board.characters}
            for panel in board.panels:
                built = build_prompt_detailed(
                    panel,
                    registry,
                    PromptOptions(
                        model=args.model,
                        format_override=args.prompt_format,
                        style_profile=board.style_profile,
                        location_block=board.location_blocks.get(
                            panel.location, ""
                        ),
                        pony_score_tags=args.pony_score_tags,
                    ),
                )
                print(f"{panel.id} format={built.prompt_format.value} "
                      f"warnings={list(built.warnings)}")
                print(f"  prompt: {built.prompt}")
                print(f"  negative: {built.negative_prompt}")
            return 0
        if args.command == "create":
            board = _create(args)
            print(_summary(board))
            print(validate_storyboard(board).summary())
            print(f"storyboard: {args.out}")
            return 0
        if args.command == "demo":
            args.out.mkdir(parents=True, exist_ok=True)
            create_args = argparse.Namespace(
                chapter=args.chapter,
                characters=args.characters,
                chapter_id="sample_ch01",
                out=args.out / "storyboard.json",
                llm=False,
                timeout=120.0,
            )
            board = _create(create_args)
            report = validate_storyboard(board)
            print(_summary(board))
            print(report.summary())
            (args.out / "validation.json").write_text(
                json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            store = StoryboardStore(create_args.out)
            board = mark_validated(board, report)
            store.save(board, expected_revision=board.revision)
            board = approve(board, note="demo approval (simulated human Gate A)")
            store.save(board, expected_revision=board.revision)
            print(f"gate: {board.gate_status.value} hash={board.gate_hash[:12]}")
            batch, gate_note = run_fake_batch(board, FakeProvider(), args.out / "batch")
            print(f"batch: {batch.summary()} gate_note={gate_note}")
            print(f"storyboard: {create_args.out}")
            return 0 if batch.summary()["succeeded"] == len(batch.items) else 1

        store = StoryboardStore(args.board)
        board = store.load()
        if args.command == "validate":
            report = validate_storyboard(board)
            print(report.summary())
            if report.ok and board.gate_status.value == "draft":
                board = mark_validated(board, report)
                store.save(board, expected_revision=board.revision)
                print("gate: validated")
            return 0 if report.ok else 1
        if args.command == "show":
            print(_summary(board))
            print(validate_storyboard(board).summary())
            return 0
        if args.command == "approve":
            board = approve(board, note=args.note)
            store.save(board, expected_revision=board.revision)
            print(f"gate: approved hash={board.gate_hash[:12]}")
            return 0
        if args.command == "reject":
            board = reject(board, note=args.note)
            store.save(board, expected_revision=board.revision)
            print("gate: rejected")
            return 0
        if args.command == "prepare":
            batch, gate_note = run_fake_batch(
                board,
                FakeProvider(),
                args.out,
                variants_per_panel=args.variants,
                bypass_gate=args.bypass_gate,
            )
            print(f"batch: {batch.summary()} gate_note={gate_note}")
            print(f"jobs: {args.out / 'jobs.json'}")
            return 0 if batch.summary()["failed"] == 0 else 1
    except GateError as exc:
        print(f"Gate A: {exc}")
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
