"""Phase-2 tests: SwarmUI adapter vs mock server, job engine semantics.

Run with either:
    python -m unittest tests.test_phase2_jobs
    uv run pytest tests/test_phase2_jobs.py
"""

from __future__ import annotations

import base64
import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from mangaforce_core.fake_provider import FakeProvider
from mangaforce_core.jobs import Budget, BudgetExceeded, JobEngine, JobStore, build_batch
from mangaforce_core.providers import GenerationRequest, JobState, ProviderHTTPError
from mangaforce_core.swarmui import SwarmUIProvider


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 96), color=(200, 200, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


class _MockSwarmUI(BaseHTTPRequestHandler):
    """Minimal SwarmUI: session, model list, generate, image download."""

    sessions = 0
    generate_calls = 0
    expire_first_generate = False
    fail_generate = False

    def log_message(self, *args: object) -> None:
        pass

    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/API/GetNewSession":
            type(self).sessions += 1
            self._json({"session_id": f"sess-{type(self).sessions}", "version": "mock"})
        elif self.path == "/API/ListModels":
            self._json({"files": [{"name": "NoobAI-XL-v1.1"}, {"name": "PerfectPonyXL_v6"}]})
        elif self.path == "/API/GenerateText2Image":
            type(self).generate_calls += 1
            if type(self).fail_generate:
                self._json({"error": "mock boom"}, status=500)
                return
            if type(self).expire_first_generate and type(self).generate_calls == 1:
                self._json({"error_id": "invalid_session_id"})
                return
            assert payload["session_id"].startswith("sess-")
            assert payload["images"] == 1
            self._json({"images": ["Output/mock/panel.png"]})
        else:
            self._json({"error": "unknown"}, status=404)

    def do_GET(self) -> None:
        if self.path == "/Output/mock/panel.png":
            body = _png_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()


class SwarmUIAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        _MockSwarmUI.sessions = 0
        _MockSwarmUI.generate_calls = 0
        _MockSwarmUI.expire_first_generate = False
        _MockSwarmUI.fail_generate = False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockSwarmUI)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _request(self) -> GenerationRequest:
        return GenerationRequest(
            panel_id="panel-1", prompt="1girl, manga", model="NoobAI-XL-v1.1", seed=42
        )

    def _wait(self, provider: SwarmUIProvider, handle: object) -> JobState:
        for _ in range(200):
            state = provider.poll(handle)  # type: ignore[arg-type]
            if state is not JobState.RUNNING:
                return state
            threading.Event().wait(0.02)
        self.fail("provider never finished")

    def test_doctor_lists_models(self) -> None:
        report = SwarmUIProvider(base_url=self.url).doctor()
        self.assertTrue(report.ok)
        self.assertIn("NoobAI-XL-v1.1", report.models)

    def test_generate_roundtrip_with_provenance(self) -> None:
        provider = SwarmUIProvider(base_url=self.url)
        handle = provider.submit(self._request())
        self.assertIs(self._wait(provider, handle), JobState.SUCCEEDED)
        result = provider.fetch(handle)
        self.assertTrue(result.image_bytes.startswith(b"\x89PNG"))
        self.assertEqual(result.provenance.provider, "swarmui")
        self.assertEqual(result.provenance.seed, 42)

    def test_session_expiry_replays_once(self) -> None:
        _MockSwarmUI.expire_first_generate = True
        provider = SwarmUIProvider(base_url=self.url)
        handle = provider.submit(self._request())
        self.assertIs(self._wait(provider, handle), JobState.SUCCEEDED)
        self.assertEqual(_MockSwarmUI.generate_calls, 2)
        self.assertGreaterEqual(_MockSwarmUI.sessions, 2)

    def test_http_error_keeps_body(self) -> None:
        _MockSwarmUI.fail_generate = True
        provider = SwarmUIProvider(base_url=self.url)
        handle = provider.submit(self._request())
        self.assertIs(self._wait(provider, handle), JobState.FAILED)
        with self.assertRaises(ProviderHTTPError) as caught:
            provider.fetch(handle)
        self.assertEqual(caught.exception.status, 500)
        self.assertIn("mock boom", caught.exception.body)

    def test_doctor_unreachable_reports_not_raises(self) -> None:
        report = SwarmUIProvider(
            base_url="http://127.0.0.1:9", session_timeout=1.0
        ).doctor()
        self.assertFalse(report.ok)


def _requests(count: int) -> list[GenerationRequest]:
    return [
        GenerationRequest(panel_id=f"panel-{i + 1}", prompt=f"panel {i + 1}", seed=100 + i)
        for i in range(count)
    ]


class JobEngineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _engine(self, provider: FakeProvider) -> JobEngine:
        return JobEngine(provider, JobStore(self.out / "jobs.json"), self.out / "assets")

    def test_batch_isolates_failures_and_writes_provenance(self) -> None:
        provider = FakeProvider(fail_panel_ids=frozenset({"panel-2"}))
        batch = build_batch("b1", _requests(3), Budget())
        batch = self._engine(provider).run(batch)
        states = {item.item_id: item.state for item in batch.items}
        self.assertIs(states["panel-1-v0"], JobState.SUCCEEDED)
        self.assertIs(states["panel-2-v0"], JobState.FAILED)
        self.assertIs(states["panel-3-v0"], JobState.SUCCEEDED)
        done = batch.items[0]
        self.assertTrue(Path(done.output_path).exists())
        self.assertEqual(done.provenance["provider"], "fake")
        reloaded = JobStore(self.out / "jobs.json").load()
        self.assertEqual(reloaded.summary()["succeeded"], 2)

    def test_resume_skips_succeeded_and_requeues_running(self) -> None:
        provider = FakeProvider()
        batch = build_batch("b2", _requests(2), Budget())
        engine = self._engine(provider)
        batch = engine.run(batch)
        self.assertEqual(len(provider.submitted), 2)
        # Simulate a crash: one item back to running, then a fresh engine.
        batch.items[1].state = JobState.RUNNING
        engine.store.save(batch, expected_revision=batch.revision)
        provider2 = FakeProvider()
        engine2 = self._engine(provider2)
        batch = engine2.run(engine2.store.load())
        self.assertEqual(provider2.submitted, ["panel-2"])  # panel-1 not redone
        self.assertEqual(batch.summary()["succeeded"], 2)

    def test_retry_only_selected_subset(self) -> None:
        provider = FakeProvider(fail_panel_ids=frozenset({"panel-1", "panel-2"}))
        batch = build_batch("b3", _requests(2), Budget())
        engine = self._engine(provider)
        batch = engine.run(batch)
        self.assertEqual(batch.summary()["failed"], 2)
        engine.provider = FakeProvider()  # service fixed
        batch = engine.retry(batch, item_ids=["panel-2-v0"])
        batch = engine.run(batch)
        states = {item.item_id: item.state for item in batch.items}
        self.assertIs(states["panel-1-v0"], JobState.FAILED)
        self.assertIs(states["panel-2-v0"], JobState.SUCCEEDED)

    def test_cancel_stops_queued_items(self) -> None:
        provider = FakeProvider(delay_seconds=0.3)
        batch = build_batch("b4", _requests(3), Budget())
        engine = self._engine(provider)
        runner = threading.Thread(target=engine.run, args=(batch,), daemon=True)
        runner.start()
        threading.Event().wait(0.1)
        engine.cancel()
        runner.join(timeout=5)
        self.assertEqual(batch.summary()["succeeded"], 0)
        self.assertEqual(batch.summary()["cancelled"], 3)

    def test_budget_caps_block_before_spend(self) -> None:
        with self.assertRaises(BudgetExceeded):
            build_batch("b5", _requests(3), Budget(max_total_generations=2))
        with self.assertRaises(BudgetExceeded):
            build_batch(
                "b6",
                _requests(2),
                Budget(max_estimated_gpu_seconds=30, estimated_seconds_per_generation=60),
            )
        with self.assertRaises(BudgetExceeded):
            build_batch("b7", _requests(1), Budget(max_variants_per_panel=2),
                        variants_per_panel=3)

    def test_variants_expand_with_seeds(self) -> None:
        batch = build_batch("b8", _requests(1), Budget(), variants_per_panel=3)
        self.assertEqual([item.request.seed for item in batch.items], [100, 101, 102])
        batch = self._engine(FakeProvider()).run(batch)
        self.assertEqual(batch.summary()["succeeded"], 3)

    def test_dry_run_deterministic(self) -> None:
        first = FakeProvider()
        handle = first.submit(_requests(1)[0])
        for _ in range(100):
            if first.poll(handle) is JobState.SUCCEEDED:
                break
            threading.Event().wait(0.01)
        second = FakeProvider()
        handle2 = second.submit(_requests(1)[0])
        for _ in range(100):
            if second.poll(handle2) is JobState.SUCCEEDED:
                break
            threading.Event().wait(0.01)
        self.assertEqual(first.fetch(handle).image_bytes, second.fetch(handle2).image_bytes)
        encoded = base64.b64encode(first.fetch(handle).image_bytes)
        self.assertTrue(encoded)


if __name__ == "__main__":
    unittest.main()
