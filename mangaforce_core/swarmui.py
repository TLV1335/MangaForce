"""SwarmUI provider adapter (stdlib HTTP only).

Endpoint and payload shapes follow the SwarmUI API as used by the
TT_AutoManga integration (``backend/core/swarmui_client.py`` in that repo):
``POST /API/GetNewSession``, ``POST /API/ListModels`` and
``POST /API/GenerateText2Image`` with a ``session_id``, replaying once when
the session expires (``error_id == "invalid_session_id"``). This code is
written fresh; no TT_AutoManga code was copied.

GenerateText2Image blocks until the image is ready, so ``submit`` runs it
on a worker thread. ``cancel`` is cooperative: the in-flight HTTP request
is not aborted, but its result is discarded and the handle reports
CANCELLED. The job engine runs concurrency 1, matching a 6GB GPU.
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from typing import Any

from mangaforce_core.providers import (
    GenerationRequest,
    GenerationResult,
    HealthReport,
    JobState,
    ProviderCapabilities,
    ProviderConnectionError,
    ProviderHandle,
    ProviderHTTPError,
    ProviderResponseError,
    ProviderTimeoutError,
    Provenance,
)

DEFAULT_BASE_URL = "http://127.0.0.1:7801"
ENV_BASE_URL = "MANGAFORCE_SWARMUI_URL"


@dataclass
class _Pending:
    request: GenerationRequest
    state: JobState = JobState.RUNNING
    result: GenerationResult | None = None
    error: Exception | None = None
    cancelled: bool = False
    thread: threading.Thread | None = field(default=None, repr=False)


class SwarmUIProvider:
    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 300.0,
        session_timeout: float = 15.0,
    ) -> None:
        raw = base_url or os.environ.get(ENV_BASE_URL) or DEFAULT_BASE_URL
        self.base_url = raw.rstrip("/")
        if "://" not in self.base_url:
            self.base_url = f"http://{self.base_url}"
        self.timeout = timeout
        self.session_timeout = session_timeout
        self._session_id = ""
        self._lock = threading.Lock()
        self._pending: dict[str, _Pending] = {}

    # -- HTTP plumbing -------------------------------------------------
    def _post_json(self, path: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise ProviderHTTPError(exc.code, exc.read().decode("utf-8", "replace")) from exc
        except TimeoutError as exc:
            raise ProviderTimeoutError(f"POST {path} timed out after {timeout}s") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise ProviderTimeoutError(f"POST {path} timed out after {timeout}s") from exc
            raise ProviderConnectionError(f"POST {path} failed: {exc.reason}") from exc
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderResponseError(f"POST {path} returned non-JSON: {raw[:200]!r}") from exc
        if not isinstance(data, dict):
            raise ProviderResponseError(f"POST {path} returned {type(data).__name__}, not object")
        return data

    def _get_bytes(self, path: str, timeout: float) -> bytes:
        url = path if path.startswith("http") else f"{self.base_url}/{path.lstrip('/')}"
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            raise ProviderHTTPError(exc.code, exc.read().decode("utf-8", "replace")) from exc
        except TimeoutError as exc:
            raise ProviderTimeoutError(f"GET {url} timed out after {timeout}s") from exc
        except urllib.error.URLError as exc:
            raise ProviderConnectionError(f"GET {url} failed: {exc.reason}") from exc

    def _ensure_session(self, force_new: bool = False) -> str:
        with self._lock:
            if self._session_id and not force_new:
                return self._session_id
            data = self._post_json("/API/GetNewSession", {}, self.session_timeout)
            session_id = data.get("session_id", "")
            if not isinstance(session_id, str) or not session_id:
                raise ProviderResponseError(f"GetNewSession gave no session_id: {data!r}")
            self._session_id = session_id
            return session_id

    # -- Provider interface --------------------------------------------
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(name="swarmui", max_concurrency=1, supports_dry_run=False)

    def doctor(self) -> HealthReport:
        try:
            session_id = self._ensure_session(force_new=True)
            data = self._post_json(
                "/API/ListModels",
                {"session_id": session_id, "path": "", "depth": 3, "subtype": "Stable-Diffusion"},
                self.session_timeout,
            )
        except Exception as exc:  # doctor reports, never raises
            return HealthReport(provider="swarmui", ok=False, detail=f"{self.base_url}: {exc}")
        files = data.get("files", [])
        models = tuple(
            str(item.get("name", ""))
            for item in files
            if isinstance(item, dict) and item.get("name")
        )
        return HealthReport(
            provider="swarmui",
            ok=True,
            detail=f"{self.base_url} reachable, {len(models)} model(s) listed",
            models=models,
        )

    def submit(self, request: GenerationRequest) -> ProviderHandle:
        request.validate()
        handle = ProviderHandle(handle_id=uuid.uuid4().hex, panel_id=request.panel_id)
        pending = _Pending(request=request)
        with self._lock:
            self._pending[handle.handle_id] = pending
        thread = threading.Thread(target=self._run, args=(pending,), daemon=True)
        pending.thread = thread
        thread.start()
        return handle

    def _get_pending(self, handle: ProviderHandle) -> _Pending:
        with self._lock:
            pending = self._pending.get(handle.handle_id)
        if pending is None:
            raise ProviderResponseError(f"unknown handle {handle.handle_id}")
        return pending

    def poll(self, handle: ProviderHandle) -> JobState:
        return self._get_pending(handle).state

    def cancel(self, handle: ProviderHandle) -> None:
        pending = self._get_pending(handle)
        pending.cancelled = True
        if pending.state is JobState.RUNNING:
            pending.state = JobState.CANCELLED

    def fetch(self, handle: ProviderHandle) -> GenerationResult:
        pending = self._get_pending(handle)
        if pending.state is JobState.SUCCEEDED and pending.result is not None:
            return pending.result
        if pending.error is not None:
            raise pending.error
        raise ProviderResponseError(f"handle {handle.handle_id} is {pending.state.value}")

    # -- Worker ---------------------------------------------------------
    def _run(self, pending: _Pending) -> None:
        started = time.monotonic()
        try:
            result = self._generate(pending.request, started)
        except Exception as exc:
            pending.error = exc
            if not pending.cancelled:
                pending.state = JobState.FAILED
            return
        if pending.cancelled:
            pending.state = JobState.CANCELLED
            return
        pending.result = result
        pending.state = JobState.SUCCEEDED

    def _generate(self, request: GenerationRequest, started: float) -> GenerationResult:
        prompt = request.prompt
        if request.loras:
            tags = " ".join(f"<lora:{lora.name}:{lora.weight}>" for lora in request.loras)
            prompt = f"{prompt} {tags}"
        payload: dict[str, Any] = {
            "images": 1,
            "prompt": prompt,
            "negativeprompt": request.negative_prompt,
            "model": request.model,
            "width": request.width,
            "height": request.height,
            "cfgscale": request.cfg_scale,
            "steps": request.steps,
            "seed": request.seed,
            "donotsave": True,
        }
        if request.sampler:
            payload["sampler"] = request.sampler

        data: dict[str, Any] = {}
        for attempt in range(2):
            payload["session_id"] = self._ensure_session(force_new=attempt > 0)
            data = self._post_json("/API/GenerateText2Image", payload, self.timeout)
            if data.get("error_id") != "invalid_session_id":
                break
            if attempt == 1:
                raise ProviderResponseError("SwarmUI session expired twice")
        if data.get("error"):
            raise ProviderResponseError(f"SwarmUI error: {data['error']}")
        images = data.get("images", [])
        if not isinstance(images, list) or not images or not isinstance(images[0], str):
            raise ProviderResponseError(f"GenerateText2Image gave no images: {str(data)[:300]}")
        image_ref = images[0]
        image_bytes = self._decode_image_ref(image_ref)
        provenance = Provenance(
            provider="swarmui",
            model=request.model,
            seed=request.seed,
            prompt=prompt,
            negative_prompt=request.negative_prompt,
            width=request.width,
            height=request.height,
            steps=request.steps,
            cfg_scale=request.cfg_scale,
            sampler=request.sampler,
            loras=request.loras,
            duration_seconds=time.monotonic() - started,
            extra={
                "base_url": self.base_url,
                "image_ref": "data-url" if image_ref.startswith("data:") else image_ref[:200],
            },
        )
        return GenerationResult(image_bytes=image_bytes, provenance=provenance)

    def _decode_image_ref(self, image_ref: str) -> bytes:
        if image_ref.startswith("data:"):
            _, _, encoded = image_ref.partition(",")
            try:
                return base64.b64decode(encoded)
            except ValueError as exc:
                raise ProviderResponseError("data URL image is not valid base64") from exc
        if len(image_ref) > 1000:  # raw base64 payload
            try:
                return base64.b64decode(image_ref)
            except ValueError as exc:
                raise ProviderResponseError("image payload is not valid base64") from exc
        return self._get_bytes(image_ref, self.session_timeout)
