#!/usr/bin/env python3
"""
Local HTTP Server for MangaForge Web Reviewer (Level 2).
Strictly binds to loopback (127.0.0.1 / localhost), serves web/reviewer.html,
validates and saves storyboard edits, triggers single-panel ComfyUI re-rolls,
and re-composes B5 manga pages via manga_compositor.
"""

from __future__ import annotations

import argparse
import copy
import io
import json
import logging
import math
import os
import re
import secrets
import tempfile
import threading
import urllib.parse
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image

if TYPE_CHECKING:
    from scripts import comfy_client, manga_compositor, pipeline_core
else:
    try:
        from scripts import comfy_client, manga_compositor, pipeline_core
    except ImportError:
        import comfy_client
        import manga_compositor
        import pipeline_core

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
ROOT = PLUGIN_ROOT
REVIEWER_HTML_PATH = PLUGIN_ROOT / "web" / "reviewer.html"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})

VALID_READING_ORDERS = frozenset({"rtl", "ltr"})
VALID_CONTENT_RATINGS = frozenset({"sfw", "nsfw"})
VALID_LAYOUTS = frozenset(
    {
        "2x2",
        "top_wide_2_bottom",
        "3_rows_action",
        "4_panel_climax",
        "diagonal_action",
        "custom",
    }
)
VALID_BUBBLE_POS = frozenset({"top_right", "top_left", "bottom_right", "bottom_left", "custom"})
VALID_BUBBLE_TYPES = frozenset({"speech", "thought", "shout", "narration"})
MAX_JSON_BODY_BYTES = 10 * 1024 * 1024

logger = logging.getLogger(__name__)


def validate_loopback_host(host: str) -> str:
    """Enforce loopback-only binding so local files and tunnel URLs stay private."""
    normalized = host.strip().lower()
    if normalized not in ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(
            f"Reviewer server must bind to a loopback host (127.0.0.1 or localhost), got {host!r}"
        )
    return normalized


def _is_norm_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and 0.0 <= float(value) <= 1.0
    )


def _is_strict_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _validate_bubble(bubble: Any, prefix: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(bubble, dict):
        return [f"{prefix}: must be an object"]

    for req in ("speaker", "text", "pos"):
        if req not in bubble or not isinstance(bubble[req], str):
            errors.append(f"{prefix}: missing or non-string required field '{req}'")

    if "pos" in bubble and bubble["pos"] not in VALID_BUBBLE_POS:
        errors.append(f"{prefix}.pos: invalid value {bubble['pos']!r}")

    if "type" in bubble and bubble["type"] not in VALID_BUBBLE_TYPES:
        errors.append(f"{prefix}.type: invalid value {bubble['type']!r}")

    for coord in ("x", "y", "tail_x", "tail_y"):
        if coord in bubble and not _is_norm_number(bubble[coord]):
            errors.append(f"{prefix}.{coord}: must be a number in 0.0..1.0")

    return errors


def _validate_panel(panel: Any, prefix: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(panel, dict):
        return [f"{prefix}: must be an object"]

    for req in ("panel_id", "box", "prompt_tags", "characters"):
        if req not in panel:
            errors.append(f"{prefix}: missing required field '{req}'")

    if "panel_id" in panel and (
        not isinstance(panel["panel_id"], str) or not panel["panel_id"].strip()
    ):
        errors.append(f"{prefix}.panel_id: must be a non-empty string")

    if "prompt_tags" in panel and not isinstance(panel["prompt_tags"], str):
        errors.append(f"{prefix}.prompt_tags: must be a string")

    if "negative_tags" in panel and not isinstance(panel["negative_tags"], str):
        errors.append(f"{prefix}.negative_tags: must be a string")

    if "pose_id" in panel and not isinstance(panel["pose_id"], str):
        errors.append(f"{prefix}.pose_id: must be a string")

    if "camera" in panel and not isinstance(panel["camera"], str):
        errors.append(f"{prefix}.camera: must be a string")

    if "sfx" in panel and not isinstance(panel["sfx"], str):
        errors.append(f"{prefix}.sfx: must be a string")

    if "speedlines" in panel and not isinstance(panel["speedlines"], bool):
        errors.append(f"{prefix}.speedlines: must be a boolean")

    if "seed" in panel and not _is_strict_int(panel["seed"]):
        errors.append(f"{prefix}.seed: must be an integer")

    if "content_rating" in panel and panel["content_rating"] not in VALID_CONTENT_RATINGS:
        errors.append(f"{prefix}.content_rating: invalid value {panel['content_rating']!r}")

    if "characters" in panel:
        chars = panel["characters"]
        if not isinstance(chars, list) or not all(isinstance(c, str) for c in chars):
            errors.append(f"{prefix}.characters: must be an array of strings")

    if "box" in panel:
        box = panel["box"]
        if not isinstance(box, list) or len(box) != 4 or not all(_is_norm_number(v) for v in box):
            errors.append(f"{prefix}.box: must be 4 numbers in 0.0..1.0")

    if "polygon" in panel:
        poly = panel["polygon"]
        if not isinstance(poly, list) or len(poly) < 3:
            errors.append(f"{prefix}.polygon: must be an array of at least 3 [x, y] points")
        else:
            for idx, pt in enumerate(poly):
                if (
                    not isinstance(pt, list)
                    or len(pt) != 2
                    or not all(_is_norm_number(v) for v in pt)
                ):
                    errors.append(f"{prefix}.polygon[{idx}]: must be 2 numbers in 0.0..1.0")

    if "speech_bubbles" in panel:
        bubbles = panel["speech_bubbles"]
        if not isinstance(bubbles, list):
            errors.append(f"{prefix}.speech_bubbles: must be an array")
        else:
            for idx, bubble in enumerate(bubbles):
                errors.extend(_validate_bubble(bubble, f"{prefix}.speech_bubbles[{idx}]"))

    return errors


def validate_storyboard_payload(sb: dict[str, Any]) -> list[str]:
    """Validate storyboard JSON payload against MangaForge schema constraints."""
    if not isinstance(sb, dict):
        return ["root: payload must be a JSON object"]

    errors: list[str] = []
    for req in ("chapter_id", "reading_order", "pages"):
        if req not in sb:
            errors.append(f"root: missing required field '{req}'")

    if "chapter_id" in sb and (
        not isinstance(sb["chapter_id"], str) or not sb["chapter_id"].strip()
    ):
        errors.append("root.chapter_id: must be a non-empty string")

    if "reading_order" in sb and sb["reading_order"] not in VALID_READING_ORDERS:
        errors.append(f"root.reading_order: invalid value {sb['reading_order']!r}")

    if "content_rating" in sb and sb["content_rating"] not in VALID_CONTENT_RATINGS:
        errors.append(f"root.content_rating: invalid value {sb['content_rating']!r}")

    pages = sb.get("pages")
    if pages is not None:
        if not isinstance(pages, list):
            errors.append("root.pages: must be an array")
        else:
            for p_idx, page in enumerate(pages):
                p_prefix = f"pages[{p_idx}]"
                if not isinstance(page, dict):
                    errors.append(f"{p_prefix}: must be an object")
                    continue
                for req in ("page_number", "layout", "panels"):
                    if req not in page:
                        errors.append(f"{p_prefix}: missing required field '{req}'")
                if "page_number" in page and not _is_strict_int(page["page_number"]):
                    errors.append(f"{p_prefix}.page_number: must be an integer")
                if "layout" in page and page["layout"] not in VALID_LAYOUTS:
                    errors.append(f"{p_prefix}.layout: invalid value {page['layout']!r}")
                if "panels" in page:
                    panels = page["panels"]
                    if not isinstance(panels, list):
                        errors.append(f"{p_prefix}.panels: must be an array")
                    else:
                        for pan_idx, panel in enumerate(panels):
                            errors.extend(_validate_panel(panel, f"{p_prefix}.panels[{pan_idx}]"))

    return errors


VALID_REROLL_MODES = frozenset({"draft", "refine", "final"})
_REV_FILE_RE = re.compile(r"^r(\d+)\.png$")
_TRANSIENT_PAGE_KEYS = frozenset({"nemu_hash", "layout_hash", "gate_a", "gate_b", "revisions"})
_TRANSIENT_ROOT_KEYS = frozenset(
    {"nemu_approval", "draft_approval", "page_approval", "nemu_hash", "layout_hash"}
)


@dataclass
class ReviewerContext:
    """Shared configuration and synchronization state for the reviewer HTTP server."""

    storyboard_path: Path
    panels_dir: Path
    pages_dir: Path
    mock: bool = False
    comfy_server: str | None = None
    registry_path: Path | None = None
    workspace_dir: Path = field(default_factory=lambda: Path("."))
    drafts_dir: Path | None = None
    draft_pages_dir: Path | None = None
    chapter_out_dir: Path | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        if self.chapter_out_dir is None:
            self.chapter_out_dir = self.storyboard_path.parent
        if self.drafts_dir is None:
            self.drafts_dir = self.chapter_out_dir / "drafts"
        if self.draft_pages_dir is None:
            self.draft_pages_dir = self.chapter_out_dir / "draft_pages"


class _ReviewerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        context: ReviewerContext,
    ) -> None:
        self.context = context
        super().__init__(server_address, request_handler_class)


def _page_filename(page_number: int) -> str:
    return f"page_{page_number:02d}.png"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, payload: Any) -> None:
    content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    _atomic_write_bytes(path, content.encode("utf-8"))


