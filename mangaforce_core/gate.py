"""Gate A workflow (phase 3): draft -> validated -> approved/rejected.

Approval is bound to the storyboard content hash. Editing the storyboard
after approval makes the gate stale and generation is refused until a
human re-validates and re-approves. There is no default bypass; the only
escape hatch is an explicit ``bypass_gate=True`` that is recorded in the
returned report (and must be recorded in provenance by callers).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from mangaforce_core.jobs import Budget, JobBatch, JobEngine, JobStore, build_batch
from mangaforce_core.prompts import (
    DEFAULT_MODEL,
    PromptOptions,
    build_prompt_detailed,
    recipe_for_model,
)
from mangaforce_core.providers import GenerationRequest, ImageProvider
from mangaforce_core.storyboard import GateError, GateStatus, Storyboard, StoryboardStore
from mangaforce_core.validate import ValidationReport, validate_storyboard


def mark_validated(board: Storyboard, report: ValidationReport) -> Storyboard:
    if not report.ok:
        raise GateError(
            f"cannot mark validated: {len(report.errors)} hard error(s) remain"
        )
    return replace(
        board,
        gate_status=GateStatus.VALIDATED,
        gate_hash=board.content_hash(),
        gate_note="semantic validation passed",
    )


def approve(board: Storyboard, note: str = "") -> Storyboard:
    report = validate_storyboard(board)
    if not report.ok:
        raise GateError(
            "Gate A approval refused: storyboard has hard validation errors:\n"
            + report.summary()
        )
    return replace(
        board,
        gate_status=GateStatus.APPROVED,
        gate_hash=board.content_hash(),
        gate_note=note or "approved at Gate A",
    )


def reject(board: Storyboard, note: str = "") -> Storyboard:
    return replace(
        board,
        gate_status=GateStatus.REJECTED,
        gate_hash=board.content_hash(),
        gate_note=note or "rejected at Gate A",
    )


def require_gate_a(board: Storyboard, bypass_gate: bool = False) -> str:
    """Return a gate note for provenance, or raise GateError."""
    if bypass_gate:
        return "GATE_A_BYPASSED_EXPLICITLY"
    if board.gate_status is not GateStatus.APPROVED:
        raise GateError(
            f"Gate A not approved (status={board.gate_status.value}); "
            "validate and approve the storyboard before generating images"
        )
    if not board.gate_is_current:
        raise GateError(
            "storyboard changed after Gate A approval (hash mismatch); "
            "re-validate and re-approve before generating images"
        )
    report = validate_storyboard(board)
    if not report.ok:
        raise GateError("storyboard no longer passes validation:\n" + report.summary())
    return f"gate_a_approved:{board.gate_hash[:12]}"


def prepare_requests(
    board: Storyboard,
    model: str = DEFAULT_MODEL,
    width: int | None = None,
    height: int | None = None,
    steps: int | None = None,
    cfg_scale: float | None = None,
    bypass_gate: bool = False,
    prompt_options: PromptOptions | None = None,
) -> tuple[list[GenerationRequest], str]:
    """Turn an approved storyboard into phase-2 generation requests.

    Prompts are rebuilt with builder v2 so provenance carries the final
    prompt, injected blocks and model recipe. A hand-edited panel prompt
    that differs from the built one wins and is flagged in prompt_meta.
    Size/steps/CFG default to the model-family recipe (Eps baseline
    832x1216/28/CFG5); explicit arguments override the recipe.
    """
    gate_note = require_gate_a(board, bypass_gate=bypass_gate)
    recipe = recipe_for_model(model)
    opts = prompt_options or PromptOptions(model=model)
    if opts.model != model:
        from dataclasses import replace as _replace

        opts = _replace(opts, model=model)
    registry = {char.id: char for char in board.characters}
    requests = []
    for panel in board.panels:
        panel_opts = PromptOptions(
            model=model,
            format_override=opts.format_override,
            base_tags=opts.base_tags,
            style_profile=opts.style_profile or board.style_profile,
            location_block=(
                opts.location_block
                or board.location_blocks.get(panel.location, "")
            ),
            composition=opts.composition,
            negative_extra=opts.negative_extra,
            pony_score_tags=opts.pony_score_tags,
        )
        built = build_prompt_detailed(panel, registry, panel_opts)
        meta = built.to_dict()
        prompt, negative = built.prompt, built.negative_prompt
        if panel.prompt.strip() and panel.prompt.strip() != built.prompt:
            prompt = panel.prompt
            negative = panel.negative_prompt or negative
            meta["warnings"] = [*meta["warnings"], "edited_prompt_override"]
            meta["prompt"] = prompt
            meta["negative_prompt"] = negative
        meta["gate_note"] = gate_note
        requests.append(
            GenerationRequest(
                panel_id=panel.id,
                prompt=prompt,
                negative_prompt=negative,
                model=model,
                seed=panel.seed,
                width=width if width is not None else recipe.width,
                height=height if height is not None else recipe.height,
                steps=steps if steps is not None else recipe.steps,
                cfg_scale=cfg_scale if cfg_scale is not None else recipe.cfg_scale,
                sampler=recipe.sampler,
                prompt_meta=meta,
            )
        )
    return requests, gate_note


def run_fake_batch(
    board: Storyboard,
    provider: ImageProvider,
    out_dir: Path,
    variants_per_panel: int = 1,
    bypass_gate: bool = False,
) -> tuple[JobBatch, str]:
    """Demo/test path: approved storyboard -> phase-2 job engine batch."""
    requests, gate_note = prepare_requests(board, model="fake-model", bypass_gate=bypass_gate)
    budget = Budget(
        max_total_generations=max(64, len(requests) * variants_per_panel),
        max_estimated_gpu_seconds=max(
            3600.0, len(requests) * variants_per_panel * 51.9
        ),
        estimated_seconds_per_generation=51.9,
    )
    batch = build_batch(
        f"{board.chapter_id}-gate-a", requests, budget, variants_per_panel
    )
    engine = JobEngine(provider, JobStore(out_dir / "jobs.json"), out_dir / "assets")
    return engine.run(batch), gate_note


def save_transition(store: StoryboardStore, board: Storyboard) -> Storyboard:
    """Persist a gate transition with CAS on the board's current revision."""
    store.save(board, expected_revision=board.revision)
    return board
