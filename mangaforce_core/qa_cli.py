"""Phase-4 CLI: Gate B QA, exception queue, overrides, reroll plan.

Examples:
    python -m mangaforce_core.qa_cli demo --root out/complex_scenes \
        --out out/phase4_demo/qa.json
    python -m mangaforce_core.qa_cli show --qa out/phase4_demo/qa.json
    python -m mangaforce_core.qa_cli exceptions --qa out/phase4_demo/qa.json
    python -m mangaforce_core.qa_cli override --qa out/phase4_demo/qa.json \
        --panel fight --reason "accepted by human" --by human
    python -m mangaforce_core.qa_cli reject --qa out/phase4_demo/qa.json \
        --panel playing --reason "logic errors"
    python -m mangaforce_core.qa_cli reroll-plan --qa out/phase4_demo/qa.json \
        --max-rerolls 2
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mangaforce_core.qa import (
    GateBError,
    QAReport,
    QAStore,
    complex_scene_report,
    require_gate_b,
)


def _print_report(report: QAReport) -> None:
    for record in report.records:
        scores = record.scores
        overall = f"{scores.overall:.1f}" if scores else "-"
        hard = ",".join(fail.value for fail in record.hard_fails) or "-"
        pixel = record.pixel
        pixel_note = (
            f"sat={pixel.mean_saturation:.3f} ink={pixel.ink_fraction:.2f}"
            if pixel
            else "no-pixel"
        )
        print(
            f"{record.panel_id} [{record.variant_id}] seed={record.seed} "
            f"verdict={record.verdict.value} overall={overall} "
            f"source={record.source.value} hard_fails={hard} {pixel_note}"
        )
        if record.notes:
            print(f"  notes: {record.notes}")
        if record.human_decision:
            print(
                f"  human: {record.human_decision} "
                f"reason={record.override_reason!r} by={record.override_by!r}"
            )
    summary = report.summary()
    print(
        f"panels={summary['panels']} passing={summary['passing_panels']} "
        f"exceptions={len(summary['exceptions'])}"
    )


def _print_exceptions(report: QAReport) -> None:
    queue = report.exceptions()
    if not queue:
        print("exception queue: empty")
        return
    print("exception queue (human decision needed):")
    for item in queue:
        print(
            f"  {item['panel_id']}: variants={item['variants_tried']} "
            f"rerolls={item['rerolls']} "
            f"cost={item['cost_generations']} gen/{item['cost_seconds']}s "
            f"hard_fails={','.join(item['hard_fails']) or '-'}"
        )


def _decide(
    report: QAReport, panel_id: str, decision: str, reason: str, by: str
) -> None:
    records = report.for_panel(panel_id)
    if not records:
        raise SystemExit(f"no QA records for panel {panel_id!r}")
    if decision == "override" and not reason.strip():
        raise SystemExit("override requires an explicit --reason")
    latest = max(records, key=lambda r: r.reroll_index)
    latest.human_decision = decision
    latest.override_reason = reason
    latest.override_by = by


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser(
        "demo", help="user verdicts + pixel QA on the 4 complex scenes"
    )
    demo.add_argument("--root", type=Path, default=Path("out/complex_scenes"))
    demo.add_argument("--out", type=Path, default=Path("out/phase4_demo/qa.json"))

    for name, help_text in (
        ("show", "print QA records and summary"),
        ("exceptions", "print the human exception queue"),
        ("reroll-plan", "which panels would reroll, within the cap"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--qa", type=Path, required=True)
        if name == "reroll-plan":
            command.add_argument("--max-rerolls", type=int, default=2)

    for name in ("override", "reject"):
        command = sub.add_parser(name, help=f"human {name} for one panel")
        command.add_argument("--qa", type=Path, required=True)
        command.add_argument("--panel", required=True)
        command.add_argument("--reason", default="")
        command.add_argument("--by", default="human")

    args = parser.parse_args(argv)
    if args.command == "demo":
        board, report, images = complex_scene_report(args.root)
        _print_report(report)
        _print_exceptions(report)
        try:
            require_gate_b(board, report, images)
            print("Gate B: PASS (unexpected for the calibration set)")
            gate_ok = True
        except GateBError as exc:
            print(str(exc))
            gate_ok = False
        passing = [
            panel_id
            for panel_id in images
            if report.selected(panel_id) is not None
        ]
        print(f"Gate B passing panels: {passing}")
        store = QAStore(args.out)
        store.save(report, expected_revision=-1 if not args.out.exists() else 0)
        print(f"qa: {args.out}")
        # Demo succeeds when Gate B blocks exactly the 3 failed scenes.
        return 0 if not gate_ok and passing == ["two_people"] else 1

    store = QAStore(args.qa)
    report = store.load()
    if args.command == "show":
        _print_report(report)
        return 0
    if args.command == "exceptions":
        _print_exceptions(report)
        return 0
    if args.command == "reroll-plan":
        for item in report.exceptions():
            remaining = args.max_rerolls - item["rerolls"]
            action = (
                f"reroll up to {remaining} more time(s) with new seeds"
                if remaining > 0
                else "cap reached: stays in exception queue, no more spend"
            )
            print(f"{item['panel_id']}: {action}")
        return 0
    if args.command in ("override", "reject"):
        _decide(
            report,
            args.panel,
            "override" if args.command == "override" else "rejected",
            args.reason,
            args.by,
        )
        store.save(report, expected_revision=report.revision)
        _print_report(report)
        _print_exceptions(report)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