def _mode_base_dir(ctx: ReviewerContext, render_mode: str) -> Path:
    if render_mode == "draft":
        assert ctx.drafts_dir is not None
        return ctx.drafts_dir
    return ctx.panels_dir


def _list_revisions(base_dir: Path, panel_id: str, mode: str) -> list[dict[str, Any]]:
    rev_dir = base_dir / panel_id
    if not rev_dir.is_dir():
        return []
    active_png = base_dir / f"{panel_id}.png"
    active_sha = pipeline_core.sha256_file(active_png) if active_png.is_file() else None
    entries: list[tuple[int, dict[str, Any]]] = []
    for png_path in rev_dir.iterdir():
        if not png_path.is_file():
            continue
        match = _REV_FILE_RE.fullmatch(png_path.name)
        if not match:
            continue
        rev_num = int(match.group(1))
        meta_path = rev_dir / f"r{rev_num:02d}.json"
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                raw_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if isinstance(raw_meta, dict):
                    meta = raw_meta
            except (OSError, json.JSONDecodeError):
                meta = {}
        sha = pipeline_core.sha256_file(png_path)
        entries.append(
            (
                rev_num,
                {
                    "revision": rev_num,
                    "filename": png_path.name,
                    "mode": mode,
                    "sha256": sha,
                    "selected": active_sha is not None and sha == active_sha,
                    "seed": meta.get("seed"),
                    "pose_id": meta.get("pose_id"),
                    "created_at": meta.get("created_at"),
                },
            )
        )
    entries.sort(key=lambda item: item[0])
    return [item[1] for item in entries]


def _next_revision_number(rev_dir: Path) -> int:
    if not rev_dir.is_dir():
        return 1
    max_rev = 0
    for path in rev_dir.iterdir():
        if not path.is_file():
            continue
        match = _REV_FILE_RE.fullmatch(path.name)
        if match:
            max_rev = max(max_rev, int(match.group(1)))
    return max_rev + 1


def _snapshot_active_if_untracked(
    base_dir: Path,
    panel_id: str,
    panel_data: dict[str, Any],
    mode: str,
) -> None:
    active_png = base_dir / f"{panel_id}.png"
    rev_dir = base_dir / panel_id
    if not active_png.is_file() or _next_revision_number(rev_dir) > 1:
        return
    png_bytes = active_png.read_bytes()
    rev_path = rev_dir / "r01.png"
    meta_path = rev_dir / "r01.json"
    _atomic_write_bytes(rev_path, png_bytes)
    _atomic_write_json(
        meta_path,
        {
            "revision": 1,
            "panel_id": panel_id,
            "mode": mode,
            "seed": panel_data.get("seed"),
            "pose_id": panel_data.get("pose_id"),
            "prompt_tags": panel_data.get("prompt_tags"),
            "sha256": pipeline_core.sha256_bytes(png_bytes),
            "created_at": pipeline_core._utc_now_iso(),
        },
    )


