#!/usr/bin/env python3
"""
Local HTTP Server for MangaForge Web Reviewer (Level 2).
Strictly binds to loopback (127.0.0.1 / localhost), serves web/reviewer.html,
validates and saves storyboard edits, triggers single-panel ComfyUI re-rolls,
and re-composes B5 manga pages via manga_compositor.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import secrets
import threading
import urllib.parse
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import comfy_client
    import manga_compositor
else:
    try:
        from scripts import comfy_client, manga_compositor
    except ImportError:
        import comfy_client
        import manga_compositor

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
    lock: threading.Lock = field(default_factory=threading.Lock)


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


def _compose_pages_locked(
    ctx: ReviewerContext,
    storyboard: dict[str, Any],
    only_missing: bool = False,
) -> list[str]:
    composed: list[str] = []
    for page in storyboard.get("pages", []):
        pnum = int(page["page_number"])
        filename = _page_filename(pnum)
        out_path = ctx.pages_dir / filename
        if only_missing and out_path.is_file():
            composed.append(filename)
            continue
        manga_compositor.compose_page(page, ctx.panels_dir, out_path, mock=ctx.mock)
        composed.append(filename)
    return composed


def _safe_page_path(pages_dir: Path, raw_path: str) -> tuple[Path | None, int]:
    unquoted = urllib.parse.unquote(raw_path)
    if not unquoted.startswith("/pages/"):
        return None, HTTPStatus.NOT_FOUND
    rel = unquoted[len("/pages/") :]
    if not rel or "\x00" in rel or "/" in rel or "\\" in rel or ".." in rel:
        return None, HTTPStatus.FORBIDDEN

    base_dir = pages_dir.resolve()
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
            self._send_json(HTTPStatus.OK, data)
            return

        if path == "/api/poses":
            poses = _resolve_pose_index(self.server.context.workspace_dir)
            self._send_json(HTTPStatus.OK, poses)
            return

        if path.startswith("/pages/"):
            target, status = _safe_page_path(self.server.context.pages_dir, path)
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

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

    def _handle_save_storyboard(self) -> None:
        payload, err = self._read_json_body()
        if payload is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "errors": [err or "Bad request"]})
            return

        errors = validate_storyboard_payload(payload)
        if errors:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "errors": errors})
            return

        ctx = self.server.context
        with ctx.lock:
            ctx.storyboard_path.parent.mkdir(parents=True, exist_ok=True)
            ctx.storyboard_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            pages = _compose_pages_locked(ctx, payload, only_missing=False)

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

        ctx = self.server.context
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

            if "pose_id" in payload:
                target_panel["pose_id"] = payload["pose_id"]
            if "prompt_tags" in payload:
                target_panel["prompt_tags"] = payload["prompt_tags"]

            chosen_seed = (
                int(payload["seed"])
                if payload.get("seed") is not None
                else _next_seed(target_panel.get("seed"))
            )
            target_panel["seed"] = chosen_seed

            ctx.storyboard_path.write_text(
                json.dumps(sb, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            is_live = bool(ctx.comfy_server) and not ctx.mock
            if is_live:
                assert ctx.comfy_server is not None
                try:
                    comfy_client.render_storyboard(
                        storyboard_path=ctx.storyboard_path,
                        server_url=ctx.comfy_server,
                        registry_path=ctx.registry_path,
                        workspace_dir=ctx.workspace_dir,
                        out_dir=ctx.panels_dir,
                        panel_id_filter=panel_id,
                        seed_override=chosen_seed,
                    )
                except Exception as exc:
                    self._send_json(
                        HTTPStatus.BAD_GATEWAY,
                        {"ok": False, "error": f"ComfyUI reroll failed: {exc}"},
                    )
                    return
                mode = "live"
            else:
                mode = "mock"

            out_path = ctx.pages_dir / _page_filename(int(target_page["page_number"]))
            manga_compositor.compose_page(target_page, ctx.panels_dir, out_path, mock=ctx.mock)

        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "panel_id": panel_id, "seed": chosen_seed, "mode": mode},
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
) -> ThreadingHTTPServer:
    """Create a loopback-bound ThreadingHTTPServer for MangaForge Web Reviewer."""
    validated_host = validate_loopback_host(host)
    sb_path = Path(storyboard_path)
    p_dir = Path(panels_dir)
    pg_dir = Path(pages_dir)
    pg_dir.mkdir(parents=True, exist_ok=True)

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
