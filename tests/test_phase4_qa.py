"""Phase 4: Gate B, strict QA rubric, reroll caps, exception queue."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from mangaforce_core.fake_provider import FakeProvider
from mangaforce_core.models import PanelIntent
from mangaforce_core.providers import GenerationRequest
from mangaforce_core.qa import (
    AxisScores,
    GateBError,
    HardFail,
    OpenAICompatibleVisionReviewer,
    QAReport,
    QAStore,
    RerollConfig,
    ReviewResult,
    ReviewSource,
    Verdict,
    VisionResponseError,
    analyze_pixel_qa,
    apply_manual_verdict,
    complex_scene_report,
    derive_verdict,
    load_manual_verdicts,
    parse_vision_verdict,
    require_gate_b,
    review_panel,
    run_reroll_loop,
)
from mangaforce_core.qa_cli import main as qa_cli_main
from mangaforce_core.storyboard import Character, PagePlan, Scene, StoryPanel, Storyboard

REPO = Path(__file__).resolve().parent.parent
COMPLEX_ROOT = REPO / "out" / "complex_scenes"


def make_board(panel_ids=("p1",)) -> Storyboard:
    panels = tuple(
        StoryPanel(
            id=panel_id,
            scene_id="s1",
            beat_id=panel_id,
            source_ref="test",
            intent=PanelIntent(beat="hero stands", must_show=("hero",)),
            characters=("hero",),
            prompt="1boy, standing, monochrome",
            seed=42,
        )
        for panel_id in panel_ids
    )
    return Storyboard(
        chapter_id="test-ch",
        title="Test",
        characters=(Character(id="hero", name="Hero"),),
        scenes=(Scene(id="s1", title="S", panel_ids=panel_ids),),
        panels=panels,
        pages=(PagePlan(page_number=1, template="splash1", panel_ids=panel_ids),),
    )


def make_image(path: Path, color=(200, 200, 200), size=(832, 1216)) -> Path:
    image = Image.new("RGB", size, color=color)
    # Ink block so the image is neither blank nor flat.
    for x in range(10, min(400, size[0] - 10)):
        for y in range(10, min(700, size[1] - 10)):
            image.putpixel((x, y), (20, 20, 20))
    image.save(path)
    return path


PASS_SCORES = AxisScores(9, 9, 9, 9, 9)


class PixelQATest(unittest.TestCase):
    def test_color_residue_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = make_image(Path(tmp) / "color.png", color=(240, 140, 60))
            pixel = analyze_pixel_qa(path)
            self.assertIn(HardFail.COLOR_RESIDUE, pixel.hard_fails)

    def test_blank_white_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blank.png"
            Image.new("RGB", (832, 1216), color=(255, 255, 255)).save(path)
            pixel = analyze_pixel_qa(path)
            self.assertIn(HardFail.BLANK_IMAGE, pixel.hard_fails)

    def test_grayscale_panel_has_no_pixel_hard_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = make_image(Path(tmp) / "gray.png")
            pixel = analyze_pixel_qa(path, expected_size=(832, 1216))
            self.assertEqual(pixel.hard_fails, ())

    def test_wrong_size_hard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = make_image(Path(tmp) / "small.png", size=(100, 100))
            pixel = analyze_pixel_qa(path, expected_size=(832, 1216))
            self.assertIn(HardFail.WRONG_SIZE, pixel.hard_fails)

    def test_pixel_only_never_passes(self) -> None:
        verdict = derive_verdict(PASS_SCORES, (), ReviewSource.PIXEL)
        self.assertIs(verdict, Verdict.NEEDS_HUMAN)


class RubricTest(unittest.TestCase):
    def test_hard_fail_beats_perfect_scores(self) -> None:
        verdict = derive_verdict(
            AxisScores(10, 10, 10, 10, 10),
            (HardFail.ANATOMY_LOGIC,),
            ReviewSource.HUMAN,
        )
        self.assertIs(verdict, Verdict.FAIL)

    def test_unreadable_action_fails_despite_beautiful_ink(self) -> None:
        verdict = derive_verdict(
            AxisScores(readability=3, anatomy_logic=8, character_count=9,
                       composition=10, ink_cleanliness=10),
            (),
            ReviewSource.AGENT,
        )
        self.assertIs(verdict, Verdict.FAIL)

    def test_borderline_needs_human(self) -> None:
        verdict = derive_verdict(
            AxisScores(6, 6, 6, 6, 6), (), ReviewSource.VISION
        )
        self.assertIs(verdict, Verdict.NEEDS_HUMAN)


class VisionParserTest(unittest.TestCase):
    def test_parses_fenced_json_with_aliases(self) -> None:
        result = parse_vision_verdict(
            'Here is my verdict:\n```json\n{"scores": {"readability": 3, '
            '"anatomy_logic": 4, "character_count": 9, "composition": 9, '
            '"ink_cleanliness": 10}, "hard_fails": ["anatomy", "text"], '
            '"notes": "limbs wrong"}\n```'
        )
        self.assertEqual(
            result.hard_fails,
            (HardFail.ANATOMY_LOGIC, HardFail.TEXT_OR_FRAME),
        )
        self.assertEqual(result.notes, "limbs wrong")

    def test_rejects_non_json(self) -> None:
        with self.assertRaises(VisionResponseError):
            parse_vision_verdict("looks fine to me")

    def test_vision_reviewer_mock_http(self) -> None:
        import io
        from unittest.mock import patch

        board = make_board()
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp) / "p1.png")
            payload = {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "scores": {
                                        "readability": 8,
                                        "anatomy_logic": 8,
                                        "character_count": 9,
                                        "composition": 8,
                                        "ink_cleanliness": 9,
                                    },
                                    "hard_fails": [],
                                    "notes": "readable",
                                }
                            )
                        }
                    }
                ]
            }
            captured = {}

            def fake_urlopen(request, timeout=None):
                captured["auth"] = request.headers.get("Authorization")
                captured["body"] = json.loads(request.data.decode())
                return io.BytesIO(json.dumps(payload).encode())

            reviewer = OpenAICompatibleVisionReviewer(
                base_url="http://vision.test/v1",
                model="vision-model",
                api_key="secret-key",
            )
            with patch(
                "mangaforce_core.qa.urllib.request.urlopen", fake_urlopen
            ):
                result = reviewer.review(board.panels[0], image)
            self.assertEqual(result.scores.readability, 8)
            self.assertEqual(captured["auth"], "Bearer secret-key")
            content = captured["body"]["messages"][1]["content"]
            self.assertTrue(
                content[1]["image_url"]["url"].startswith(
                    "data:image/png;base64,"
                )
            )
            self.assertNotIn("secret-key", json.dumps(captured["body"]))


class GateBTest(unittest.TestCase):
    def _report(self, tmp: str, result: ReviewResult):
        board = make_board()
        image = make_image(Path(tmp) / "p1.png")
        record = review_panel(board, board.panels[0], image, result)
        return board, QAReport("test-ch", [record]), {"p1": image}

    def test_passing_panel_opens_gate_b(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board, report, images = self._report(
                tmp, ReviewResult(PASS_SCORES, source=ReviewSource.HUMAN)
            )
            chosen = require_gate_b(board, report, images)
            self.assertIn("p1", chosen)

    def test_failed_panel_blocks_gate_b(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board, report, images = self._report(
                tmp,
                ReviewResult(
                    AxisScores(10, 10, 10, 10, 10),
                    hard_fails=(HardFail.ACTION_UNREADABLE,),
                    source=ReviewSource.HUMAN,
                ),
            )
            with self.assertRaises(GateBError):
                require_gate_b(board, report, images)

    def test_override_requires_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board, report, images = self._report(
                tmp,
                ReviewResult(
                    AxisScores(3, 3, 9, 9, 9), source=ReviewSource.HUMAN
                ),
            )
            record = report.records[0]
            record.human_decision = "override"
            with self.assertRaises(GateBError):
                require_gate_b(board, report, images)
            record.override_reason = "human accepts this panel"
            record.override_by = "human"
            self.assertIn("p1", require_gate_b(board, report, images))

    def test_editing_image_invalidates_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board, report, images = self._report(
                tmp, ReviewResult(PASS_SCORES, source=ReviewSource.HUMAN)
            )
            make_image(images["p1"], color=(180, 180, 180))
            with self.assertRaises(GateBError) as ctx:
                require_gate_b(board, report, images)
            self.assertIn("stale", str(ctx.exception))

    def test_editing_storyboard_invalidates_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board, report, images = self._report(
                tmp, ReviewResult(PASS_SCORES, source=ReviewSource.HUMAN)
            )
            board.title = "Changed after review"
            # Title is not in content_dict; change a panel beat instead.
            from dataclasses import replace

            panel = replace(
                board.panels[0],
                intent=PanelIntent(beat="hero runs", must_show=("hero",)),
            )
            board.panels = (panel,)
            with self.assertRaises(GateBError):
                require_gate_b(board, report, images)


class ManualVerdictTest(unittest.TestCase):
    def test_manual_verdict_file_roundtrip(self) -> None:
        board = make_board()
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp) / "p1.png")
            verdicts = Path(tmp) / "verdicts.json"
            verdicts.write_text(
                json.dumps(
                    {
                        "verdicts": [
                            {
                                "panel_id": "p1",
                                "image_path": str(image),
                                "scores": PASS_SCORES.to_dict(),
                                "hard_fails": [],
                                "notes": "agent eyeball verdict",
                                "source": "agent",
                                "seed": 42,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            entries = load_manual_verdicts(verdicts)
            record = apply_manual_verdict(board, entries[0])
            self.assertIs(record.verdict, Verdict.PASS)
            self.assertIs(record.source, ReviewSource.AGENT)


class RerollTest(unittest.TestCase):
    def _request(self) -> GenerationRequest:
        return GenerationRequest(
            panel_id="p1",
            prompt="1boy, standing, monochrome",
            model="fake-model",
            seed=42,
            width=208,
            height=304,
        )

    def test_reroll_until_pass_within_cap(self) -> None:
        board = make_board()
        calls = {"n": 0}

        def reviewer(panel, image_path, request):
            calls["n"] += 1
            if calls["n"] == 1:
                return ReviewResult(
                    AxisScores(3, 3, 9, 9, 9),
                    hard_fails=(HardFail.ANATOMY_LOGIC,),
                    source=ReviewSource.AGENT,
                )
            return ReviewResult(PASS_SCORES, source=ReviewSource.AGENT)

        with tempfile.TemporaryDirectory() as tmp:
            report = run_reroll_loop(
                board,
                [self._request()],
                FakeProvider(),
                reviewer,
                Path(tmp),
                config=RerollConfig(max_rerolls_per_panel=2),
            )
            self.assertEqual(calls["n"], 2)
            self.assertEqual(len(report.records), 2)
            self.assertIsNotNone(report.selected("p1"))
            self.assertEqual(report.exceptions(), [])
            seeds = [r.seed for r in report.records]
            self.assertEqual(seeds, [42, 1042])
            # Both variants kept on disk for comparison.
            assets = sorted((Path(tmp) / "assets").glob("*.png"))
            self.assertEqual(len(assets), 2)

    def test_cap_lands_in_exception_queue_without_more_spend(self) -> None:
        board = make_board()

        def always_fail(panel, image_path, request):
            return ReviewResult(
                AxisScores(3, 3, 9, 10, 10),
                hard_fails=(HardFail.ACTION_UNREADABLE,),
                source=ReviewSource.AGENT,
            )

        provider = FakeProvider()
        with tempfile.TemporaryDirectory() as tmp:
            report = run_reroll_loop(
                board,
                [self._request()],
                provider,
                always_fail,
                Path(tmp),
                config=RerollConfig(max_rerolls_per_panel=1),
            )
            self.assertEqual(len(provider.submitted), 2)  # first + 1 reroll
            queue = report.exceptions()
            self.assertEqual(len(queue), 1)
            self.assertEqual(queue[0]["panel_id"], "p1")
            self.assertEqual(queue[0]["cost_generations"], 2)
            self.assertIn("action_unreadable", queue[0]["hard_fails"])

    def test_passing_panel_is_not_regenerated(self) -> None:
        board = make_board()
        with tempfile.TemporaryDirectory() as tmp:
            image = make_image(Path(tmp) / "p1.png", size=(208, 304))
            record = review_panel(
                board,
                board.panels[0],
                image,
                ReviewResult(PASS_SCORES, source=ReviewSource.HUMAN),
            )
            existing = QAReport("test-ch", [record])
            provider = FakeProvider()
            report = run_reroll_loop(
                board,
                [self._request()],
                provider,
                lambda p, i, r: ReviewResult(PASS_SCORES),
                Path(tmp) / "out",
                existing=existing,
            )
            self.assertEqual(provider.submitted, [])
            self.assertEqual(len(report.records), 1)


class ComplexSceneCalibrationTest(unittest.TestCase):
    @unittest.skipUnless(
        (COMPLEX_ROOT / "fight" / "assets" / "panel-1-v0.png").exists(),
        "complex scene images not present",
    )
    def test_only_two_people_passes_user_rubric(self) -> None:
        board, report, images = complex_scene_report(COMPLEX_ROOT)
        verdicts = {r.panel_id: r.verdict for r in report.records}
        self.assertIs(verdicts["two_people"], Verdict.PASS)
        for panel_id in ("fight", "studying", "playing"):
            self.assertIs(verdicts[panel_id], Verdict.FAIL, panel_id)
        with self.assertRaises(GateBError) as ctx:
            require_gate_b(board, report, images)
        message = str(ctx.exception)
        for panel_id in ("fight", "studying", "playing"):
            self.assertIn(panel_id, message)
        self.assertNotIn("two_people:", message)
        queue = {item["panel_id"] for item in report.exceptions()}
        self.assertEqual(queue, {"fight", "studying", "playing"})

    @unittest.skipUnless(
        (COMPLEX_ROOT / "fight" / "assets" / "panel-1-v0.png").exists(),
        "complex scene images not present",
    )
    def test_cli_demo_and_store_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "qa.json"
            code = qa_cli_main(
                ["demo", "--root", str(COMPLEX_ROOT), "--out", str(out)]
            )
            self.assertEqual(code, 0)
            report = QAStore(out).load()
            self.assertEqual(len(report.records), 4)
            code = qa_cli_main(
                [
                    "override",
                    "--qa",
                    str(out),
                    "--panel",
                    "fight",
                    "--reason",
                    "human accepts",
                ]
            )
            self.assertEqual(code, 0)
            report = QAStore(out).load()
            self.assertIsNotNone(report.selected("fight"))


if __name__ == "__main__":
    unittest.main()