def _save_revision(
    base_dir: Path,
    panel_id: str,
    png_bytes: bytes,
    *,
    mode: str,
    seed: int | None,
    pose_id: Any,
    prompt_tags: Any,
) -> tuple[int, Path, str]:
    rev_dir = base_dir / panel_id
    rev_num = _next_revision_number(rev_dir)
    rev_path = rev_dir / f"r{rev_num:02d}.png"
    meta_path = rev_dir / f"r{rev_num:02d}.json"
    sha = pipeline_core.sha256_bytes(png_bytes)
    _atomic_write_bytes(rev_path, png_bytes)
    _atomic_write_json(
        meta_path,
        {
            "revision": rev_num,
            "panel_id": panel_id,
            "mode": mode,
            "seed": seed,
            "pose_id": pose_id,
            "prompt_tags": prompt_tags,
            "sha256": sha,
            "created_at": pipeline_core._utc_now_iso(),
        },
    )
    return rev_num, rev_path, sha


def _strip_transient_storyboard_fields(sb: dict[str, Any]) -> dict[str, Any]:
    cleaned = copy.deepcopy(sb)
    for key in _TRANSIENT_ROOT_KEYS:
        cleaned.pop(key, None)
    for page in cleaned.get("pages", []):
        if not isinstance(page, dict):
            continue
        for key in _TRANSIENT_PAGE_KEYS:
            page.pop(key, None)
        for gate_key in ("nemu_approval", "draft_approval", "page_approval"):
            if gate_key in page and isinstance(page[gate_key], dict):
                page[gate_key] = bool(page[gate_key].get("approved")) or None
    return cleaned


def _sync_page_approval_flags(ctx: ReviewerContext, page: dict[str, Any]) -> None:
    assert ctx.chapter_out_dir is not None
    pnum = int(page["page_number"])
    ok_a, _ = pipeline_core.check_gate_a(ctx.chapter_out_dir, pnum, page)
    ok_b, _ = pipeline_core.check_gate_b(ctx.chapter_out_dir, pnum, page)
    page["nemu_approval"] = True if ok_a else None
    page["draft_approval"] = True if ok_b else None
    page["page_approval"] = True if ok_b else None


def _enrich_storyboard_for_get(ctx: ReviewerContext, sb: dict[str, Any]) -> dict[str, Any]:
    assert ctx.chapter_out_dir is not None
    assert ctx.drafts_dir is not None
    enriched = copy.deepcopy(sb)
    pages = [p for p in enriched.get("pages", []) if isinstance(p, dict)]
    for pg in pages:
        pnum = int(pg["page_number"])
        nemu_hash = pipeline_core.compute_nemu_hash(pg)
        layout_hash = pipeline_core.compute_layout_hash(pg)
        ok_a, reason_a = pipeline_core.check_gate_a(ctx.chapter_out_dir, pnum, pg)
        ok_b, reason_b = pipeline_core.check_gate_b(ctx.chapter_out_dir, pnum, pg)
        rec = pipeline_core.load_page_approval(ctx.chapter_out_dir, pnum)
        pg["nemu_approval"] = True if ok_a else None
        pg["draft_approval"] = True if ok_b else None
        pg["page_approval"] = True if ok_b else None
        pg["nemu_hash"] = nemu_hash
        pg["layout_hash"] = layout_hash
        pg["gate_a"] = {
            "approved": ok_a,
            "reason": reason_a,
            "record": rec.get("nemu_approval"),
        }
        pg["gate_b"] = {
            "approved": ok_b,
            "reason": reason_b,
            "record": rec.get("page_approval") or rec.get("draft_approval"),
        }
        revs: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for panel in pg.get("panels", []):
            if not isinstance(panel, dict) or not panel.get("panel_id"):
                continue
            pid = str(panel["panel_id"])
            revs[pid] = {
                "draft": _list_revisions(ctx.drafts_dir, pid, "draft"),
                "final": _list_revisions(ctx.panels_dir, pid, "final"),
            }
        pg["revisions"] = revs

    if pages:
        enriched["nemu_approval"] = all(p.get("nemu_approval") is True for p in pages) or None
        enriched["draft_approval"] = all(p.get("draft_approval") is True for p in pages) or None
        enriched["page_approval"] = all(p.get("page_approval") is True for p in pages) or None
        enriched["nemu_hash"] = pages[0]["nemu_hash"]
        enriched["layout_hash"] = pages[0]["layout_hash"]
    else:
        enriched["nemu_approval"] = None
        enriched["draft_approval"] = None
        enriched["page_approval"] = None
        enriched["nemu_hash"] = None
        enriched["layout_hash"] = None
    return enriched


def _all_page_panels_exist(page: dict[str, Any], source_dir: Path) -> bool:
    panel_ids = [
        str(p["panel_id"])
        for p in page.get("panels", [])
        if isinstance(p, dict) and p.get("panel_id")
    ]
    return bool(panel_ids) and all((source_dir / f"{pid}.png").is_file() for pid in panel_ids)


def _compose_pages_locked(
    ctx: ReviewerContext,
    storyboard: dict[str, Any],
    only_missing: bool = False,
) -> list[str]:
    assert ctx.drafts_dir is not None
    assert ctx.draft_pages_dir is not None
    composed: list[str] = []
    for page in storyboard.get("pages", []):
        pnum = int(page["page_number"])
        filename = _page_filename(pnum)
        out_path = ctx.pages_dir / filename
        if ctx.mock or _all_page_panels_exist(page, ctx.panels_dir):
            if not (only_missing and out_path.is_file()):
                manga_compositor.compose_page(page, ctx.panels_dir, out_path, mock=ctx.mock)
            composed.append(filename)
        if _all_page_panels_exist(page, ctx.drafts_dir):
            draft_out = ctx.draft_pages_dir / filename
            if not (only_missing and draft_out.is_file()):
                ctx.draft_pages_dir.mkdir(parents=True, exist_ok=True)
                manga_compositor.compose_page(page, ctx.drafts_dir, draft_out, mock=False)
    return composed


