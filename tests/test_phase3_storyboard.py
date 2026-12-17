"""Phase-3 tests: heuristic splitter, validator, Gate A, prompts, LLM mock.

Run with either:
    python -m unittest tests.test_phase3_storyboard
    uv run pytest tests/test_phase3_storyboard.py
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mangaforce_core.fake_provider import FakeProvider
from mangaforce_core.gate import approve, prepare_requests, reject, run_fake_batch
from mangaforce_core.heuristic import build_storyboard_heuristic, parse_character_table
from mangaforce_core.llm import (
    LLMHTTPError,
    OpenAICompatibleLLM,
    build_storyboard_llm,
)
from mangaforce_core.models import PanelIntent
from mangaforce_core.prompts import build_prompt, forbidden_words_in
from mangaforce_core.storyboard import GateError, GateStatus, StoryboardStore
from mangaforce_core.validate import validate_storyboard

ROOT = Path(__file__).resolve().parent.parent
CHAPTER = (ROOT / "examples" / "sample_chapter_01.md").read_text(encoding="utf-8")
CHARACTERS = parse_character_table(
    (ROOT / "examples" / "sample_character.md").read_text(encoding="utf-8")
)


def _board():
    return build_storyboard_heuristic(CHAPTER, "sample_ch01", CHARACTERS)


class HeuristicTest(unittest.TestCase):
    def test_sample_chapter_scenes_panels_pages(self) -> None:
        board = _board()
        self.assertEqual(len(board.scenes), 3)
        self.assertEqual(len(board.panels), 19)
        self.assertEqual(len(board.pages), 5)
        self.assertTrue(validate_storyboard(board).ok)

    def test_character_table_parsed(self) -> None:
        self.assertEqual([char.id for char in CHARACTERS], ["minh_quan", "linh_chi"])
        self.assertIn("silver-white", CHARACTERS[1].appearance)

    def test_dialogue_speakers_inferred(self) -> None:
        board = _board()
        speakers = {
            line.text[:20]: line.speaker
            for panel in board.panels
            for line in panel.dialogue
        }
        self.assertEqual(speakers["Đứng yên đó. Giao co"], "linh_chi")
        self.assertEqual(speakers["Lệnh thủ tiêu cả hai"], "linh_chi")
        self.assertEqual(speakers["Gác chuyện cũ lại đã"], "minh_quan")

    def test_dash_dialogue_and_long_line_split(self) -> None:
        long_line = " ".join(["từ"] * 40)
        chapter = (
            "# Chương thử\n\n## Cảnh 1: Phòng\n\n"
            f"Minh Quân nói:\n\n— {long_line}\n"
        )
        board = build_storyboard_heuristic(chapter, "t", CHARACTERS)
        dialogue = [line for panel in board.panels for line in panel.dialogue]
        self.assertGreaterEqual(len(dialogue), 3)
        self.assertTrue(all(len(line.text.split()) <= 18 for line in dialogue))

    def test_estimate_uses_measured_panel_seconds(self) -> None:
        estimate = _board().estimate()
        self.assertEqual(estimate["generations"], 19)
        self.assertAlmostEqual(estimate["estimated_gpu_seconds"], 19 * 51.9)


class PromptTest(unittest.TestCase):
    def test_prompt_has_character_and_no_framing_words(self) -> None:
        board = _board()
        panel = next(p for p in board.panels if "linh_chi" in p.characters)
        prompt, negative = build_prompt(panel, {c.id: c for c in CHARACTERS})
        self.assertIn("silver-white bob cut hair", prompt)
        # Builder v2: default Eps is a tag model, so framing guards live
        # in the negative prompt instead of positive "no X" prose.
        self.assertIn("monochrome, greyscale, manga, ink (medium)", prompt)
        self.assertIn("border", negative)
        self.assertIn("frame", negative)
        self.assertEqual(forbidden_words_in(prompt), [])
        self.assertIn("speech bubble", negative)

    def test_beat_cannot_smuggle_panel_word(self) -> None:
        board = _board()
        panel = replace(
            board.panels[0],
            intent=PanelIntent(beat="a manga panel inside a frame", must_show=("x",)),
        )
        prompt, _ = build_prompt(panel, {})
        self.assertEqual(forbidden_words_in(prompt), [])


class ValidatorTest(unittest.TestCase):
    def _codes(self, board) -> set[str]:
        return {issue.code for issue in validate_storyboard(board).issues}

    def test_missing_beat_and_must_show(self) -> None:
        board = _board()
        bad = replace(board.panels[0], intent=PanelIntent())
        codes = self._codes(replace(board, panels=(bad,) + board.panels[1:]))
        self.assertIn("missing_beat", codes)
        self.assertIn("missing_must_show", codes)

    def test_dialogue_too_long_and_no_speaker(self) -> None:
        from mangaforce_core.storyboard import DialogueLine

        board = _board()
        line = DialogueLine(speaker="", text=" ".join(["từ"] * 30))
        bad = replace(board.panels[0], dialogue=(line,))
        codes = self._codes(replace(board, panels=(bad,) + board.panels[1:]))
        self.assertIn("dialogue_too_long", codes)
        self.assertIn("dialogue_without_speaker", codes)

    def test_unknown_character_and_forbidden_prompt(self) -> None:
        board = _board()
        bad = replace(
            board.panels[0],
            characters=("nguoi_la",),
            prompt="manga panel, black and white",
        )
        report = validate_storyboard(replace(board, panels=(bad,) + board.panels[1:]))
        codes = {issue.code for issue in report.issues}
        self.assertIn("unknown_character", codes)
        self.assertIn("forbidden_prompt_word", codes)
        self.assertFalse(report.ok)

    def test_page_over_capacity(self) -> None:
        from mangaforce_core.storyboard import PagePlan

        board = _board()
        page = PagePlan(1, "rows2", tuple(p.id for p in board.panels[:4]))
        codes = self._codes(replace(board, pages=(page,) + board.pages[1:]))
        self.assertIn("page_over_capacity", codes)


class GateATest(unittest.TestCase):
    def test_prepare_blocked_before_approval(self) -> None:
        with self.assertRaises(GateError):
            prepare_requests(_board())

    def test_approved_board_prepares_and_runs_fake(self) -> None:
        board = approve(_board())
        requests, note = prepare_requests(board)
        self.assertEqual(len(requests), 19)
        self.assertIn("gate_a_approved", note)
        with tempfile.TemporaryDirectory() as tmp:
            batch, _ = run_fake_batch(board, FakeProvider(), Path(tmp))
            self.assertEqual(batch.summary()["succeeded"], 19)

    def test_edit_after_approval_invalidates_gate(self) -> None:
        board = approve(_board())
        edited_panel = replace(board.panels[0], prompt=board.panels[0].prompt + ", rain")
        edited = replace(board, panels=(edited_panel,) + board.panels[1:])
        self.assertFalse(edited.gate_is_current)
        with self.assertRaises(GateError):
            prepare_requests(edited)

    def test_rejected_board_blocked_and_bypass_is_explicit(self) -> None:
        board = reject(_board(), note="pacing sai")
        self.assertEqual(board.gate_status, GateStatus.REJECTED)
        with self.assertRaises(GateError):
            prepare_requests(board)
        _, note = prepare_requests(board, bypass_gate=True)
        self.assertEqual(note, "GATE_A_BYPASSED_EXPLICITLY")

    def test_store_roundtrip_and_cas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = StoryboardStore(Path(tmp) / "storyboard.json")
            board = approve(_board())
            store.save(board, expected_revision=-1)
            loaded = store.load()
            self.assertEqual(loaded.gate_status, GateStatus.APPROVED)
            self.assertTrue(loaded.gate_is_current)
            with self.assertRaises(RuntimeError):
                store.save(loaded, expected_revision=99)


class _MockLLM(BaseHTTPRequestHandler):
    fail = False
    last_auth = ""

    def log_message(self, *args: object) -> None:
        pass

    def do_POST(self) -> None:
        type(self).last_auth = self.headers.get("Authorization", "")
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        if type(self).fail:
            body = json.dumps({"error": "mock boom"}).encode()
            self.send_response(500)
        else:
            storyboard = {
                "title": "Chương thử",
                "scenes": [
                    {
                        "title": "Sân thượng",
                        "location": "rainy rooftop",
                        "summary": "đối đầu",
                        "panels": [
                            {
                                "beat": "girl steps out of shadows holding a dagger",
                                "continuity": "",
                                "must_show": ["dagger", "rain"],
                                "characters": ["linh_chi"],
                                "location": "rainy rooftop at night",
                                "emotion": "cold",
                                "shot": "medium_shot",
                                "dialogue": [
                                    {
                                        "speaker": "linh_chi",
                                        "text": "Đứng yên đó.",
                                        "kind": "speech",
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
            body = json.dumps(
                {
                    "choices": [{"message": {"content": json.dumps(storyboard)}}],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 50,
                        "total_tokens": 150,
                    },
                }
            ).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class LLMAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        _MockLLM.fail = False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _MockLLM)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def tearDown(self) -> None:
        self.server.shutdown()

    def test_llm_storyboard_usage_and_key_not_stored(self) -> None:
        llm = OpenAICompatibleLLM(
            base_url=self.base_url, model="mock-model", api_key="secret-test-key"
        )
        board = build_storyboard_llm(CHAPTER, llm, "sample_ch01", CHARACTERS)
        self.assertEqual(len(board.panels), 1)
        self.assertEqual(board.llm_usage["total_tokens"], 150)
        self.assertEqual(board.created_by, "llm:mock-model")
        self.assertNotIn("secret-test-key", json.dumps(board.to_dict()))
        self.assertEqual(_MockLLM.last_auth, "Bearer secret-test-key")
        self.assertTrue(validate_storyboard(board).ok)

    def test_llm_http_error_keeps_body(self) -> None:
        _MockLLM.fail = True
        llm = OpenAICompatibleLLM(base_url=self.base_url, model="mock-model")
        with self.assertRaises(LLMHTTPError) as caught:
            llm.complete("sys", "user")
        self.assertEqual(caught.exception.status, 500)
        self.assertIn("mock boom", caught.exception.body)


if __name__ == "__main__":
    unittest.main()
