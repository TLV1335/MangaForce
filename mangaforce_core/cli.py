"""Phase-2 CLI: doctor, fake demo batch, and real SwarmUI runs.

Examples:
    python -m mangaforce_core.cli doctor --url http://thang-g6-mf:7801
    python -m mangaforce_core.cli demo --out out/phase2_demo
    python -m mangaforce_core.cli run --url http://thang-g6-mf:7801 \
        --model NoobAI-XL-v1.1 --prompt "1girl, manga panel" --out out/phase2_run
"""

from __future__ import annotations

import argparse
from pathlib import Path

from mangaforce_core.fake_provider import FakeProvider
from mangaforce_core.jobs import Budget, JobEngine, JobStore, build_batch
from mangaforce_core.providers import GenerationRequest, ImageProvider
from mangaforce_core.swarmui import SwarmUIProvider


def _provider(kind: str, url: str | None, timeout: float) -> ImageProvider:
    if kind == "fake":
        return FakeProvider()
    return SwarmUIProvider(base_url=url, timeout=timeout)


def _print_batch(batch_items: list, summary: dict[str, int]) -> None:
    for item in batch_items:
        line = f"{item.item_id}: {item.state.value} attempts={item.attempts}"
        if item.output_path:
            line += f" -> {item.output_path}"
        if item.error:
            line += f" ({item.error})"
        print(line)
    print(f"summary: {summary}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="probe a provider without generating")
    doctor.add_argument("--provider", choices=["swarmui", "fake"], default="swarmui")
    doctor.add_argument("--url", default=None, help="SwarmUI base URL (or env var)")
    doctor.add_argument("--timeout", type=float, default=15.0)

    demo = sub.add_parser("demo", help="run a 4-panel fake batch end to end")
    demo.add_argument("--out", type=Path, default=Path("out/phase2_demo"))

    run = sub.add_parser("run", help="generate panels with a real provider")
    run.add_argument("--provider", choices=["swarmui", "fake"], default="swarmui")
    run.add_argument("--url", default=None)
    run.add_argument("--out", type=Path, default=Path("out/phase2_run"))
    run.add_argument("--model", default="")
    run.add_argument("--prompt", action="append", required=True)
    run.add_argument("--negative-prompt", default="")
    run.add_argument("--seed", type=int, default=-1)
    run.add_argument("--width", type=int, default=832)
    run.add_argument("--height", type=int, default=1216)
    run.add_argument("--steps", type=int, default=28)
    run.add_argument("--cfg", type=float, default=7.0)
    run.add_argument("--sampler", default="")
    run.add_argument("--variants", type=int, default=1)
    run.add_argument("--timeout", type=float, default=300.0)

    args = parser.parse_args(argv)

    if args.command == "doctor":
        report = _provider(args.provider, args.url, args.timeout).doctor()
        print(f"{report.provider}: ok={report.ok} {report.detail}")
        for model in report.models:
            print(f"  model: {model}")
        return 0 if report.ok else 1

    if args.command == "demo":
        requests = [
            GenerationRequest(
                panel_id=f"panel-{index + 1}",
                prompt=f"manga panel {index + 1}, black and white",
                model="fake-model",
                seed=1000 + index,
            )
            for index in range(4)
        ]
        batch = build_batch("phase2-demo", requests, Budget())
        engine = JobEngine(
            FakeProvider(), JobStore(args.out / "jobs.json"), args.out / "assets"
        )
        batch = engine.run(batch)
        _print_batch(batch.items, batch.summary())
        print(f"jobs: {args.out / 'jobs.json'}")
        return 0 if batch.summary()["succeeded"] == len(batch.items) else 1

    requests = [
        GenerationRequest(
            panel_id=f"panel-{index + 1}",
            prompt=prompt,
            negative_prompt=args.negative_prompt,
            model=args.model,
            seed=args.seed,
            width=args.width,
            height=args.height,
            steps=args.steps,
            cfg_scale=args.cfg,
            sampler=args.sampler,
        )
        for index, prompt in enumerate(args.prompt)
    ]
    batch = build_batch("phase2-run", requests, Budget(), variants_per_panel=args.variants)
    engine = JobEngine(
        _provider(args.provider, args.url, args.timeout),
        JobStore(args.out / "jobs.json"),
        args.out / "assets",
    )
    batch = engine.run(batch)
    _print_batch(batch.items, batch.summary())
    print(f"jobs: {args.out / 'jobs.json'}")
    return 0 if batch.summary()["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