def _safe_page_path(base_dir_arg: Path, prefix: str, raw_path: str) -> tuple[Path | None, int]:
    unquoted = urllib.parse.unquote(raw_path)
    if not unquoted.startswith(prefix):
        return None, HTTPStatus.NOT_FOUND
    rel = unquoted[len(prefix) :]
    if not rel or "\x00" in rel or "/" in rel or "\\" in rel or ".." in rel:
        return None, HTTPStatus.FORBIDDEN

    base_dir = base_dir_arg.resolve()
    candidate = (base_dir / rel).resolve()
    if not candidate.is_relative_to(base_dir) or candidate == base_dir:
        return None, HTTPStatus.FORBIDDEN
    if candidate.suffix.lower() != ".png":
        return None, HTTPStatus.FORBIDDEN
    if not candidate.is_file():
        return None, HTTPStatus.NOT_FOUND
    return candidate, HTTPStatus.OK


def _resolve_pose_index(workspace_dir: Path) -> dict[str, Any]:
    for base in (workspace_dir, PLUGIN_ROOT):
        candidate = base / "pose_bank" / "pose_index.json"
        if candidate.is_file():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    return {"poses": []}


def _next_seed(previous: Any) -> int:
    prev_int = int(previous) if _is_strict_int(previous) else None
    for _ in range(8):
        candidate = secrets.randbelow(0x7FFFFFFE) + 1
        if candidate != prev_int:
            return candidate
    return 1 if prev_int != 1 else 2


class ReviewerRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for MangaForge Web Reviewer endpoints."""

    server: _ReviewerHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: object) -> None:
        logger.debug("%s - %s", self.address_string(), format % args)

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _read_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            return None, "Missing Content-Length header"
        try:
            length = int(raw_len)
        except ValueError:
            return None, "Invalid Content-Length header"
        if length < 0 or length > MAX_JSON_BODY_BYTES:
            return None, "Request body size out of allowed range"

        raw_bytes = self.rfile.read(length)
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"Invalid JSON payload: {exc}"
        if not isinstance(parsed, dict):
            return None, "JSON payload must be an object"
        return parsed, None

    def do_GET(self) -> None:
        parsed_url = urllib.parse.urlsplit(self.path)
        path = parsed_url.path

        if path in {"/", "/index.html"}:
            if not REVIEWER_HTML_PATH.is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": "web/reviewer.html not found"},
                )
                return
            self._send_bytes(
                HTTPStatus.OK,
                REVIEWER_HTML_PATH.read_bytes(),
                "text/html; charset=utf-8",
            )
            return

        if path == "/api/storyboard":
            ctx = self.server.context
            with ctx.lock:
                if not ctx.storyboard_path.is_file():
                    self._send_json(
                        HTTPStatus.NOT_FOUND,
                        {"ok": False, "error": f"Storyboard not found: {ctx.storyboard_path}"},
                    )
                    return
                data = json.loads(ctx.storyboard_path.read_text(encoding="utf-8"))
                enriched = _enrich_storyboard_for_get(ctx, data)
            self._send_json(HTTPStatus.OK, enriched)
            return

        if path == "/api/poses":
            poses = _resolve_pose_index(self.server.context.workspace_dir)
            self._send_json(HTTPStatus.OK, poses)
            return

        if path == "/api/revisions":
            qs = urllib.parse.parse_qs(parsed_url.query)
            panel_id = (qs.get("panel_id") or [""])[0].strip()
            mode = (qs.get("mode") or ["draft"])[0].strip()
            if not panel_id or mode not in VALID_REROLL_MODES:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Invalid panel_id or mode"},
                )
                return
            ctx = self.server.context
            base_dir = _mode_base_dir(ctx, mode)
            with ctx.lock:
                revs = _list_revisions(base_dir, panel_id, mode)
            self._send_json(HTTPStatus.OK, {"ok": True, "panel_id": panel_id, "revisions": revs})
            return

        if path.startswith("/pages/"):
            target, status = _safe_page_path(self.server.context.pages_dir, "/pages/", path)
            if target is None:
                self._send_json(status, {"ok": False, "error": "Forbidden or page not found"})
                return
            self._send_bytes(HTTPStatus.OK, target.read_bytes(), "image/png")
            return

        if path.startswith("/draft-pages/"):
            assert self.server.context.draft_pages_dir is not None
            target, status = _safe_page_path(
                self.server.context.draft_pages_dir, "/draft-pages/", path
            )
            if target is None:
                self._send_json(status, {"ok": False, "error": "Forbidden or page not found"})
                return
            self._send_bytes(HTTPStatus.OK, target.read_bytes(), "image/png")
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        parsed_url = urllib.parse.urlsplit(self.path)
        path = parsed_url.path

        if path == "/api/storyboard":
            self._handle_save_storyboard()
            return

        if path == "/api/reroll":
            self._handle_reroll()
            return

        if path == "/api/approve":
            self._handle_approve()
            return

        if path == "/api/select-revision":
            self._handle_select_revision()
            return

        if path == "/api/refine":
            self._handle_refine()
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

    def _handle_save_storyboard(self) -> None:
        payload, err = self._read_json_body()
        if payload is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "errors": [err or "Bad request"]})
            return

        clean_payload = _strip_transient_storyboard_fields(payload)
        errors = validate_storyboard_payload(clean_payload)
        if errors:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "errors": errors})
            return

        ctx = self.server.context
        assert ctx.chapter_out_dir is not None
        with ctx.lock:
            old_by_num: dict[int, dict[str, Any]] = {}
            if ctx.storyboard_path.is_file():
                try:
                    old_sb = json.loads(ctx.storyboard_path.read_text(encoding="utf-8"))
                    if isinstance(old_sb, dict):
                        old_by_num = {
                            int(p["page_number"]): p
                            for p in old_sb.get("pages", [])
                            if isinstance(p, dict) and "page_number" in p
                        }
                except (OSError, json.JSONDecodeError, ValueError):
                    old_by_num = {}

            for new_pg in clean_payload.get("pages", []):
                if not isinstance(new_pg, dict) or "page_number" not in new_pg:
                    continue
                pnum = int(new_pg["page_number"])
                old_pg = old_by_num.get(pnum)
                if old_pg is not None:
                    change_kind = pipeline_core.classify_storyboard_change(old_pg, new_pg)
                    if change_kind != "none":
                        pipeline_core.invalidate_approvals(ctx.chapter_out_dir, pnum, change_kind)
                _sync_page_approval_flags(ctx, new_pg)

            _atomic_write_json(ctx.storyboard_path, clean_payload)
            pages = _compose_pages_locked(ctx, clean_payload, only_missing=False)

        self._send_json(HTTPStatus.OK, {"ok": True, "pages": pages})

    def _handle_reroll(self) -> None:
        payload, err = self._read_json_body()
        if payload is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": err or "Bad request"})
            return

        panel_id = payload.get("panel_id")
        if not isinstance(panel_id, str) or not panel_id.strip():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "panel_id must be a non-empty string"},
            )
            return

        if "pose_id" in payload and not isinstance(payload["pose_id"], str):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "pose_id must be str"})
            return
        if "prompt_tags" in payload and not isinstance(payload["prompt_tags"], str):
            self._send_json(
                HTTPStatus.BAD_REQUEST, {"ok": False, "error": "prompt_tags must be str"}
            )
            return
        if (
            "seed" in payload
            and payload["seed"] is not None
            and not _is_strict_int(payload["seed"])
        ):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "seed must be int"})
            return

        has_explicit_mode_or_select = ("mode" in payload) or ("select" in payload)
        render_mode = str(payload.get("mode", "final"))
        if render_mode not in VALID_REROLL_MODES:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": f"mode must be one of {sorted(VALID_REROLL_MODES)}"},
            )
            return
        select_flag = payload.get("select", True)
        if not isinstance(select_flag, bool):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "select must be bool"})
            return

        ctx = self.server.context
        assert ctx.chapter_out_dir is not None
        assert ctx.drafts_dir is not None
        assert ctx.draft_pages_dir is not None

        with ctx.lock:
            if not ctx.storyboard_path.is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": f"Storyboard not found: {ctx.storyboard_path}"},
                )
                return

            sb = json.loads(ctx.storyboard_path.read_text(encoding="utf-8"))
            target_page: dict[str, Any] | None = None
            target_panel: dict[str, Any] | None = None
            for page in sb.get("pages", []):
                for panel in page.get("panels", []):
                    if panel.get("panel_id") == panel_id:
                        target_page = page
                        target_panel = panel
                        break
                if target_panel is not None:
                    break

            if target_page is None or target_panel is None:
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": f"Panel {panel_id!r} not found"},
                )
                return

            pnum = int(target_page["page_number"])
            if render_mode == "refine":
                ok_b, reason_b = pipeline_core.check_gate_b(ctx.chapter_out_dir, pnum, target_page)
                if not ok_b:
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {"ok": False, "error": f"Refine blocked at Gate B: {reason_b}"},
                    )
                    return

            candidate_pose = (
                payload["pose_id"] if "pose_id" in payload else target_panel.get("pose_id")
            )
            candidate_tags = (
                payload["prompt_tags"]
                if "prompt_tags" in payload
                else target_panel.get("prompt_tags")
            )
            chosen_seed = (
                int(payload["seed"])
                if payload.get("seed") is not None
                else _next_seed(target_panel.get("seed"))
            )

            staged_sb = copy.deepcopy(sb)
            staged_panel: dict[str, Any] | None = None
            for pg in staged_sb.get("pages", []):
                for pan in pg.get("panels", []):
                    if pan.get("panel_id") == panel_id:
                        if candidate_pose is not None:
                            pan["pose_id"] = candidate_pose
                        if candidate_tags is not None:
                            pan["prompt_tags"] = candidate_tags
                        pan["seed"] = chosen_seed
                        staged_panel = pan
                        break
                if staged_panel is not None:
                    break

            target_base_dir = _mode_base_dir(ctx, render_mode)
            target_base_dir.mkdir(parents=True, exist_ok=True)
            _snapshot_active_if_untracked(target_base_dir, panel_id, target_panel, render_mode)

            is_live = bool(ctx.comfy_server) and not ctx.mock
            png_bytes: bytes | None = None
            if is_live:
                assert ctx.comfy_server is not None
                with tempfile.TemporaryDirectory(prefix="mf_reroll_") as tmp_dir_str:
                    tmp_dir = Path(tmp_dir_str)
                    staged_sb_path = tmp_dir / "storyboard.json"
                    staging_out_dir = tmp_dir / "out"
                    staging_out_dir.mkdir(parents=True, exist_ok=True)
                    _atomic_write_json(staged_sb_path, staged_sb)
                    try:
                        comfy_client.render_storyboard(
                            storyboard_path=staged_sb_path,
                            server_url=ctx.comfy_server,
                            registry_path=ctx.registry_path,
                            workspace_dir=ctx.workspace_dir,
                            out_dir=staging_out_dir,
                            panel_id_filter=panel_id,
                            seed_override=chosen_seed,
                            mode=render_mode,
                            drafts_dir=staging_out_dir
                            if render_mode == "draft"
                            else ctx.drafts_dir,
                        )
                    except Exception as exc:
                        self._send_json(
                            HTTPStatus.BAD_GATEWAY,
                            {"ok": False, "error": f"ComfyUI reroll failed: {exc}"},
                        )
                        return

                    staged_png = staging_out_dir / f"{panel_id}.png"
                    if not staged_png.is_file():
                        self._send_json(
                            HTTPStatus.BAD_GATEWAY,
                            {"ok": False, "error": "ComfyUI reroll produced no output PNG"},
                        )
                        return
                    try:
                        png_bytes = staged_png.read_bytes()
                        with Image.open(io.BytesIO(png_bytes)) as img:
                            img.verify()
                    except Exception as exc:
                        self._send_json(
                            HTTPStatus.BAD_GATEWAY,
                            {"ok": False, "error": f"ComfyUI reroll produced invalid PNG: {exc}"},
                        )
                        return
                conn_mode = "live"
            else:
                conn_mode = "mock"
                if staged_panel is not None and has_explicit_mode_or_select:
                    mock_img = manga_compositor.draw_mock_panel(staged_panel, 320, 320)
                    buf = io.BytesIO()
                    mock_img.save(buf, format="PNG")
                    png_bytes = buf.getvalue()

            rev_num: int | None = None
            rev_path: Path | None = None
            if png_bytes is not None:
                rev_num, rev_path, _ = _save_revision(
                    target_base_dir,
                    panel_id,
                    png_bytes,
                    mode=render_mode,
                    seed=chosen_seed,
                    pose_id=candidate_pose,
                    prompt_tags=candidate_tags,
                )

            if select_flag:
                if png_bytes is not None:
                    _atomic_write_bytes(target_base_dir / f"{panel_id}.png", png_bytes)

                old_page = copy.deepcopy(target_page)
                if candidate_pose is not None:
                    target_panel["pose_id"] = candidate_pose
                if candidate_tags is not None:
                    target_panel["prompt_tags"] = candidate_tags
                target_panel["seed"] = chosen_seed

                change_kind = pipeline_core.classify_storyboard_change(old_page, target_page)
                if change_kind != "none":
                    pipeline_core.invalidate_approvals(ctx.chapter_out_dir, pnum, change_kind)
                elif is_live:
                    pipeline_core.invalidate_approvals(ctx.chapter_out_dir, pnum, "dialogue_only")
                _sync_page_approval_flags(ctx, target_page)
                _atomic_write_json(ctx.storyboard_path, sb)

                if render_mode == "draft":
                    if ctx.mock or _all_page_panels_exist(target_page, ctx.drafts_dir):
                        ctx.draft_pages_dir.mkdir(parents=True, exist_ok=True)
                        draft_page_out = ctx.draft_pages_dir / _page_filename(pnum)
                        manga_compositor.compose_page(
                            target_page, ctx.drafts_dir, draft_page_out, mock=ctx.mock
                        )
                elif ctx.mock or _all_page_panels_exist(target_page, ctx.panels_dir):
                    out_path = ctx.pages_dir / _page_filename(pnum)
                    manga_compositor.compose_page(
                        target_page, ctx.panels_dir, out_path, mock=ctx.mock
                    )

        if not has_explicit_mode_or_select:
            self._send_json(
                HTTPStatus.OK,
                {"ok": True, "panel_id": panel_id, "seed": chosen_seed, "mode": conn_mode},
            )
            return

        rel_source = None
        if rev_path is not None:
            rel_source = (
                str(rev_path.relative_to(ctx.chapter_out_dir))
                if rev_path.is_relative_to(ctx.chapter_out_dir)
                else str(rev_path)
            )
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "panel_id": panel_id,
                "seed": chosen_seed,
                "mode": conn_mode,
                "render_mode": render_mode,
                "revision": rev_num,
                "selected": select_flag,
                "source_png": rel_source,
            },
        )

    def _handle_approve(self) -> None:
        payload, err = self._read_json_body()
        if payload is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": err or "Bad request"})
            return

        raw_gate = str(payload.get("gate", "")).strip().lower()
        if raw_gate in {"nemu", "a", "gate_a"}:
            gate = "nemu"
        elif raw_gate in {"draft", "b", "gate_b", "page"}:
            gate = "draft"
        else:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "gate must be 'nemu' (Gate A) or 'draft' (Gate B)"},
            )
            return

        ctx = self.server.context
        assert ctx.chapter_out_dir is not None
        assert ctx.drafts_dir is not None
        assert ctx.draft_pages_dir is not None

        with ctx.lock:
            if not ctx.storyboard_path.is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": f"Storyboard not found: {ctx.storyboard_path}"},
                )
                return

            sb = json.loads(ctx.storyboard_path.read_text(encoding="utf-8"))
            pages = [p for p in sb.get("pages", []) if isinstance(p, dict)]
            if not pages:
                self._send_json(
                    HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Storyboard has no pages"}
                )
                return

            req_page_num = payload.get("page_number")
            if req_page_num is None:
                target_page = pages[0]
            else:
                if not _is_strict_int(req_page_num):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"ok": False, "error": "page_number must be an integer"},
                    )
                    return
                matched = [p for p in pages if int(p["page_number"]) == int(req_page_num)]
                if not matched:
                    self._send_json(
                        HTTPStatus.NOT_FOUND,
                        {"ok": False, "error": f"Page {req_page_num} not found"},
                    )
                    return
                target_page = matched[0]

            pnum = int(target_page["page_number"])
            approved_by = str(payload.get("approved_by", "user"))
            notes = str(payload.get("notes", ""))

            if gate == "nemu":
                rec = pipeline_core.approve_gate_a(
                    ctx.chapter_out_dir,
                    pnum,
                    target_page,
                    chapter_id=str(sb.get("chapter_id", "")),
                    approved_by=approved_by,
                    notes=notes,
                )
                target_page["nemu_approval"] = True
                _atomic_write_json(ctx.storyboard_path, sb)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "gate": "nemu",
                        "page_number": pnum,
                        "nemu_sha256": rec["nemu_approval"]["nemu_sha256"],
                        "approval": rec,
                    },
                )
                return

            ok_a, reason_a = pipeline_core.check_gate_a(ctx.chapter_out_dir, pnum, target_page)
            if not ok_a:
                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": reason_a})
                return

            raw_sources = payload.get("approved_sources")
            approved_sources: dict[str, str | Path | dict[str, Any]] = {}
            if isinstance(raw_sources, dict):
                for key, val in raw_sources.items():
                    approved_sources[str(key)] = val
            else:
                for panel in target_page.get("panels", []):
                    if not isinstance(panel, dict) or not panel.get("panel_id"):
                        continue
                    pid = str(panel["panel_id"])
                    draft_png = ctx.drafts_dir / f"{pid}.png"
                    if draft_png.is_relative_to(ctx.chapter_out_dir):
                        approved_sources[pid] = str(draft_png.relative_to(ctx.chapter_out_dir))
                    else:
                        approved_sources[pid] = str(draft_png)

            composed_draft = ctx.draft_pages_dir / _page_filename(pnum)
            try:
                rec = pipeline_core.approve_gate_b(
                    ctx.chapter_out_dir,
                    pnum,
                    target_page,
                    approved_sources,
                    approved_by=approved_by,
                    composed_draft_path=composed_draft if composed_draft.is_file() else None,
                    notes=notes,
                )
            except (FileNotFoundError, ValueError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            target_page["draft_approval"] = True
            target_page["page_approval"] = True
            _atomic_write_json(ctx.storyboard_path, sb)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "gate": "draft",
                    "page_number": pnum,
                    "layout_sha256": rec["approved_layout_hash"],
                    "approval": rec,
                },
            )

    def _handle_select_revision(self) -> None:
        payload, err = self._read_json_body()
        if payload is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": err or "Bad request"})
            return

        panel_id = payload.get("panel_id")
        revision = payload.get("revision")
        if not isinstance(panel_id, str) or not panel_id.strip():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "panel_id must be a non-empty string"},
            )
            return
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "revision must be a positive integer"},
            )
            return

        target_mode = str(payload.get("mode", "draft"))
        if target_mode not in VALID_REROLL_MODES:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": f"mode must be one of {sorted(VALID_REROLL_MODES)}"},
            )
            return

        ctx = self.server.context
        assert ctx.chapter_out_dir is not None
        assert ctx.drafts_dir is not None
        assert ctx.draft_pages_dir is not None

        with ctx.lock:
            if not ctx.storyboard_path.is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": f"Storyboard not found: {ctx.storyboard_path}"},
                )
                return

            sb = json.loads(ctx.storyboard_path.read_text(encoding="utf-8"))
            target_page: dict[str, Any] | None = None
            target_panel: dict[str, Any] | None = None
            for page in sb.get("pages", []):
                for panel in page.get("panels", []):
                    if panel.get("panel_id") == panel_id:
                        target_page = page
                        target_panel = panel
                        break
                if target_panel is not None:
                    break

            if target_page is None or target_panel is None:
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": f"Panel {panel_id!r} not found"},
                )
                return

            base_dir = _mode_base_dir(ctx, target_mode)
            rev_num = revision
            rev_path = base_dir / panel_id / f"r{rev_num:02d}.png"
            if not rev_path.is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": f"Revision r{rev_num:02d} not found for {panel_id}"},
                )
                return

            png_bytes = rev_path.read_bytes()
            _atomic_write_bytes(base_dir / f"{panel_id}.png", png_bytes)

            old_page = copy.deepcopy(target_page)
            meta_path = base_dir / panel_id / f"r{rev_num:02d}.json"
            if meta_path.is_file():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    if isinstance(meta, dict):
                        if meta.get("seed") is not None:
                            target_panel["seed"] = int(meta["seed"])
                        if meta.get("pose_id") is not None:
                            target_panel["pose_id"] = str(meta["pose_id"])
                        if meta.get("prompt_tags") is not None:
                            target_panel["prompt_tags"] = str(meta["prompt_tags"])
                except (OSError, json.JSONDecodeError, ValueError):
                    pass

            pnum = int(target_page["page_number"])
            change_kind = pipeline_core.classify_storyboard_change(old_page, target_page)
            if change_kind != "none":
                pipeline_core.invalidate_approvals(ctx.chapter_out_dir, pnum, change_kind)
            else:
                pipeline_core.invalidate_approvals(ctx.chapter_out_dir, pnum, "dialogue_only")
            _sync_page_approval_flags(ctx, target_page)
            _atomic_write_json(ctx.storyboard_path, sb)

            if target_mode == "draft":
                if ctx.mock or _all_page_panels_exist(target_page, ctx.drafts_dir):
                    ctx.draft_pages_dir.mkdir(parents=True, exist_ok=True)
                    manga_compositor.compose_page(
                        target_page,
                        ctx.drafts_dir,
                        ctx.draft_pages_dir / _page_filename(pnum),
                        mock=ctx.mock,
                    )
            elif ctx.mock or _all_page_panels_exist(target_page, ctx.panels_dir):
                manga_compositor.compose_page(
                    target_page,
                    ctx.panels_dir,
                    ctx.pages_dir / _page_filename(pnum),
                    mock=ctx.mock,
                )

            source_sha = pipeline_core.sha256_bytes(png_bytes)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "panel_id": panel_id,
                "revision": rev_num,
                "mode": target_mode,
                "source_sha256": source_sha,
            },
        )

    def _handle_refine(self) -> None:
        payload, err = self._read_json_body()
        if payload is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": err or "Bad request"})
            return

        panel_id = payload.get("panel_id")
        if panel_id is not None and (not isinstance(panel_id, str) or not panel_id.strip()):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "panel_id must be a non-empty string"},
            )
            return

        ctx = self.server.context
        assert ctx.chapter_out_dir is not None
        assert ctx.drafts_dir is not None

        with ctx.lock:
            if not ctx.storyboard_path.is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "error": f"Storyboard not found: {ctx.storyboard_path}"},
                )
                return

            sb = json.loads(ctx.storyboard_path.read_text(encoding="utf-8"))
            pages = [p for p in sb.get("pages", []) if isinstance(p, dict)]
            if not pages:
                self._send_json(
                    HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Storyboard has no pages"}
                )
                return

            req_page_num = payload.get("page_number")
            if req_page_num is None:
                target_page = pages[0]
            else:
                if not _is_strict_int(req_page_num):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"ok": False, "error": "page_number must be an integer"},
                    )
                    return
                matched = [p for p in pages if int(p["page_number"]) == int(req_page_num)]
                if not matched:
                    self._send_json(
                        HTTPStatus.NOT_FOUND,
                        {"ok": False, "error": f"Page {req_page_num} not found"},
                    )
                    return
                target_page = matched[0]

            pnum = int(target_page["page_number"])
            ok_b, reason_b = pipeline_core.check_gate_b(ctx.chapter_out_dir, pnum, target_page)
            if not ok_b:
                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": reason_b})
                return

            rec = pipeline_core.load_page_approval(ctx.chapter_out_dir, pnum)
            b_rec = rec.get("page_approval") or rec.get("draft_approval") or {}
            sources = b_rec.get("approved_sources") if isinstance(b_rec, dict) else {}
            if not isinstance(sources, dict):
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"ok": False, "error": "Gate B invalid: missing approved_sources"},
                )
                return

            for panel in target_page.get("panels", []):
                if not isinstance(panel, dict):
                    continue
                pid = str(panel["panel_id"])
                if panel_id is not None and pid != panel_id:
                    continue
                entry = sources.get(pid)
                active_draft = ctx.drafts_dir / f"{pid}.png"
                if (
                    not isinstance(entry, dict)
                    or not active_draft.is_file()
                    or pipeline_core.sha256_file(active_draft) != entry.get("source_sha256")
                ):
                    self._send_json(
                        HTTPStatus.CONFLICT,
                        {
                            "ok": False,
                            "error": f"Active draft for {pid} missing or modified since Gate B",
                        },
                    )
                    return

            if ctx.mock:
                out_path = ctx.pages_dir / _page_filename(pnum)
                manga_compositor.compose_page(target_page, ctx.panels_dir, out_path, mock=True)
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "page_number": pnum, "mode": "mock", "rendered": []},
                )
                return

            if not ctx.comfy_server:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "No ComfyUI server configured for refine"},
                )
                return

            try:
                rendered = comfy_client.render_storyboard(
                    storyboard_path=ctx.storyboard_path,
                    server_url=ctx.comfy_server,
                    registry_path=ctx.registry_path,
                    workspace_dir=ctx.workspace_dir,
                    out_dir=ctx.panels_dir,
                    panel_id_filter=panel_id,
                    page_filter=pnum,
                    mode="refine",
                    drafts_dir=ctx.drafts_dir,
                )
            except Exception as exc:
                self._send_json(
                    HTTPStatus.BAD_GATEWAY,
                    {"ok": False, "error": f"ComfyUI refine failed: {exc}"},
                )
                return

            if _all_page_panels_exist(target_page, ctx.panels_dir):
                out_path = ctx.pages_dir / _page_filename(pnum)
                manga_compositor.compose_page(target_page, ctx.panels_dir, out_path, mock=False)

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "page_number": pnum,
                "mode": "live",
                "rendered": [p.name for p in rendered],
            },
        )


def create_server(
    storyboard_path: Path | str,
    panels_dir: Path | str,
    pages_dir: Path | str,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    mock: bool = False,
    comfy_server: str | None = None,
    registry_path: Path | str | None = None,
    workspace_dir: Path | str | None = None,
    drafts_dir: Path | str | None = None,
    draft_pages_dir: Path | str | None = None,
    chapter_out_dir: Path | str | None = None,
) -> ThreadingHTTPServer:
    """Create a loopback-bound ThreadingHTTPServer for MangaForge Web Reviewer."""
    validated_host = validate_loopback_host(host)
    sb_path = Path(storyboard_path)
    p_dir = Path(panels_dir)
    pg_dir = Path(pages_dir)
    pg_dir.mkdir(parents=True, exist_ok=True)
    out_dir = Path(chapter_out_dir) if chapter_out_dir is not None else sb_path.parent

    ctx = ReviewerContext(
        storyboard_path=sb_path,
        panels_dir=p_dir,
        pages_dir=pg_dir,
        mock=mock,
        comfy_server=comfy_server.strip()
        if isinstance(comfy_server, str) and comfy_server
        else None,
        registry_path=Path(registry_path) if registry_path is not None else None,
        workspace_dir=Path(workspace_dir).resolve() if workspace_dir is not None else Path.cwd(),
        drafts_dir=Path(drafts_dir) if drafts_dir is not None else out_dir / "drafts",
        draft_pages_dir=Path(draft_pages_dir)
        if draft_pages_dir is not None
        else out_dir / "draft_pages",
        chapter_out_dir=out_dir,
    )

    if sb_path.is_file():
        sb_data = json.loads(sb_path.read_text(encoding="utf-8"))
        with ctx.lock:
            _compose_pages_locked(ctx, sb_data, only_missing=True)

    return _ReviewerHTTPServer((validated_host, port), ReviewerRequestHandler, ctx)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Start the MangaForge Level 2 Web Reviewer server."
    )
    parser.add_argument("storyboard", type=Path, help="Path to storyboard.json")
    parser.add_argument(
        "--panels-dir",
        type=Path,
        default=None,
        help="Directory with panel PNGs (default: <storyboard_dir>/panels)",
    )
    parser.add_argument(
        "--pages-dir",
        type=Path,
        default=None,
        help="Directory with composed page PNGs (default: <storyboard_dir>/pages)",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Loopback bind host (127.0.0.1 or localhost, default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Port to listen on (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock panel rendering instead of calling ComfyUI",
    )
    parser.add_argument(
        "--server",
        dest="comfy_server",
        default=os.environ.get("KAGGLE_COMFY_URL") or None,
        help="Optional ComfyUI tunnel URL for live panel re-rolls (default: $KAGGLE_COMFY_URL)",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=None,
        help="Optional path to .mangaforge/characters/registry.json",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("."),
        help="Story workspace directory (default: .)",
    )
    return parser


def _resolve_user_path(path: Path, base_dir: Path) -> Path:
    return path if path.is_absolute() else (base_dir / path).resolve()


def _resolve_input_path(path: Path, workspace_dir: Path) -> Path:
    if path.is_absolute():
        return path
    ws_candidate = (workspace_dir / path).resolve()
    if ws_candidate.exists():
        return ws_candidate
    cwd_candidate = (Path.cwd() / path).resolve()
    if cwd_candidate.exists():
        return cwd_candidate
    return ws_candidate


def main() -> None:
    """CLI entry point for MangaForge Web Reviewer."""
    args = _build_parser().parse_args()
    workspace_dir = _resolve_user_path(args.workspace, Path.cwd())
    storyboard_path = _resolve_input_path(args.storyboard, workspace_dir)
    sb_dir = storyboard_path.parent
    panels_dir = (
        _resolve_user_path(args.panels_dir, workspace_dir)
        if args.panels_dir is not None
        else sb_dir / "panels"
    )
    pages_dir = (
        _resolve_user_path(args.pages_dir, workspace_dir)
        if args.pages_dir is not None
        else sb_dir / "pages"
    )
    registry_path = (
        _resolve_input_path(args.registry, workspace_dir) if args.registry is not None else None
    )

    server = create_server(
        storyboard_path=storyboard_path,
        panels_dir=panels_dir,
        pages_dir=pages_dir,
        host=args.host,
        port=args.port,
        mock=args.mock,
        comfy_server=args.comfy_server,
        registry_path=registry_path,
        workspace_dir=workspace_dir,
    )
    bound_host, bound_port = server.server_address[:2]
    host_display = bound_host.decode("utf-8") if isinstance(bound_host, bytes) else bound_host
    print(f"MangaForge Web Reviewer listening on http://{host_display}:{bound_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down MangaForge Web Reviewer...")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
