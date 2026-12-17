from __future__ import annotations

import io
import json
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

from scripts import pipeline_core, reviewer_server, run_chapter
from scripts.manga_compositor import PAGE_H, PAGE_W
from tests.test_schemas import STORYBOARD_SCHEMA_PATH, validate_storyboard

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CHAR_MD = ROOT / "examples" / "sample_character.md"
SAMPLE_CHAPTER_MD = ROOT / "examples" / "sample_chapter_01.md"
SAMPLE_STORYBOARD = ROOT / "examples" / "sample_ch01_storyboard.json"
POSE_INDEX_PATH = ROOT / "pose_bank" / "pose_index.json"


def _make_bw_panel_png_bytes(width: int = 300, height: int = 300) -> bytes:
    """Create a valid high-contrast B&W patterned PNG that passes basic auto_qa."""
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    cell = 30
    for y in range(0, height, cell):
        for x in range(0, width, cell):
            if (x // cell + y // cell) % 2 == 0:
                draw.rectangle([x, y, x + cell - 1, y + cell - 1], fill=(18, 18, 18))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_blank_white_png_bytes(width: int = 300, height: int = 300) -> bytes:
    """Create a solid white PNG that fails basic auto_qa luma_std check."""
    img = Image.new("RGB", (width, height), (255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _LiveComfyMockState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.uploaded_files: list[str] = []
        self.uploaded_bytes: dict[str, bytes] = {}
        self.prompt_count = 0
        self.prompt_ids: list[str] = []
        self.seeds_by_panel: dict[str, list[int]] = {}
        self.rendered_bytes_by_filename: dict[str, bytes] = {}
        self.panel_renderer: Callable[[str, int, int], bytes] | None = None
        self.png_bytes = _make_bw_panel_png_bytes(300, 300)


@pytest.fixture()
def live_mock_comfy() -> Iterator[tuple[_LiveComfyMockState, str]]:
    state = _LiveComfyMockState()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: object) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/system_stats":
                self._send_json(200, {"system": {"os": "linux"}, "devices": [{"name": "MockGPU"}]})
                return

            if parsed.path == "/object_info/UltralyticsDetectorProvider":
                self._send_json(200, {"UltralyticsDetectorProvider": {}})
                return

            if parsed.path.startswith("/history/"):
                prompt_id = urllib.parse.unquote(parsed.path.removeprefix("/history/"))
                self._send_json(
                    200,
                    {
                        prompt_id: {
                            "status": {"completed": True, "status_str": "success"},
                            "outputs": {
                                "16": {
                                    "images": [
                                        {
                                            "filename": f"{prompt_id}.png",
                                            "subfolder": "",
                                            "type": "output",
                                        }
                                    ]
                                },
                                "11": {
                                    "images": [
                                        {
                                            "filename": f"{prompt_id}.png",
                                            "subfolder": "",
                                            "type": "output",
                                        }
                                    ]
                                },
                            },
                        }
                    },
                )
                return

            if parsed.path == "/view":
                qs = urllib.parse.parse_qs(parsed.query)
                filename = qs.get("filename", [""])[0]
                with state.lock:
                    img_bytes = state.rendered_bytes_by_filename.get(filename, state.png_bytes)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(img_bytes)))
                self.end_headers()
                self.wfile.write(img_bytes)
                return

            self._send_json(404, {"error": f"Unknown GET path: {parsed.path}"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)

            if self.path == "/upload/image":
                match = re.search(rb'filename="([^"]+)"', body)
                filename = match.group(1).decode("utf-8") if match else "uploaded.png"
                part_sep = body.find(b"\r\n\r\n", match.end()) if match else body.find(b"\r\n\r\n")
                raw_file = b""
                if part_sep != -1:
                    after_hdr = body[part_sep + 4 :]
                    end_idx = after_hdr.rfind(b"\r\n--")
                    raw_file = after_hdr[:end_idx] if end_idx != -1 else after_hdr
                with state.lock:
                    state.uploaded_files.append(filename)
                    state.uploaded_bytes[filename] = raw_file
                self._send_json(200, {"name": filename, "subfolder": "", "type": "input"})
                return

            if self.path == "/prompt":
                payload = json.loads(body.decode("utf-8"))
                wf = payload.get("prompt", {}) if isinstance(payload, dict) else {}
                save_node = wf.get("16") if "16" in wf else wf.get("11", {})
                prefix = str(save_node.get("inputs", {}).get("filename_prefix", ""))
                panel_id = (
                    prefix.removeprefix("mangaforge_refine_")
                    if prefix.startswith("mangaforge_refine_")
                    else prefix.removeprefix("mangaforge_")
                )
                ksampler = wf.get("12") if "12" in wf else wf.get("9", {})
                seed = int(ksampler.get("inputs", {}).get("seed", 0))
                with state.lock:
                    state.prompt_count += 1
                    prompt_id = f"e2e-prompt-{state.prompt_count}"
                    state.prompt_ids.append(prompt_id)
                    seeds_list = state.seeds_by_panel.setdefault(panel_id, [])
                    seeds_list.append(seed)
                    if state.panel_renderer is not None:
                        state.rendered_bytes_by_filename[f"{prompt_id}.png"] = state.panel_renderer(
                            panel_id, seed, len(seeds_list)
                        )
                self._send_json(200, {"prompt_id": prompt_id, "number": state.prompt_count})
                return

            self._send_json(404, {"error": f"Unknown POST path: {self.path}"})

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


def _http_json(
    base_url: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, bytes]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def test_sample_chapter_and_storyboard_meet_v1_specs() -> None:
    assert SAMPLE_CHAR_MD.is_file()
    assert SAMPLE_CHAPTER_MD.is_file()
    assert SAMPLE_STORYBOARD.is_file()

    chapter_text = SAMPLE_CHAPTER_MD.read_text(encoding="utf-8")
    words = [w for w in chapter_text.split() if any(ch.isalnum() for ch in w)]
    assert 350 <= len(words) <= 500

    schema = json.loads(STORYBOARD_SCHEMA_PATH.read_text(encoding="utf-8"))
    storyboard = json.loads(SAMPLE_STORYBOARD.read_text(encoding="utf-8"))
    errors = validate_storyboard(storyboard, schema)
    assert errors == [], f"Storyboard validation errors: {errors}"

    assert storyboard["chapter_id"] == "sample_ch01"
    assert storyboard["reading_order"] == "rtl"
    assert storyboard["content_rating"] == "sfw"

    pages = storyboard["pages"]
    assert len(pages) == 3

    pose_index = json.loads(POSE_INDEX_PATH.read_text(encoding="utf-8"))
    valid_pose_ids = {entry["pose_id"] for entry in pose_index["poses"]}

    total_panels = 0
    has_polygon_page = False
    bubble_types_seen: set[str] = set()
    speech_bubbles_with_tails = 0

    for page in pages:
        panels = page["panels"]
        total_panels += len(panels)
        if any("polygon" in panel for panel in panels):
            has_polygon_page = True
        for panel in panels:
            pose_id = panel.get("pose_id")
            assert isinstance(pose_id, str) and pose_id in valid_pose_ids
            for bubble in panel.get("speech_bubbles", []):
                btype = bubble.get("type", "speech")
                bubble_types_seen.add(btype)
                word_count = len(bubble["text"].split())
                assert word_count <= 18, f"Bubble too long ({word_count} words): {bubble['text']}"
                if btype == "speech":
                    assert "tail_x" in bubble and "tail_y" in bubble
                    speech_bubbles_with_tails += 1

    assert 10 <= total_panels <= 12
    assert has_polygon_page is True
    assert bubble_types_seen == {"speech", "thought", "shout", "narration"}
    assert speech_bubbles_with_tails >= 1


def test_e2e_chapter_mock_mode(tmp_path: Path) -> None:
    exit_code = run_chapter.main(
        [
            str(SAMPLE_STORYBOARD),
            "--workspace",
            str(tmp_path),
            "--character-md",
            str(SAMPLE_CHAR_MD),
            "--mock",
            "--export",
            "pdf,cbz",
        ]
    )
    assert exit_code == 0

    registry_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    assert registry_path.is_file()
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    assert set(registry["characters"].keys()) == {"minh_quan", "linh_chi"}
    assert registry["characters"]["minh_quan"]["kind"] == "oc"
    assert registry["characters"]["linh_chi"]["kind"] == "oc"

    out_dir = tmp_path / ".mangaforge" / "out" / "sample_ch01"
    pages_dir = out_dir / "pages"
    for pnum in (1, 2, 3):
        page_path = pages_dir / f"page_{pnum:02d}.png"
        assert page_path.is_file()
        with Image.open(page_path) as img:
            assert img.size == (PAGE_W, PAGE_H)

    pdf_path = out_dir / "sample_ch01.pdf"
    assert pdf_path.is_file()
    assert pdf_path.read_bytes().startswith(b"%PDF")

    cbz_path = out_dir / "sample_ch01.cbz"
    assert cbz_path.is_file()
    with zipfile.ZipFile(cbz_path, "r") as zf:
        assert sorted(zf.namelist()) == ["page_01.png", "page_02.png", "page_03.png"]


def test_e2e_chapter_live_mode_and_reviewer_roundtrip(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    comfy_state, comfy_url = live_mock_comfy

    result = run_chapter.run_chapter(
        storyboard=SAMPLE_STORYBOARD,
        workspace=tmp_path,
        character_md=SAMPLE_CHAR_MD,
        server=comfy_url,
        mock=False,
        export="pdf,cbz",
    )

    registry_path = tmp_path / ".mangaforge" / "characters" / "registry.json"
    assert registry_path.is_file()
    assert result["registry_path"] == registry_path

    out_dir = tmp_path / ".mangaforge" / "out" / "sample_ch01"
    panels_dir = out_dir / "panels"
    pages_dir = out_dir / "pages"
    sb_copy_path = out_dir / "storyboard.json"
    qa_report_path = out_dir / "qa_report.json"

    assert len(result["rendered_panels"]) == 11
    assert comfy_state.prompt_count == 11
    assert len(list(panels_dir.glob("*.png"))) == 11

    assert qa_report_path.is_file()
    qa_report = json.loads(qa_report_path.read_text(encoding="utf-8"))
    assert qa_report["mode"] == "basic"
    assert qa_report["total"] == 11
    assert qa_report["passed"] == 11
    assert qa_report["failed"] == 0

    for pnum in (1, 2, 3):
        page_path = pages_dir / f"page_{pnum:02d}.png"
        assert page_path.is_file()
        with Image.open(page_path) as img:
            assert img.size == (PAGE_W, PAGE_H)

    pdf_path = out_dir / "sample_ch01.pdf"
    cbz_path = out_dir / "sample_ch01.cbz"
    assert pdf_path.is_file() and pdf_path.read_bytes().startswith(b"%PDF")
    assert cbz_path.is_file()
    with zipfile.ZipFile(cbz_path, "r") as zf:
        assert len(zf.namelist()) == 3

    # Reviewer Level 2: drag-edit bubble + re-compose + live panel reroll.
    server = reviewer_server.create_server(
        storyboard_path=sb_copy_path,
        panels_dir=panels_dir,
        pages_dir=pages_dir,
        host="127.0.0.1",
        port=0,
        mock=False,
        comfy_server=comfy_url,
        registry_path=registry_path,
        workspace_dir=tmp_path,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    try:
        page_01 = pages_dir / "page_01.png"
        before_bytes = page_01.read_bytes()

        sb_payload = json.loads(sb_copy_path.read_text(encoding="utf-8"))
        bubble = sb_payload["pages"][0]["panels"][1]["speech_bubbles"][0]
        bubble["pos"] = "custom"
        bubble["x"] = 0.34
        bubble["y"] = 0.28
        bubble["tail_x"] = 0.56
        bubble["tail_y"] = 0.62

        status, body = _http_json(base_url, "POST", "/api/storyboard", sb_payload)
        assert status == 200
        save_resp = json.loads(body.decode("utf-8"))
        assert save_resp == {"ok": True, "pages": ["page_01.png", "page_02.png", "page_03.png"]}

        persisted_sb = json.loads(sb_copy_path.read_text(encoding="utf-8"))
        saved_bubble = persisted_sb["pages"][0]["panels"][1]["speech_bubbles"][0]
        assert saved_bubble["x"] == pytest.approx(0.34)
        assert saved_bubble["y"] == pytest.approx(0.28)
        assert saved_bubble["tail_x"] == pytest.approx(0.56)
        assert saved_bubble["tail_y"] == pytest.approx(0.62)

        after_bytes = page_01.read_bytes()
        assert after_bytes != before_bytes
        with Image.open(io.BytesIO(after_bytes)) as img:
            assert img.size == (PAGE_W, PAGE_H)

        reroll_status, reroll_body = _http_json(
            base_url,
            "POST",
            "/api/reroll",
            {"panel_id": "p01_02", "seed": 999888},
        )
        assert reroll_status == 200
        assert json.loads(reroll_body.decode("utf-8")) == {
            "ok": True,
            "panel_id": "p01_02",
            "seed": 999888,
            "mode": "live",
        }
        assert comfy_state.prompt_count == 12
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def test_e2e_auto_reroll_recovers_from_initial_qa_failure(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    comfy_state, comfy_url = live_mock_comfy
    blank_png = _make_blank_white_png_bytes(300, 300)
    clean_png = _make_bw_panel_png_bytes(300, 300)

    def _render_panel(panel_id: str, _seed: int, attempt_idx: int) -> bytes:
        if panel_id == "p01_01" and attempt_idx == 1:
            return blank_png
        return clean_png

    comfy_state.panel_renderer = _render_panel

    result = run_chapter.run_chapter(
        storyboard=SAMPLE_STORYBOARD,
        workspace=tmp_path,
        character_md=SAMPLE_CHAR_MD,
        server=comfy_url,
        mock=False,
        export="pdf,cbz",
        max_rerolls=2,
    )

    assert comfy_state.prompt_count == 12
    assert comfy_state.seeds_by_panel["p01_01"] == [10101, 10101 + 1009]

    qa_report_path = tmp_path / ".mangaforge" / "out" / "sample_ch01" / "qa_report.json"
    assert qa_report_path.is_file()
    qa_report = json.loads(qa_report_path.read_text(encoding="utf-8"))
    assert qa_report["total"] == 11
    assert qa_report["passed"] == 11
    assert qa_report["failed"] == 0
    assert result["qa_report"] == qa_report

    p01_entries = [
        entry for entry in qa_report["results"] if Path(str(entry["panel"])).stem == "p01_01"
    ]
    assert len(p01_entries) == 1
    assert p01_entries[0]["passed"] is True
    assert p01_entries[0]["reroll_attempts"] >= 1
    assert p01_entries[0]["status"] == "passed"


def _write_two_panel_storyboard(path: Path, chapter_id: str = "staged_ch01") -> dict[str, Any]:
    sb = {
        "chapter_id": chapter_id,
        "reading_order": "rtl",
        "content_rating": "sfw",
        "pages": [
            {
                "page_number": 1,
                "layout": "2x2",
                "panels": [
                    {
                        "panel_id": "p01_01",
                        "box": [0.0, 0.0, 1.0, 0.48],
                        "camera": "wide_shot",
                        "pose_id": "stand_neutral",
                        "characters": [],
                        "prompt_tags": "1boy, standing, dark room, dramatic lighting, monochrome",
                        "sfx": "",
                        "speedlines": False,
                        "seed": 111,
                        "speech_bubbles": [
                            {
                                "speaker": "Hero",
                                "text": "Cẩn thận phía trước!",
                                "intent": "warn_danger",
                                "pos": "top_right",
                                "type": "speech",
                            }
                        ],
                    },
                    {
                        "panel_id": "p01_02",
                        "box": [0.0, 0.52, 1.0, 0.48],
                        "camera": "close_up",
                        "pose_id": "dialogue_closeup_portrait",
                        "characters": [],
                        "prompt_tags": "1boy, close up face, dark room, sharp gaze, monochrome",
                        "sfx": "",
                        "speedlines": False,
                        "seed": 222,
                        "speech_bubbles": [],
                    },
                ],
            }
        ],
    }
    path.write_text(json.dumps(sb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return sb


def _make_distinct_bw_png_bytes(marker_x: int) -> bytes:
    img = Image.new("RGB", (300, 300), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    for y in range(0, 300, 30):
        for x in range(0, 300, 30):
            if (x // 30 + y // 30) % 2 == 0:
                draw.rectangle([x, y, x + 29, y + 29], fill=(18, 18, 18))
    draw.rectangle([marker_x, 10, marker_x + 24, 34], fill=(120, 120, 120))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_t07_gate_blocking_and_missing_empty_extra_hash_checks(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    comfy_state, comfy_url = live_mock_comfy
    sb_path = tmp_path / "sb.json"
    _write_two_panel_storyboard(sb_path, chapter_id="t07_ch")

    # 1. Draft without Gate A must fail with 0 ComfyUI requests.
    with pytest.raises(ValueError, match="Gate A"):
        run_chapter.run_chapter(
            storyboard=sb_path,
            workspace=tmp_path,
            server=comfy_url,
            stage="draft",
        )
    assert comfy_state.prompt_count == 0

    # 2. Draft with --approve-nemu succeeds, writes drafts/, keeps draft_approval=null.
    draft_res = run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        stage="draft",
        approve_nemu=True,
    )
    assert comfy_state.prompt_count == 2
    out_dir = tmp_path / ".mangaforge" / "out" / "t07_ch"
    persisted_sb = json.loads((out_dir / "storyboard.json").read_text(encoding="utf-8"))
    assert persisted_sb["pages"][0]["nemu_approval"] is True
    assert persisted_sb["pages"][0]["draft_approval"] is None
    assert (out_dir / "drafts" / "p01_01.png").is_file()
    assert (out_dir / "draft_pages" / "page_01.png").is_file()
    assert draft_res["pdf_path"] is None

    # 3. Refine without Gate B must fail with 0 additional ComfyUI requests.
    with pytest.raises(ValueError, match="Gate B"):
        run_chapter.run_chapter(
            storyboard=sb_path,
            workspace=tmp_path,
            server=comfy_url,
            stage="refine",
        )
    assert comfy_state.prompt_count == 2

    # 4. Missing panel PNG + extra PNG in direct mode without --server blocks export (no mock fill).
    panels_dir = out_dir / "panels"
    panels_dir.mkdir(parents=True, exist_ok=True)
    # Empty directory raises ValueError
    with pytest.raises(ValueError, match="no existing panel PNGs"):
        run_chapter.run_chapter(storyboard=sb_path, workspace=tmp_path, stage="direct")
    # Only 1 of 2 panels present + 1 stale extra panel
    (panels_dir / "p01_01.png").write_bytes(_make_bw_panel_png_bytes(300, 300))
    (panels_dir / "p99_extra.png").write_bytes(_make_bw_panel_png_bytes(300, 300))
    incomplete_res = run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        stage="direct",
        export="pdf,cbz",
    )
    assert incomplete_res["export_blocked"] is True
    assert incomplete_res["missing_panels"] == ["p01_02"]
    assert incomplete_res["qa_report"]["extra_panels"] == ["p99_extra"]
    assert incomplete_res["pdf_path"] is None
    assert incomplete_res["cbz_path"] is None
    assert not (out_dir / "t07_ch.pdf").exists()
    assert not (out_dir / "t07_ch.cbz").exists()
    assert not (out_dir / "pages" / "page_01.png").exists()

    # 5. Refine with --approve-draft completes and exports PDF/CBZ.
    refine_res = run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        stage="refine",
        approve_draft=True,
        export="pdf,cbz",
    )
    assert comfy_state.prompt_count == 4
    assert refine_res["export_blocked"] is False
    assert refine_res["pdf_path"] is not None and refine_res["pdf_path"].is_file()
    assert refine_res["cbz_path"] is not None and refine_res["cbz_path"].is_file()


def test_t08_e2e_qa_failed_and_unavailable_block_export(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    comfy_state, comfy_url = live_mock_comfy
    sb_path = tmp_path / "sb.json"
    _write_two_panel_storyboard(sb_path, chapter_id="t08_ch")

    # Case A: Persistent QA failure (blank PNG) blocks PDF/CBZ export & returns exit code 1.
    blank = _make_blank_white_png_bytes(300, 300)
    clean = _make_bw_panel_png_bytes(300, 300)
    comfy_state.panel_renderer = lambda pid, _seed, _att: blank if pid == "p01_01" else clean

    exit_code = run_chapter.main(
        [
            str(sb_path),
            "--workspace",
            str(tmp_path),
            "--server",
            comfy_url,
            "--max-rerolls",
            "2",
            "--export",
            "pdf,cbz",
        ]
    )
    assert exit_code == 1
    out_dir = tmp_path / ".mangaforge" / "out" / "t08_ch"
    assert not (out_dir / "t08_ch.pdf").exists()
    assert not (out_dir / "t08_ch.cbz").exists()
    qa_report = json.loads((out_dir / "qa_report.json").read_text(encoding="utf-8"))
    assert qa_report["failed"] == 1

    # Case B: QA unavailable (unreachable Ollama in full mode) triggers 0 rerolls & blocks export.
    comfy_state.panel_renderer = lambda _pid, _seed, _att: clean
    prompts_before = comfy_state.prompt_count
    unavail_res = run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        qa_mode="full",
        ollama_url="http://127.0.0.1:1",
        max_rerolls=2,
        export="pdf,cbz",
    )
    # Only the 2 initial panel renders, 0 rerolls because qa_unavailable=True
    assert comfy_state.prompt_count - prompts_before == 2
    assert unavail_res["export_blocked"] is True
    assert unavail_res["qa_report"]["unavailable"] == 2
    assert unavail_res["pdf_path"] is None
    assert unavail_res["cbz_path"] is None
    assert not (out_dir / "t08_ch.pdf").exists()


def test_t10_tampered_draft_or_storyboard_sends_zero_refine_requests(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    comfy_state, comfy_url = live_mock_comfy
    sb_path = tmp_path / "sb.json"
    sb = _write_two_panel_storyboard(sb_path, chapter_id="t10_ch")

    run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        stage="draft",
        approve_nemu=True,
        approve_draft=True,
    )
    prompts_after_draft = comfy_state.prompt_count
    assert prompts_after_draft == 2

    out_dir = tmp_path / ".mangaforge" / "out" / "t10_ch"
    draft_file = out_dir / "drafts" / "p01_01.png"
    original_bytes = draft_file.read_bytes()

    # Replace draft PNG with same filename -> Gate B hash mismatch -> 0 refine calls
    draft_file.write_bytes(_make_distinct_bw_png_bytes(80))
    with pytest.raises(ValueError, match="modified since approval"):
        run_chapter.run_chapter(
            storyboard=sb_path,
            workspace=tmp_path,
            server=comfy_url,
            stage="refine",
        )
    assert comfy_state.prompt_count == prompts_after_draft

    # Restore original PNG, then modify storyboard prompt_tags -> Gate B stale -> 0 refine calls
    draft_file.write_bytes(original_bytes)
    sb["pages"][0]["panels"][0]["prompt_tags"] = (
        "1boy, running, dark street, rain, dramatic lighting, monochrome"
    )
    sb_path.write_text(json.dumps(sb, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Gate B"):
        run_chapter.run_chapter(
            storyboard=sb_path,
            workspace=tmp_path,
            server=comfy_url,
            stage="refine",
        )
    assert comfy_state.prompt_count == prompts_after_draft


def test_t11_two_revisions_selected_hash_uploaded_and_dialogue_edit_reapproval(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    comfy_state, comfy_url = live_mock_comfy
    sb_path = tmp_path / "sb.json"
    _write_two_panel_storyboard(sb_path, chapter_id="t11_ch")

    rev1_bytes = _make_distinct_bw_png_bytes(10)
    rev2_bytes = _make_distinct_bw_png_bytes(180)
    other_bytes = _make_bw_panel_png_bytes(300, 300)

    def _render_panel(panel_id: str, seed: int, _att: int) -> bytes:
        if panel_id == "p01_01":
            return rev2_bytes if seed == 9002 else rev1_bytes
        return other_bytes

    comfy_state.panel_renderer = _render_panel

    run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        stage="draft",
        approve_nemu=True,
    )

    out_dir = tmp_path / ".mangaforge" / "out" / "t11_ch"
    sb_copy = out_dir / "storyboard.json"
    server = reviewer_server.create_server(
        storyboard_path=sb_copy,
        panels_dir=out_dir / "panels",
        pages_dir=out_dir / "pages",
        host="127.0.0.1",
        port=0,
        mock=False,
        comfy_server=comfy_url,
        workspace_dir=tmp_path,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    base_url = f"http://{host}:{port}"
    try:
        # Reroll p01_01 in draft mode -> creates r02 (keeping r01 as initial draft)
        st, body = _http_json(
            base_url,
            "POST",
            "/api/reroll",
            {"panel_id": "p01_01", "seed": 9002, "mode": "draft", "select": True},
        )
        assert st == 200
        assert json.loads(body.decode("utf-8"))["revision"] == 2

        # Switch back to revision 1 and approve Gate B
        st_sel, _ = _http_json(
            base_url,
            "POST",
            "/api/select-revision",
            {"panel_id": "p01_01", "revision": 1, "mode": "draft"},
        )
        assert st_sel == 200
        st_app, _ = _http_json(
            base_url,
            "POST",
            "/api/approve",
            {"gate": "draft", "page_number": 1},
        )
        assert st_app == 200

        # Refine via CLI and verify uploaded draft bytes match revision 1's exact SHA-256
        comfy_state.uploaded_bytes.clear()
        run_chapter.run_chapter(
            storyboard=sb_copy,
            workspace=tmp_path,
            server=comfy_url,
            stage="refine",
            export="pdf",
        )
        expected_sha = pipeline_core.sha256_bytes(rev1_bytes)
        uploaded_shas = [pipeline_core.sha256_bytes(b) for b in comfy_state.uploaded_bytes.values()]
        assert expected_sha in uploaded_shas

        # Edit dialogue typo only (intent unchanged) -> Gate A kept, Gate B invalidated
        sb_loaded = json.loads(sb_copy.read_text(encoding="utf-8"))
        sb_loaded["pages"][0]["panels"][0]["speech_bubbles"][0]["text"] = "Cẩn thận phía trước!!"
        st_save, _ = _http_json(base_url, "POST", "/api/storyboard", sb_loaded)
        assert st_save == 200
        ok_a, _ = pipeline_core.check_gate_a(out_dir, 1, sb_loaded["pages"][0])
        ok_b, _ = pipeline_core.check_gate_b(out_dir, 1, sb_loaded["pages"][0])
        assert ok_a is True
        assert ok_b is False

        prompts_before = comfy_state.prompt_count
        with pytest.raises(ValueError, match="Gate B"):
            run_chapter.run_chapter(
                storyboard=sb_copy,
                workspace=tmp_path,
                server=comfy_url,
                stage="refine",
            )
        assert comfy_state.prompt_count == prompts_before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def test_t13_staged_nemu_draft_refine_gate_enforcement(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    comfy_state, comfy_url = live_mock_comfy
    sb_path = tmp_path / "sb.json"
    _write_two_panel_storyboard(sb_path, chapter_id="t13_ch")

    # 1. Nēmu stage runs locally with 0 ComfyUI requests and nemu_approval=null.
    nemu_res = run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        stage="nemu",
    )
    assert comfy_state.prompt_count == 0
    assert len(nemu_res["nemu_outputs"]) == 1
    assert nemu_res["nemu_outputs"][0]["png"].is_file()
    assert nemu_res["nemu_outputs"][0]["html"].is_file()
    out_dir = tmp_path / ".mangaforge" / "out" / "t13_ch"
    sb_copy = out_dir / "storyboard.json"
    assert json.loads(sb_copy.read_text(encoding="utf-8"))["pages"][0]["nemu_approval"] is None

    # 2. Approve Gate A and render draft; refine before Gate B must stop in both CLI and Reviewer.
    run_chapter.run_chapter(
        storyboard=sb_copy,
        workspace=tmp_path,
        server=comfy_url,
        stage="draft",
        approve_nemu=True,
    )
    assert comfy_state.prompt_count == 2

    with pytest.raises(ValueError, match="Gate B"):
        run_chapter.run_chapter(
            storyboard=sb_copy,
            workspace=tmp_path,
            server=comfy_url,
            stage="refine",
        )
    assert comfy_state.prompt_count == 2

    server = reviewer_server.create_server(
        storyboard_path=sb_copy,
        panels_dir=out_dir / "panels",
        pages_dir=out_dir / "pages",
        host="127.0.0.1",
        port=0,
        mock=False,
        comfy_server=comfy_url,
        workspace_dir=tmp_path,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        st, body = _http_json(f"http://{host}:{port}", "POST", "/api/refine", {"page_number": 1})
        assert st == 409
        assert json.loads(body.decode("utf-8"))["ok"] is False
        assert comfy_state.prompt_count == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


def test_t16_story_state_acceptance_guard_and_idempotency(
    tmp_path: Path,
    live_mock_comfy: tuple[_LiveComfyMockState, str],
) -> None:
    _, comfy_url = live_mock_comfy
    sb_path = tmp_path / "sb.json"
    _write_two_panel_storyboard(sb_path, chapter_id="t16_ch")
    story_state_path = tmp_path / "Story_State.md"

    # Draft stage must refuse Story_State update
    with pytest.raises(ValueError, match="Refusing to update story state"):
        run_chapter.run_chapter(
            storyboard=sb_path,
            workspace=tmp_path,
            server=comfy_url,
            stage="draft",
            approve_nemu=True,
            accept_chapter=story_state_path,
        )
    assert not story_state_path.exists()

    # Direct mode without Gate B approval must refuse Story_State update
    with pytest.raises(ValueError, match="Gate B"):
        run_chapter.run_chapter(
            storyboard=sb_path,
            workspace=tmp_path,
            server=comfy_url,
            stage="direct",
            accept_chapter=story_state_path,
        )
    assert not story_state_path.exists()

    # Approved refine passing QA succeeds and is idempotent on re-run
    run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        stage="refine",
        approve_draft=True,
        accept_chapter=story_state_path,
    )
    assert story_state_path.is_file()
    first_content = story_state_path.read_text(encoding="utf-8")
    assert first_content.count("## t16_ch") == 1

    run_chapter.run_chapter(
        storyboard=sb_path,
        workspace=tmp_path,
        server=comfy_url,
        stage="refine",
        accept_chapter=story_state_path,
    )
    second_content = story_state_path.read_text(encoding="utf-8")
    assert second_content.count("## t16_ch") == 1
    ok_state, _ = pipeline_core.check_story_state_acceptance(story_state_path, chapter_id="t16_ch")
    assert ok_state is True
