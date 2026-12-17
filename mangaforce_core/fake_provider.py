"""Deterministic fake provider: full job-engine runs without a GPU."""

from __future__ import annotations

import hashlib
import io
import threading
import time
import uuid

from PIL import Image, ImageDraw

from mangaforce_core.providers import (
    GenerationRequest,
    GenerationResult,
    HealthReport,
    JobState,
    ProviderCapabilities,
    ProviderHandle,
    ProviderResponseError,
    Provenance,
)


class FakeProvider:
    """Placeholder panels derived from prompt+seed; same input, same bytes."""

    def __init__(
        self,
        fail_panel_ids: frozenset[str] = frozenset(),
        delay_seconds: float = 0.0,
    ) -> None:
        self.fail_panel_ids = fail_panel_ids
        self.delay_seconds = delay_seconds
        self.submitted: list[str] = []
        self._lock = threading.Lock()
        self._states: dict[str, JobState] = {}
        self._results: dict[str, GenerationResult] = {}
        self._cancelled: set[str] = set()

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(name="fake", max_concurrency=1, supports_dry_run=True)

    def doctor(self) -> HealthReport:
        return HealthReport(provider="fake", ok=True, detail="fake provider ready (no GPU)")

    def submit(self, request: GenerationRequest) -> ProviderHandle:
        request.validate()
        handle = ProviderHandle(handle_id=uuid.uuid4().hex, panel_id=request.panel_id)
        with self._lock:
            self.submitted.append(request.panel_id)
            self._states[handle.handle_id] = JobState.RUNNING
        thread = threading.Thread(target=self._run, args=(handle, request), daemon=True)
        thread.start()
        return handle

    def _run(self, handle: ProviderHandle, request: GenerationRequest) -> None:
        started = time.monotonic()
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        with self._lock:
            if handle.handle_id in self._cancelled:
                self._states[handle.handle_id] = JobState.CANCELLED
                return
            if request.panel_id in self.fail_panel_ids:
                self._states[handle.handle_id] = JobState.FAILED
                return
            self._results[handle.handle_id] = GenerationResult(
                image_bytes=self._placeholder(request),
                provenance=Provenance(
                    provider="fake",
                    model=request.model or "fake-model",
                    seed=request.seed,
                    prompt=request.prompt,
                    negative_prompt=request.negative_prompt,
                    width=request.width,
                    height=request.height,
                    steps=request.steps,
                    cfg_scale=request.cfg_scale,
                    sampler=request.sampler,
                    loras=request.loras,
                    duration_seconds=time.monotonic() - started,
                ),
            )
            self._states[handle.handle_id] = JobState.SUCCEEDED

    @staticmethod
    def _placeholder(request: GenerationRequest) -> bytes:
        digest = hashlib.sha256(
            f"{request.panel_id}|{request.prompt}|{request.seed}".encode()
        ).digest()
        shade = 120 + digest[0] % 100
        image = Image.new("RGB", (request.width, request.height), color=(shade, shade, shade))
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 20, request.width - 20, request.height - 20), outline=(30, 30, 30))
        draw.text((40, 40), request.panel_id, fill=(20, 20, 20))
        draw.text((40, 80), request.prompt[:60], fill=(20, 20, 20))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def poll(self, handle: ProviderHandle) -> JobState:
        with self._lock:
            return self._states.get(handle.handle_id, JobState.FAILED)

    def cancel(self, handle: ProviderHandle) -> None:
        with self._lock:
            self._cancelled.add(handle.handle_id)
            if self._states.get(handle.handle_id) is JobState.RUNNING:
                self._states[handle.handle_id] = JobState.CANCELLED

    def fetch(self, handle: ProviderHandle) -> GenerationResult:
        with self._lock:
            result = self._results.get(handle.handle_id)
            state = self._states.get(handle.handle_id, JobState.FAILED)
        if result is not None:
            return result
        raise ProviderResponseError(f"fake handle {handle.handle_id} is {state.value}")
