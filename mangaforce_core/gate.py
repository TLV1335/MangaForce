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
    model: str = "",
    width: int = 832,
    height: int = 1216,
    steps: int = 28,
    cfg_scale: float = 5.0,
    bypass_gate: bool = False,
) -> tuple[list[GenerationRequest], str]:
    """Turn an approved storyboard into phase-2 generation requests."""
    gate_note = require_gate_a(board, bypass_gate=bypass_gate)
    requests = [
        GenerationRequest(
            panel_id=panel.id,
            prompt=panel.prompt,
            negative_prompt=panel.negative_prompt,
            model=model,
            seed=panel.seed,
            width=width,
            height=height,
            steps=steps,
            cfg_scale=cfg_scale,
        )
        for panel in board.panels
    ]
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
