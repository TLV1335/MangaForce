"""Batch job engine: isolated failures, cancel/retry/resume, hard budgets.

State is persisted atomically with revision/CAS after every transition, so
killing the process mid-batch and re-running never regenerates a panel
that already succeeded. Execution is sequential (concurrency 1), matching
the 6GB local GPU. Written fresh; the batch/cancel/retry *ideas* follow
the audit comparison with TT_AutoManga, no code was copied.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from mangaforce_core.providers import (
    GenerationRequest,
    ImageProvider,
    JobState,
    LoraSpec,
)

JOBS_SCHEMA_VERSION = 1


class BudgetExceeded(RuntimeError):
    """Raised before spending past a configured hard budget cap."""


@dataclass(frozen=True)
class Budget:
    max_variants_per_panel: int = 4
    max_rerolls_per_panel: int = 2
    max_total_generations: int = 64
    max_estimated_gpu_seconds: float = 3600.0
    estimated_seconds_per_generation: float = 60.0

    def validate(self) -> None:
        if self.max_variants_per_panel < 1 or self.max_rerolls_per_panel < 0:
            raise ValueError("variant/reroll caps are invalid")
        if self.max_total_generations < 1 or self.max_estimated_gpu_seconds <= 0:
            raise ValueError("total generation/GPU caps must be positive")
        if self.estimated_seconds_per_generation <= 0:
            raise ValueError("estimated_seconds_per_generation must be positive")

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_variants_per_panel": self.max_variants_per_panel,
            "max_rerolls_per_panel": self.max_rerolls_per_panel,
            "max_total_generations": self.max_total_generations,
            "max_estimated_gpu_seconds": self.max_estimated_gpu_seconds,
            "estimated_seconds_per_generation": self.estimated_seconds_per_generation,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Budget:
        budget = cls(
            max_variants_per_panel=int(data.get("max_variants_per_panel", 4)),
            max_rerolls_per_panel=int(data.get("max_rerolls_per_panel", 2)),
            max_total_generations=int(data.get("max_total_generations", 64)),
            max_estimated_gpu_seconds=float(data.get("max_estimated_gpu_seconds", 3600.0)),
            estimated_seconds_per_generation=float(
                data.get("estimated_seconds_per_generation", 60.0)
            ),
        )
        budget.validate()
        return budget


@dataclass
class JobItem:
    item_id: str
    request: GenerationRequest
    state: JobState = JobState.QUEUED
    attempts: int = 0
    error: str = ""
    output_path: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)
    duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        req = self.request
        return {
            "item_id": self.item_id,
            "state": self.state.value,
            "attempts": self.attempts,
            "error": self.error,
            "output_path": self.output_path,
            "provenance": self.provenance,
            "duration_seconds": self.duration_seconds,
            "request": {
                "panel_id": req.panel_id,
                "prompt": req.prompt,
                "negative_prompt": req.negative_prompt,
                "model": req.model,
                "seed": req.seed,
                "width": req.width,
                "height": req.height,
                "steps": req.steps,
                "cfg_scale": req.cfg_scale,
                "sampler": req.sampler,
                "loras": [{"name": lora.name, "weight": lora.weight} for lora in req.loras],
                "variant_index": req.variant_index,
                "prompt_meta": dict(req.prompt_meta),
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JobItem:
        raw = data["request"]
        request = GenerationRequest(
            panel_id=str(raw["panel_id"]),
            prompt=str(raw["prompt"]),
            negative_prompt=str(raw.get("negative_prompt", "")),
            model=str(raw.get("model", "")),
            seed=int(raw.get("seed", -1)),
            width=int(raw.get("width", 832)),
            height=int(raw.get("height", 1216)),
            steps=int(raw.get("steps", 28)),
            cfg_scale=float(raw.get("cfg_scale", 7.0)),
            sampler=str(raw.get("sampler", "")),
            loras=tuple(
                LoraSpec(name=str(item["name"]), weight=float(item.get("weight", 1.0)))
                for item in raw.get("loras", [])
            ),
            variant_index=int(raw.get("variant_index", 0)),
            prompt_meta=dict(raw.get("prompt_meta", {})),
        )
        return cls(
            item_id=str(data["item_id"]),
            request=request,
            state=JobState(str(data.get("state", "queued"))),
            attempts=int(data.get("attempts", 0)),
            error=str(data.get("error", "")),
            output_path=str(data.get("output_path", "")),
            provenance=dict(data.get("provenance", {})),
            duration_seconds=float(data.get("duration_seconds", 0.0)),
        )


@dataclass
class JobBatch:
    batch_id: str
    items: list[JobItem]
    budget: Budget = field(default_factory=Budget)
    revision: int = 0
    schema_version: int = JOBS_SCHEMA_VERSION

    @property
    def total_attempts(self) -> int:
        return sum(item.attempts for item in self.items)

    @property
    def total_duration_seconds(self) -> float:
        return sum(item.duration_seconds for item in self.items)

    def summary(self) -> dict[str, int]:
        counts = {state.value: 0 for state in JobState}
        for item in self.items:
            counts[item.state.value] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "batch_id": self.batch_id,
            "revision": self.revision,
            "budget": self.budget.to_dict(),
            "items": [item.to_dict() for item in self.items],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JobBatch:
        if int(data.get("schema_version", 0)) != JOBS_SCHEMA_VERSION:
            raise ValueError(f"unsupported jobs schema_version {data.get('schema_version')!r}")
        return cls(
            batch_id=str(data["batch_id"]),
            items=[JobItem.from_dict(item) for item in data.get("items", [])],
            budget=Budget.from_dict(dict(data.get("budget", {}))),
            revision=int(data.get("revision", 0)),
        )


def build_batch(
    batch_id: str,
    requests: list[GenerationRequest],
    budget: Budget | None = None,
    variants_per_panel: int = 1,
) -> JobBatch:
    """Expand requests into variant items, enforcing caps before any spend."""
    budget = budget or Budget()
    budget.validate()
    if variants_per_panel < 1 or variants_per_panel > budget.max_variants_per_panel:
        raise BudgetExceeded(
            f"variants_per_panel={variants_per_panel} exceeds cap "
            f"{budget.max_variants_per_panel}"
        )
    items: list[JobItem] = []
    for request in requests:
        request.validate()
        for variant in range(variants_per_panel):
            seed = request.seed + variant if request.seed >= 0 else request.seed
            expanded = replace(request, seed=seed, variant_index=variant)
            items.append(
                JobItem(item_id=f"{request.panel_id}-v{variant}", request=expanded)
            )
    if len(items) > budget.max_total_generations:
        raise BudgetExceeded(
            f"batch needs {len(items)} generations, cap is {budget.max_total_generations}"
        )
    estimated = len(items) * budget.estimated_seconds_per_generation
    if estimated > budget.max_estimated_gpu_seconds:
        raise BudgetExceeded(
            f"batch estimates {estimated:.0f}s GPU, cap is "
            f"{budget.max_estimated_gpu_seconds:.0f}s"
        )
    return JobBatch(batch_id=batch_id, items=items, budget=budget)


class JobStore:
    """Atomic + CAS persistence for one batch file (same discipline as phase 1)."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> JobBatch:
        return JobBatch.from_dict(json.loads(self.path.read_text(encoding="utf-8")))

    def save(self, batch: JobBatch, expected_revision: int) -> int:
        with self._lock:
            current: int | None = self.load().revision if self.path.exists() else None
            expected_current = None if expected_revision < 0 else expected_revision
            if current != expected_current:
                raise RuntimeError(
                    f"{self.path} is at revision {current}, save expected {expected_current}"
                )
            batch.revision = expected_revision + 1
            payload = json.dumps(batch.to_dict(), ensure_ascii=False, indent=2) + "\n"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_name(f".{self.path.name}.tmp-{os.getpid()}")
            try:
                with open(tmp_path, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, self.path)
            finally:
                tmp_path.unlink(missing_ok=True)
            return batch.revision


