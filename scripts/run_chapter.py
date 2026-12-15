#!/usr/bin/env python3
"""1-command end-to-end MangaForge chapter pipeline orchestrator."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import auto_qa
    import bootstrap_registry
    import comfy_client
    import manga_compositor
    import reviewer_server
else:
    try:
        from scripts import (
            auto_qa,
            bootstrap_registry,
            comfy_client,
            manga_compositor,
            reviewer_server,
        )
    except ImportError:
        import auto_qa
        import bootstrap_registry
        import comfy_client
        import manga_compositor
        import reviewer_server


def _parse_export_formats(raw_export: str) -> set[str]:
    return {
        fmt.strip().lower()
        for fmt in raw_export.split(",")
        if fmt.strip() and fmt.strip().lower() != "none"
    }


def _resolve_character_md(workspace_dir: Path, character_md: Path | None) -> Path | None:
    if character_md is not None:
        resolved = character_md.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Character markdown not found: {character_md}")
        return resolved
    default_md = workspace_dir / "character.md"
    return default_md if default_md.is_file() else None


def run_chapter(
    storyboard: Path,
    workspace: Path = Path("."),
    character_md: Path | None = None,
    server: str | None = None,
    mock: bool = False,
    raw_panels: bool = False,
    export: str = "pdf,cbz",
    review: bool = False,
    port: int = 8765,
    qa_mode: str = "basic",
    max_rerolls: int = 2,
    ollama_url: str = "http://127.0.0.1:11434",
    vlm_model: str = "qwen2.5vl:3b",
) -> dict[str, Any]:
    """Run the full MangaForge pipeline for a chapter storyboard."""
    sb_src = storyboard.resolve()
    if not sb_src.is_file():
        raise FileNotFoundError(f"Storyboard not found: {storyboard}")

    sb_data = json.loads(sb_src.read_text(encoding="utf-8"))
    if not isinstance(sb_data, dict) or not str(sb_data.get("chapter_id", "")).strip():
        raise ValueError(f"Invalid storyboard JSON (missing chapter_id): {storyboard}")

    workspace_dir = workspace.resolve()
    chapter_id = str(sb_data["chapter_id"]).strip()
    registry_path = workspace_dir / ".mangaforge" / "characters" / "registry.json"
    chapter_out_dir = workspace_dir / ".mangaforge" / "out" / chapter_id
    panels_dir = chapter_out_dir / "panels"
    pages_dir = chapter_out_dir / "pages"
    dest_storyboard = chapter_out_dir / "storyboard.json"
    qa_report_path = chapter_out_dir / "qa_report.json"

    # Step 1: Auto-bootstrap character registry if absent and profile markdown exists.
    source_md = _resolve_character_md(workspace_dir, character_md)
    if not registry_path.is_file() and source_md is not None:
        bootstrap_registry.bootstrap_registry(
            workspace_dir=workspace_dir,
            story_title=workspace_dir.name or "Untitled Story",
            source_files=[source_md],
            out_path=registry_path,
        )
        print(f"[run_chapter] bootstrapped registry -> {registry_path}")

    chapter_out_dir.mkdir(parents=True, exist_ok=True)
    if sb_src != dest_storyboard.resolve():
        dest_storyboard.write_text(
            json.dumps(sb_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    active_registry = registry_path if registry_path.is_file() else None
    clean_server = server.strip() if isinstance(server, str) and server.strip() else None

    # Step 2: Render panels via ComfyUI when --server is provided (unless --mock).
    rendered_panels: list[Path] = []
    if not mock:
        if clean_server is not None:
            rendered_panels = comfy_client.render_storyboard(
                storyboard_path=dest_storyboard,
                server_url=clean_server,
                registry_path=active_registry,
                workspace_dir=workspace_dir,
                out_dir=panels_dir,
            )
        elif not panels_dir.is_dir() or not any(panels_dir.glob("*.png")):
            raise ValueError(
                "No --server URL provided and no existing panel PNGs found; "
                "pass --server <URL> or --mock."
            )

    # Step 3: Run Auto-QA and bounded per-panel rerolls when real panel PNGs exist.
    qa_report: dict[str, Any] | None = None
    if not mock and panels_dir.is_dir() and any(panels_dir.glob("*.png")):
        qa_args = [
            "--mode",
            qa_mode,
            "--storyboard",
            str(dest_storyboard),
            "--ollama-url",
            ollama_url,
            "--vlm-model",
            vlm_model,
            "--json-out",
            str(qa_report_path),
        ]
        if active_registry is not None:
            qa_args.extend(["--registry", str(active_registry)])
        qa_args.append(str(panels_dir))

        auto_qa.main(qa_args)
        qa_report = json.loads(qa_report_path.read_text(encoding="utf-8"))

        panel_map = auto_qa.load_storyboard_panels(dest_storyboard)
        registry_data = auto_qa.load_registry_data(active_registry)
        results_list = qa_report.get("results", [])
        if isinstance(results_list, list):
            for idx, raw_entry in enumerate(results_list):
                if not isinstance(raw_entry, dict):
                    continue
                entry = dict(raw_entry)
                reroll_attempts = 0
                panel_path = Path(str(entry.get("panel", "")))
                pid = panel_path.stem
                panel_spec = panel_map.get(pid)

                if (
                    not bool(entry.get("passed"))
                    and clean_server is not None
                    and max_rerolls > 0
                    and panel_spec is not None
                ):
                    raw_seed = panel_spec.get("seed")
                    base_seed = (
                        int(raw_seed)
                        if raw_seed is not None
                        else comfy_client.deterministic_seed(pid)
                    )
                    oc_ref_path = auto_qa.resolve_oc_ref_path(
                        panel_spec, registry_data, [workspace_dir]
                    )
                    while not bool(entry.get("passed")) and reroll_attempts < max_rerolls:
                        reroll_attempts += 1
                        reroll_seed = base_seed + reroll_attempts * 1009
                        print(
                            f"[run_chapter] auto-reroll {pid} attempt "
                            f"{reroll_attempts}/{max_rerolls} (seed={reroll_seed})"
                        )
                        comfy_client.render_storyboard(
                            storyboard_path=dest_storyboard,
                            server_url=clean_server,
                            registry_path=active_registry,
                            workspace_dir=workspace_dir,
                            out_dir=panels_dir,
                            panel_id_filter=pid,
                            seed_override=reroll_seed,
                        )
                        entry = auto_qa.evaluate_panel(
                            panel_path,
                            mode=qa_mode,
                            panel_spec=panel_spec,
                            oc_ref_path=oc_ref_path,
                            ollama_url=ollama_url,
                            vlm_model=vlm_model,
                        )

                entry["reroll_attempts"] = reroll_attempts
                entry["status"] = "passed" if bool(entry.get("passed")) else "needs_prompt_fix"
                results_list[idx] = entry

            passed_count = sum(
                1 for r in results_list if isinstance(r, dict) and bool(r.get("passed"))
            )
            failed_count = len(results_list) - passed_count
            qa_report["total"] = len(results_list)
            qa_report["passed"] = passed_count
            qa_report["failed"] = failed_count
            qa_report_path.write_text(json.dumps(qa_report, indent=2) + "\n", encoding="utf-8")

            if failed_count > 0:
                print(
                    f"[run_chapter] warning: Auto-QA flagged issues (see {qa_report_path})",
                    file=sys.stderr,
                )

    # Step 4: Compose pages and export PDF / CBZ bundles.
    pages_dir.mkdir(parents=True, exist_ok=True)
    page_paths: list[Path] = []
    for page in sb_data.get("pages", []):
        pnum = int(page["page_number"])
        out_page = pages_dir / f"page_{pnum:02d}.png"
        manga_compositor.compose_page(
            page,
            panels_dir,
            out_page,
            mock=mock,
            raw_panels=raw_panels,
        )
        page_paths.append(out_page)

    formats = _parse_export_formats(export)
    pdf_path: Path | None = None
    cbz_path: Path | None = None
    if page_paths:
        if "pdf" in formats:
            pdf_path = manga_compositor.export_pdf(
                page_paths, chapter_out_dir / f"{chapter_id}.pdf"
            )
            print(f"[run_chapter] exported PDF -> {pdf_path}")
        if "cbz" in formats:
            cbz_path = manga_compositor.export_cbz(
                page_paths, chapter_out_dir / f"{chapter_id}.cbz"
            )
            print(f"[run_chapter] exported CBZ -> {cbz_path}")

    # Step 5: Optional Web Reviewer Level 2 server for final 20% polish.
    if review:
        srv = reviewer_server.create_server(
            storyboard_path=dest_storyboard,
            panels_dir=panels_dir,
            pages_dir=pages_dir,
            host="127.0.0.1",
            port=port,
            mock=mock,
            comfy_server=clean_server,
            registry_path=active_registry,
            workspace_dir=workspace_dir,
        )
        bound_host, bound_port = srv.server_address[:2]
        host_str = bound_host.decode("utf-8") if isinstance(bound_host, bytes) else bound_host
        print(f"[run_chapter] Web Reviewer listening on http://{host_str}:{bound_port}")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            print("\n[run_chapter] Shutting down Web Reviewer...")
        finally:
            srv.shutdown()
            srv.server_close()

    return {
        "chapter_id": chapter_id,
        "workspace_dir": workspace_dir,
        "registry_path": active_registry,
        "storyboard_path": dest_storyboard,
        "panels_dir": panels_dir,
        "rendered_panels": rendered_panels,
        "qa_report_path": qa_report_path if qa_report is not None else None,
        "qa_report": qa_report,
        "pages_dir": pages_dir,
        "page_paths": page_paths,
        "pdf_path": pdf_path,
        "cbz_path": cbz_path,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run MangaForge end-to-end chapter pipeline "
            "(registry -> render -> QA -> compose -> review)."
        )
    )
    parser.add_argument("storyboard", type=Path, help="Path to chapter storyboard JSON.")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("."),
        help="Story workspace directory (default: .).",
    )
    parser.add_argument(
        "--character-md",
        type=Path,
        default=None,
        help="Optional character profile markdown (defaults to <workspace>/character.md).",
    )
    parser.add_argument(
        "--server",
        type=str,
        default=None,
        help="Optional ComfyUI / Kaggle tunnel URL for live panel rendering.",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run in mock mode without calling a ComfyUI GPU server.",
    )
    parser.add_argument(
        "--raw-panels",
        action="store_true",
        help="Skip B&W ink normalization on rendered panel PNGs.",
    )
    parser.add_argument(
        "--export",
        type=str,
        default="pdf,cbz",
        help="Comma-separated export formats (default: pdf,cbz).",
    )
    parser.add_argument(
        "--review",
        action="store_true",
        help="Launch Web Reviewer Level 2 on 127.0.0.1 after composing pages.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Web Reviewer port when --review is enabled (default: 8765).",
    )
    parser.add_argument(
        "--qa-mode",
        choices=["basic", "full"],
        default="basic",
        help="Auto-QA mode ('basic' pixel checks, or 'full' with local Ollama VLM judge).",
    )
    parser.add_argument(
        "--max-rerolls",
        type=int,
        default=2,
        help="Maximum automatic per-panel rerolls on QA failure in live mode (default: 2).",
    )
    parser.add_argument(
        "--ollama-url",
        type=str,
        default="http://127.0.0.1:11434",
        help="Ollama base URL when --qa-mode full is used (default: http://127.0.0.1:11434).",
    )
    parser.add_argument(
        "--vlm-model",
        type=str,
        default="qwen2.5vl:3b",
        help="Ollama VLM model name when --qa-mode full is used (default: qwen2.5vl:3b).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for the MangaForge chapter orchestrator."""
    args = _build_parser().parse_args(argv)
    try:
        run_chapter(
            storyboard=args.storyboard,
            workspace=args.workspace,
            character_md=args.character_md,
            server=args.server,
            mock=args.mock,
            raw_panels=args.raw_panels,
            export=args.export,
            review=args.review,
            port=args.port,
            qa_mode=args.qa_mode,
            max_rerolls=args.max_rerolls,
            ollama_url=args.ollama_url,
            vlm_model=args.vlm_model,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"[run_chapter] error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
