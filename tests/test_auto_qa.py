"""Unit tests for scripts.auto_qa panel analysis."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from scripts import auto_qa
from scripts.auto_qa import analyze_panel, evaluate_panel_vlm


def test_analyze_panel_passes_clean_monochrome(tmp_path: Path) -> None:
    """A crisp 300x300 black-and-white checkerboard PNG passes all checks."""
    panel = tmp_path / "clean_bw.png"
    img = Image.new("RGB", (300, 300), (255, 255, 255))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (16, 16, 16)
    img.save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is True
    assert result["width"] == 300
    assert result["height"] == 300
    assert result["issues"] == []


def test_analyze_panel_fails_blank_image(tmp_path: Path) -> None:
    """A 300x300 solid white PNG fails due to near-zero luma standard deviation."""
    panel = tmp_path / "blank.png"
    Image.new("RGB", (300, 300), (255, 255, 255)).save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert len(issues) >= 1


def test_analyze_panel_flags_strong_color_cast(tmp_path: Path) -> None:
    """A 300x300 bright red/green patterned PNG fails with a color-related issue."""
    panel = tmp_path / "color_cast.png"
    img = Image.new("RGB", (300, 300), (255, 0, 0))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (0, 255, 0)
    img.save(panel)

    result = analyze_panel(panel)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert "color" in " ".join(str(item) for item in issues).lower()


def test_analyze_panel_missing_file(tmp_path: Path) -> None:
    """A non-existent file returns passed=False without raising."""
    missing = tmp_path / "does_not_exist.png"

    result = analyze_panel(missing)

    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert len(issues) >= 1


def _make_anchor_qa_image(path: Path, *, blank_anchor: bool = True) -> Path:
    image = Image.new("L", (300, 300), 0)
    pixels = image.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 10 + y // 10) % 2:
                pixels[x, y] = 255
    if blank_anchor:
        for y in range(60, 120):
            for x in range(60, 120):
                pixels[x, y] = 255
    image.save(path)
    return path


@pytest.mark.parametrize(
    "anchor",
    [
        [0.2, 0.2, 0.2, 0.2],
        {"label": "hand_on_mouse", "box": [0.2, 0.2, 0.2, 0.2]},
    ],
)
def test_analyze_panel_fails_flat_required_anchor(tmp_path: Path, anchor: Any) -> None:
    panel = _make_anchor_qa_image(tmp_path / "blank_anchor.png")
    result = analyze_panel(panel, panel_spec={"anchor_boxes": [anchor]})
    assert result["passed"] is False
    issues = result["issues"]
    assert isinstance(issues, list)
    assert any("anchor" in issue and "luma_std" in issue for issue in issues)


def test_analyze_panel_checks_multiple_anchors_and_exempt_purposes(tmp_path: Path) -> None:
    panel = _make_anchor_qa_image(tmp_path / "mixed_anchors.png")
    result = analyze_panel(
        panel,
        panel_spec={
            "anchor_boxes": [
                {"label": "hand", "box": [0.2, 0.2, 0.2, 0.2]},
                {"label": "dialogue", "box": [0.2, 0.2, 0.2, 0.2]},
                {"label": "must_keep", "box": [0.2, 0.2, 0.2, 0.2], "purpose": "content"},
                {"label": "caption", "box": [0.2, 0.2, 0.2, 0.2], "purpose": "whitespace"},
            ]
        },
    )
    issues = result["issues"]
    assert isinstance(issues, list)
    assert sum("anchor" in issue and "luma_std" in issue for issue in issues) == 2
    assert len(result["anchor_regions"]) == 2  # type: ignore[arg-type]


def test_analyze_panel_accepts_visible_required_anchor(tmp_path: Path) -> None:
    panel = _make_anchor_qa_image(tmp_path / "visible_anchor.png", blank_anchor=False)
    result = analyze_panel(
        panel,
        panel_spec={"anchor_boxes": [{"label": "hand", "box": [0.2, 0.2, 0.2, 0.2]}]},
    )
    assert result["passed"] is True
    assert result["anchor_regions"] == [{"label": "hand", "luma_std": 127.5}]


def test_analyze_panel_reports_invalid_anchor_box(tmp_path: Path) -> None:
    panel = _make_anchor_qa_image(tmp_path / "invalid_anchor.png", blank_anchor=False)
    result = analyze_panel(
        panel,
        panel_spec={"anchor_boxes": [{"label": "hand", "box": [0.9, 0.9, 0.5, 0.5]}]},
    )
    assert result["passed"] is False
    assert any("anchor hand: invalid box" in str(issue) for issue in result["issues"])


def test_anchor_failure_is_not_overridden_by_full_qa(tmp_path: Path, monkeypatch: Any) -> None:
    panel = _make_anchor_qa_image(tmp_path / "full_anchor.png")
    monkeypatch.setattr(
        auto_qa,
        "evaluate_panel_vlm",
        lambda **_kwargs: {
            "vlm_available": True,
            "passed": True,
            "checks": {"character_count_ok": True, "action_anchor_ok": True},
        },
    )
    result = auto_qa.evaluate_panel(
        panel,
        mode="full",
        panel_spec={"anchor_boxes": [{"label": "hand_on_mouse", "box": [0.2, 0.2, 0.2, 0.2]}]},
    )
    assert result["passed"] is False
    assert result["status"] == "failed"
    assert any("anchor hand_on_mouse" in str(issue) for issue in result["issues"])


def test_basic_cli_uses_storyboard_anchor_boxes(tmp_path: Path) -> None:
    panels_dir = tmp_path / "panels"
    panels_dir.mkdir()
    _make_anchor_qa_image(panels_dir / "p01_02.png")
    storyboard = tmp_path / "storyboard.json"
    storyboard.write_text(
        json.dumps(
            {
                "pages": [
                    {
                        "panels": [
                            {
                                "panel_id": "p01_02",
                                "anchor_boxes": [
                                    {"label": "hand_on_mouse", "box": [0.2, 0.2, 0.2, 0.2]}
                                ],
                            }
                        ]
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    report = tmp_path / "report.json"

    exit_code = auto_qa.main(
        [str(panels_dir), "--storyboard", str(storyboard), "--json-out", str(report)]
    )

    result = json.loads(report.read_text(encoding="utf-8"))["results"][0]
    assert exit_code == 1
    assert result["passed"] is False
    assert any("anchor hand_on_mouse" in issue for issue in result["issues"])


def _make_clean_bw_png(path: Path) -> Path:
    img = Image.new("RGB", (300, 300), (255, 255, 255))
    pixels = img.load()
    assert pixels is not None
    for y in range(300):
        for x in range(300):
            if (x // 20 + y // 20) % 2 == 0:
                pixels[x, y] = (16, 16, 16)
    img.save(path)
    return path


class _MockOllamaState:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.content_response: str = json.dumps(
            {
                "character_count_ok": True,
                "action_anchor_ok": True,
                "visual_clean_ok": True,
                "reason": "clean panel",
            }
        )


@pytest.fixture()
def mock_ollama() -> Iterator[tuple[_MockOllamaState, str]]:
    state = _MockOllamaState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/api/chat":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            state.requests.append(payload)
            body = json.dumps(
                {
                    "model": payload.get("model", "qwen2.5vl:3b"),
                    "message": {"role": "assistant", "content": state.content_response},
                    "done": True,
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield state, f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def test_evaluate_panel_vlm_pass(tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]) -> None:
    state, ollama_url = mock_ollama
    panel = _make_clean_bw_png(tmp_path / "p01_01.png")

    result = evaluate_panel_vlm(
        panel,
        panel_spec={"characters": ["minh_quan"], "prompt_tags": "rooftop, rain"},
        ollama_url=ollama_url,
    )

    assert result["passed"] is True
    assert result["vlm_available"] is True
    assert result["checks"] == {
        "character_count_ok": True,
        "action_anchor_ok": True,
        "visual_clean_ok": True,
    }
    assert result["reason"] == "clean panel"
    assert len(state.requests) == 1
    assert state.requests[0]["stream"] is False
    assert state.requests[0]["format"] == "json"
    assert len(state.requests[0]["messages"][0]["images"]) == 1


def test_evaluate_panel_vlm_fail_visual_clean(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = json.dumps(
        {
            "character_count_ok": True,
            "action_anchor_ok": True,
            "visual_clean_ok": False,
            "reason": "severe hand distortion and black blob",
        }
    )
    panel = _make_clean_bw_png(tmp_path / "p01_02.png")

    result = evaluate_panel_vlm(panel, ollama_url=ollama_url)

    assert result["passed"] is False
    assert result["vlm_available"] is True
    assert result["checks"]["visual_clean_ok"] is False
    assert "distortion" in result["reason"]


def test_evaluate_panel_vlm_markdown_fenced_json(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = (
        '```json\n{"character_count_ok": true, "action_anchor_ok": false, '
        '"visual_clean_ok": true, "reason": "missing dagger"}\n```'
    )
    panel = _make_clean_bw_png(tmp_path / "p01_03.png")

    result = evaluate_panel_vlm(panel, ollama_url=ollama_url)

    assert result["passed"] is False
    assert result["vlm_available"] is True
    assert result["checks"]["action_anchor_ok"] is False
    assert result["reason"] == "missing dagger"


def test_evaluate_panel_vlm_includes_oc_ref_image(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = json.dumps(
        {
            "character_count_ok": True,
            "action_anchor_ok": True,
            "visual_clean_ok": True,
            "oc_match_ok": False,
            "reason": "wrong hairstyle vs OC ref",
        }
    )
    panel = _make_clean_bw_png(tmp_path / "p01_04.png")
    oc_ref = _make_clean_bw_png(tmp_path / "oc_ref.png")

    result = evaluate_panel_vlm(panel, oc_ref_path=oc_ref, ollama_url=ollama_url)

    assert len(state.requests[0]["messages"][0]["images"]) == 2
    assert result["vlm_available"] is True
    assert result["checks"]["oc_match_ok"] is False
    assert result["passed"] is False


def test_evaluate_panel_vlm_offline_fallback(tmp_path: Path) -> None:
    panel = _make_clean_bw_png(tmp_path / "p01_05.png")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_port = sock.getsockname()[1]

    result = evaluate_panel_vlm(panel, ollama_url=f"http://127.0.0.1:{unused_port}", timeout=2.0)

    assert result["passed"] is False
    assert result["status"] == "unavailable"
    assert result["vlm_available"] is False
    assert result["checks"] == {}
    assert "unavailable" in result["reason"].lower()


def test_cli_full_mode_merges_vlm_failures(
    tmp_path: Path, mock_ollama: tuple[_MockOllamaState, str]
) -> None:
    state, ollama_url = mock_ollama
    state.content_response = json.dumps(
        {
            "character_count_ok": True,
            "action_anchor_ok": True,
            "visual_clean_ok": False,
            "oc_match_ok": True,
            "reason": "accidental split border",
        }
    )
    panels_dir = tmp_path / "panels"
    panels_dir.mkdir()
    _make_clean_bw_png(panels_dir / "p01_01.png")
    oc_ref = _make_clean_bw_png(tmp_path / "minh_quan_ref.png")

    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch01",
                "pages": [
                    {
                        "page_number": 1,
                        "panels": [
                            {
                                "panel_id": "p01_01",
                                "characters": ["minh_quan"],
                                "prompt_tags": "rooftop",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    reg_path = tmp_path / "registry.json"
    reg_path.write_text(
        json.dumps(
            {
                "characters": {
                    "minh_quan": {"kind": "oc", "ref_image": str(oc_ref)},
                }
            }
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "qa_report.json"

    exit_code = auto_qa.main(
        [
            "--mode",
            "full",
            "--storyboard",
            str(sb_path),
            "--registry",
            str(reg_path),
            "--ollama-url",
            ollama_url,
            "--json-out",
            str(report_path),
            str(panels_dir),
        ]
    )

    assert exit_code == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["mode"] == "full"
    assert report["failed"] == 1
    panel_entry = report["results"][0]
    assert panel_entry["passed"] is False
    assert "vlm" in panel_entry
    assert panel_entry["vlm"]["checks"]["visual_clean_ok"] is False
    assert any("visual_clean_ok" in issue for issue in panel_entry["issues"])
    assert len(state.requests[0]["messages"][0]["images"]) == 2


def test_full_mode_fails_closed_when_vlm_unavailable(tmp_path: Path, monkeypatch: Any) -> None:
    panel = _make_clean_bw_png(tmp_path / "panel.png")
    monkeypatch.setattr(
        auto_qa,
        "evaluate_panel_vlm",
        lambda **kwargs: {"passed": True, "vlm_available": False, "reason": "offline"},
    )
    result = auto_qa.evaluate_panel(panel, mode="full")
    assert result["passed"] is False
    assert result["qa_unavailable"] is True


def test_full_mode_enforces_oc_identity_threshold(tmp_path: Path, monkeypatch: Any) -> None:
    panel = _make_clean_bw_png(tmp_path / "panel.png")
    ref = _make_clean_bw_png(tmp_path / "ref.png")
    monkeypatch.setattr(
        auto_qa,
        "evaluate_panel_vlm",
        lambda **kwargs: {"passed": True, "vlm_available": True, "checks": {}},
    )
    monkeypatch.setattr(
        auto_qa,
        "evaluate_oc_identity",
        lambda *args: {"available": True, "passed": False, "similarity": 0.44, "reason": ""},
    )
    result = auto_qa.evaluate_panel(panel, mode="full", oc_ref_path=ref)
    assert result["passed"] is False
    assert result["identity"]["similarity"] == 0.44


def test_t08_empty_dir_missing_panel_and_unavailable_qa(tmp_path: Path, monkeypatch: Any) -> None:
    """T08: exit 1 on empty dir or missing panel_id; unavailable QA never marks passed=True."""
    empty_dir = tmp_path / "empty_panels"
    empty_dir.mkdir()
    assert auto_qa.main([str(empty_dir)]) == 1

    sb_path = tmp_path / "storyboard.json"
    sb_path.write_text(
        json.dumps(
            {
                "chapter_id": "ch01",
                "pages": [
                    {
                        "page_number": 1,
                        "panels": [
                            {"panel_id": "p01_01", "characters": ["minh_quan"], "prompt_tags": "a"},
                            {"panel_id": "p01_02", "characters": ["minh_quan"], "prompt_tags": "b"},
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    empty_report_path = tmp_path / "empty_report.json"
    assert (
        auto_qa.main(
            [
                "--storyboard",
                str(sb_path),
                "--json-out",
                str(empty_report_path),
                str(empty_dir),
            ]
        )
        == 1
    )
    empty_report = json.loads(empty_report_path.read_text(encoding="utf-8"))
    assert empty_report["total"] == 2
    assert empty_report["failed"] == 2
    assert all(
        entry["status"] == "missing" and entry["passed"] is False
        for entry in empty_report["results"]
    )

    partial_dir = tmp_path / "partial_panels"
    partial_dir.mkdir()
    _make_clean_bw_png(partial_dir / "p01_01.png")
    partial_report_path = tmp_path / "partial_report.json"
    assert (
        auto_qa.main(
            [
                "--storyboard",
                str(sb_path),
                "--json-out",
                str(partial_report_path),
                str(partial_dir),
            ]
        )
        == 1
    )
    partial_report = json.loads(partial_report_path.read_text(encoding="utf-8"))
    by_id = {entry["panel_id"]: entry for entry in partial_report["results"]}
    assert by_id["p01_01"]["passed"] is True
    assert by_id["p01_02"]["status"] == "missing"
    assert by_id["p01_02"]["passed"] is False

    # VLM unavailable -> status="unavailable", passed=False
    panel = partial_dir / "p01_01.png"
    ref = _make_clean_bw_png(tmp_path / "oc_ref.png")
    monkeypatch.setattr(
        auto_qa,
        "evaluate_panel_vlm",
        lambda **kwargs: {
            "passed": False,
            "status": "unavailable",
            "vlm_available": False,
            "checks": {},
            "reason": "offline",
        },
    )
    res_vlm_down = auto_qa.evaluate_panel(panel, mode="full")
    assert res_vlm_down["passed"] is False
    assert res_vlm_down["status"] == "unavailable"
    assert res_vlm_down["qa_unavailable"] is True

    # VLM passes, InsightFace unavailable -> status="unavailable", passed=False
    monkeypatch.setattr(
        auto_qa,
        "evaluate_panel_vlm",
        lambda **kwargs: {
            "passed": True,
            "status": "passed",
            "vlm_available": True,
            "checks": {},
        },
    )
    monkeypatch.setattr(
        auto_qa,
        "evaluate_oc_identity",
        lambda *args: {
            "available": False,
            "passed": False,
            "status": "unavailable",
            "similarity": None,
            "reason": "CUDAExecutionProvider is unavailable",
        },
    )
    res_face_down = auto_qa.evaluate_panel(panel, mode="full", oc_ref_path=ref)
    assert res_face_down["passed"] is False
    assert res_face_down["status"] == "unavailable"
    assert res_face_down["qa_unavailable"] is True

    # face_expected=False skips OC face check on non-face panels
    res_no_face = auto_qa.evaluate_panel(
        panel,
        mode="full",
        panel_spec={"panel_id": "p01_03", "face_expected": False},
        oc_ref_path=ref,
    )
    assert res_no_face["passed"] is True
    assert res_no_face["status"] == "passed"
    assert res_no_face["identity"]["status"] == "not_applicable"


def test_t15_extreme_dark_and_bright_exposure_with_high_luma_std(tmp_path: Path) -> None:
    """T15: >=95% near-black/near-white images fail exposure checks even when luma_std > 20."""
    # 98.6% near-black (2,2,2) + 1.4% bright white (255,255,255) -> luma_std ~ 30 > 20
    dark_path = tmp_path / "near_black.png"
    dark_img = Image.new("RGB", (300, 300), (2, 2, 2))
    px = dark_img.load()
    assert px is not None
    # 1.4% of 90,000 pixels = 1,260 pixels (21 x 60 block)
    for y in range(21):
        for x in range(60):
            px[x, y] = (255, 255, 255)
    dark_img.save(dark_path)

    dark_res = analyze_panel(dark_path)
    assert float(dark_res["luma_std"]) > 20.0  # type: ignore[arg-type]
    assert float(dark_res["dark_ratio"]) >= 0.95  # type: ignore[arg-type]
    assert dark_res["passed"] is False
    assert dark_res["status"] == "failed"
    assert any("extreme_dark_exposure" in str(issue) for issue in dark_res["issues"])  # type: ignore[attr-defined]

    # 97% near-white (252,252,252) + 3% black (0,0,0) -> luma_std > 20
    bright_path = tmp_path / "near_white.png"
    bright_img = Image.new("RGB", (300, 300), (252, 252, 252))
    bpx = bright_img.load()
    assert bpx is not None
    for y in range(30):
        for x in range(90):
            bpx[x, y] = (0, 0, 0)
    bright_img.save(bright_path)

    bright_res = analyze_panel(bright_path)
    assert float(bright_res["luma_std"]) > 20.0  # type: ignore[arg-type]
    assert float(bright_res["bright_ratio"]) >= 0.95  # type: ignore[arg-type]
    assert bright_res["passed"] is False
    assert bright_res["status"] == "failed"
    assert any("extreme_bright_exposure" in str(issue) for issue in bright_res["issues"])  # type: ignore[attr-defined]

    # Moody dark control (70% dark + 30% midtone) passes
    moody_path = tmp_path / "moody_valid.png"
    moody_img = Image.new("RGB", (300, 300), (5, 5, 5))
    mpx = moody_img.load()
    assert mpx is not None
    for y in range(90):
        for x in range(300):
            mpx[x, y] = (130, 130, 130)
    moody_img.save(moody_path)

    moody_res = analyze_panel(moody_path)
    assert moody_res["passed"] is True
    assert moody_res["status"] == "passed"


def test_t17_build_vlm_prompt_includes_regions_must_show_and_face_expected() -> None:
    """T17: _build_vlm_prompt includes regions, must_show, and face_expected when provided."""
    spec = {
        "characters": ["minh_quan"],
        "camera": "close_up",
        "prompt_tags": "monochrome, hand pressing laptop power button",
        "must_show": ["index_finger", "glowing_button"],
        "face_expected": False,
        "regions": [
            {
                "area": [0.1, 0.2, 0.5, 0.6],
                "characters": ["minh_quan"],
                "prompt_tags": "hand on laptop",
            }
        ],
    }
    prompt = auto_qa._build_vlm_prompt(spec, has_oc_ref=False)
    assert "must_show" in prompt
    assert "index_finger" in prompt
    assert "glowing_button" in prompt
    assert "face_expected" in prompt
    assert "false" in prompt.lower()
    assert "regions" in prompt.lower()
    assert "hand on laptop" in prompt