class JobEngine:
    """Sequential runner; one panel failing never sinks the batch."""

    def __init__(
        self,
        provider: ImageProvider,
        store: JobStore,
        output_dir: Path,
        poll_interval: float = 0.05,
    ) -> None:
        self.provider = provider
        self.store = store
        self.output_dir = Path(output_dir)
        self.poll_interval = poll_interval
        self._cancel_requested = threading.Event()

    def cancel(self) -> None:
        self._cancel_requested.set()

    def _checkpoint(self, batch: JobBatch) -> None:
        self.store.save(batch, expected_revision=batch.revision)

    def _check_budget_before_spend(self, batch: JobBatch, item: JobItem) -> None:
        budget = batch.budget
        if batch.total_attempts + 1 > budget.max_total_generations:
            raise BudgetExceeded(
                f"generation cap {budget.max_total_generations} reached; "
                f"refusing panel {item.request.panel_id}"
            )
        panel_attempts = sum(
            other.attempts
            for other in batch.items
            if other.request.panel_id == item.request.panel_id
            and other.request.variant_index == item.request.variant_index
        )
        if panel_attempts > budget.max_rerolls_per_panel:
            raise BudgetExceeded(
                f"panel {item.request.panel_id} v{item.request.variant_index} used "
                f"{panel_attempts} rerolls, cap is {budget.max_rerolls_per_panel}"
            )
        estimated = (batch.total_attempts + 1) * budget.estimated_seconds_per_generation
        if estimated > budget.max_estimated_gpu_seconds:
            raise BudgetExceeded(
                f"estimated GPU {estimated:.0f}s would exceed cap "
                f"{budget.max_estimated_gpu_seconds:.0f}s"
            )

    def prepare_resume(self, batch: JobBatch) -> JobBatch:
        """Running items from a dead process become runnable again."""
        changed = False
        for item in batch.items:
            if item.state is JobState.RUNNING:
                item.state = JobState.QUEUED
                item.error = "resumed after restart"
                changed = True
        if changed:
            self._checkpoint(batch)
        return batch

    def retry(self, batch: JobBatch, item_ids: list[str] | None = None) -> JobBatch:
        """Re-queue failed/cancelled items (all, or only the selected subset)."""
        for item in batch.items:
            if item_ids is not None and item.item_id not in item_ids:
                continue
            if item.state in (JobState.FAILED, JobState.CANCELLED):
                if item.attempts > batch.budget.max_rerolls_per_panel:
                    raise BudgetExceeded(
                        f"item {item.item_id} already used {item.attempts} attempts; "
                        f"reroll cap is {batch.budget.max_rerolls_per_panel}"
                    )
                item.state = JobState.QUEUED
                item.error = ""
        self._checkpoint(batch)
        return batch

    def run(self, batch: JobBatch) -> JobBatch:
        if not self.store.path.exists():
            self.store.save(batch, expected_revision=-1)
        batch = self.prepare_resume(batch)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for item in batch.items:
            if item.state is not JobState.QUEUED:
                continue
            if self._cancel_requested.is_set():
                item.state = JobState.CANCELLED
                item.error = "cancelled before start"
                self._checkpoint(batch)
                continue
            try:
                self._check_budget_before_spend(batch, item)
            except BudgetExceeded as exc:
                item.state = JobState.FAILED
                item.error = str(exc)
                self._checkpoint(batch)
                raise
            self._run_item(batch, item)
        return batch

    def _run_item(self, batch: JobBatch, item: JobItem) -> None:
        item.state = JobState.RUNNING
        item.attempts += 1
        item.error = ""
        self._checkpoint(batch)
        started = time.monotonic()
        try:
            handle = self.provider.submit(item.request)
            while True:
                state = self.provider.poll(handle)
                if state is not JobState.RUNNING:
                    break
                if self._cancel_requested.is_set():
                    self.provider.cancel(handle)
                    state = JobState.CANCELLED
                    break
                time.sleep(self.poll_interval)
            item.duration_seconds += time.monotonic() - started
            if state is JobState.SUCCEEDED:
                result = self.provider.fetch(handle)
                out_path = self.output_dir / f"{item.item_id}.png"
                tmp_path = out_path.with_name(f".{out_path.name}.tmp-{os.getpid()}")
                tmp_path.write_bytes(result.image_bytes)
                os.replace(tmp_path, out_path)
                item.output_path = str(out_path)
                item.provenance = result.provenance.to_dict()
                if item.request.prompt_meta:
                    item.provenance["prompt_build"] = dict(
                        item.request.prompt_meta
                    )
                item.state = JobState.SUCCEEDED
            elif state is JobState.CANCELLED:
                item.state = JobState.CANCELLED
                item.error = "cancelled"
            else:
                item.state = JobState.FAILED
                try:
                    self.provider.fetch(handle)
                    item.error = "provider reported failure"
                except Exception as exc:
                    item.error = str(exc)
        except Exception as exc:  # isolate: record and let the batch continue
            item.duration_seconds += time.monotonic() - started
            item.state = JobState.FAILED
            item.error = f"{type(exc).__name__}: {exc}"
        self._checkpoint(batch)
