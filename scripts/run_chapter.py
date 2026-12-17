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
    from scripts import (
        auto_qa,
        bootstrap_registry,
        comfy_client,
        manga_compositor,
        pipeline_core,
        reviewer_server,
    )
else:
    try:
        from scripts import (
            auto_qa,
            bootstrap_registry,
            comfy_client,
            manga_compositor,
            pipeline_core,
            reviewer_server,
        )
    except ImportError:
        import auto_qa
        import bootstrap_registry
        import comfy_client
        import manga_compositor
        import pipeline_core
        import reviewer_server


VALID_STAGES = frozenset({"nemu", "draft", "refine", "direct"})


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


def _write_storyboard(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _invalidate_changed_pages(
    chapter_out_dir: Path,
    old_sb: dict[str, Any],
    new_sb: dict[str, Any],
) -> None:
    old_by_num = {
        int(pg["page_number"]): pg
        for pg in old_sb.get("pages", [])
        if isinstance(pg, dict) and "page_number" in pg
    }
    for new_pg in new_sb.get("pages", []):
        if not isinstance(new_pg, dict) or "page_number" not in new_pg:
            continue
        pnum = int(new_pg["page_number"])
        old_pg = old_by_num.get(pnum)
        if old_pg is None:
            continue
        change_kind = pipeline_core.classify_storyboard_change(old_pg, new_pg)
        if change_kind != "none":
            pipeline_core.invalidate_approvals(chapter_out_dir, pnum, change_kind)


def _select_target_pages(sb_data: dict[str, Any], page_filter: int | None) -> list[dict[str, Any]]:
    pages = [p for p in sb_data.get("pages", []) if isinstance(p, dict)]
    if page_filter is None:
        return pages
    matched = [p for p in pages if int(p.get("page_number", -1)) == page_filter]
    if not matched:
        raise ValueError(f"Page {page_filter} not found in storyboard")
    return matched


def _expected_panel_ids(target_pages: list[dict[str, Any]]) -> list[str]:
    return [
        str(panel["panel_id"])
        for pg in target_pages
        for panel in pg.get("panels", [])
        if isinstance(panel, dict) and panel.get("panel_id")
    ]


def _run_qa_with_rerolls(
    *,
    target_panels_dir: Path,
    expected_ids: list[str],
    dest_storyboard: Path,
    qa_report_path: Path,
    qa_mode: str,
    max_rerolls: int,
    ollama_url: str,
    vlm_model: str,
    active_registry: Path | None,
    workspace_dir: Path,
    clean_server: str | None,
    render_mode: str,
    drafts_dir: Path | None,
    page_filter: int | None,
) -> dict[str, Any]:
    missing_panels = [
        pid for pid in expected_ids if not (target_panels_dir / f"{pid}.png").is_file()
    ]
    existing_pngs = sorted(target_panels_dir.glob("*.png")) if target_panels_dir.is_dir() else []
    extra_panels = (
        sorted(p.stem for p in existing_pngs if p.stem not in set(expected_ids))
        if page_filter is None
        else []
    )

    qa_report: dict[str, Any] = {
        "mode": qa_mode,
        "panels_dir": str(target_panels_dir),
        "total": 0,
        "passed": 0,
        "failed": 0,
        "unavailable": 0,
        "missing_panels": missing_panels,
        "extra_panels": extra_panels,
        "complete": not bool(missing_panels),
        "results": [],
    }

    if existing_pngs:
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
        qa_args.append(str(target_panels_dir))

        auto_qa.main(qa_args)
        loaded = json.loads(qa_report_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            qa_report = loaded

    panel_map = auto_qa.load_storyboard_panels(dest_storyboard)
    registry_data = auto_qa.load_registry_data(active_registry)
    expected_set = set(expected_ids)
    raw_results = qa_report.get("results", [])
    results_list: list[dict[str, Any]] = []

    if isinstance(raw_results, list):
        for raw_entry in raw_results:
            if not isinstance(raw_entry, dict):
                continue
            entry = dict(raw_entry)
            panel_path = Path(str(entry.get("panel", "")))
            pid = panel_path.stem
            if page_filter is not None and pid not in expected_set:
                continue
            reroll_attempts = 0
            panel_spec = panel_map.get(pid)

            if (
                not bool(entry.get("passed"))
                and not entry.get("qa_unavailable")
                and clean_server is not None
                and max_rerolls > 0
                and panel_spec is not None
            ):
                raw_seed = panel_spec.get("seed")
                base_seed = (
                    int(raw_seed) if raw_seed is not None else comfy_client.deterministic_seed(pid)
                )
                oc_ref_path = auto_qa.resolve_oc_ref_path(
                    panel_spec, registry_data, [workspace_dir]
                )
                while (
                    not bool(entry.get("passed"))
                    and not entry.get("qa_unavailable")
                    and reroll_attempts < min(max_rerolls, 2)
                ):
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
                        out_dir=target_panels_dir,
                        panel_id_filter=pid,
                        seed_override=reroll_seed,
                        mode=render_mode,
                        drafts_dir=drafts_dir,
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
            if entry.get("qa_unavailable"):
                entry["status"] = "unavailable"
            elif bool(entry.get("passed")):
                entry["status"] = "passed"
            else:
                entry["status"] = "needs_prompt_fix"
            results_list.append(entry)

    passed_count = sum(1 for r in results_list if bool(r.get("passed")))
    unavailable_count = sum(1 for r in results_list if bool(r.get("qa_unavailable")))
    failed_count = len(results_list) - passed_count
    qa_report["total"] = len(results_list)
    qa_report["passed"] = passed_count
    qa_report["failed"] = failed_count
    qa_report["unavailable"] = unavailable_count
    qa_report["missing_panels"] = missing_panels
    qa_report["extra_panels"] = extra_panels
    qa_report["complete"] = not bool(missing_panels)
    qa_report["results"] = results_list
    qa_report_path.write_text(json.dumps(qa_report, indent=2) + "\n", encoding="utf-8")

    if failed_count > 0 or unavailable_count > 0 or missing_panels:
        print(
            f"[run_chapter] warning: Auto-QA flagged issues "
            f"(failed={failed_count}, unavailable={unavailable_count}, "
            f"missing={len(missing_panels)}; see {qa_report_path})",
            file=sys.stderr,
        )
    return qa_report


def _verify_gate_b_sources(
    chapter_out_dir: Path,
    drafts_dir: Path,
    page_data: dict[str, Any],
) -> None:
    pnum = int(page_data["page_number"])
    ok_b, reason_b = pipeline_core.check_gate_b(chapter_out_dir, pnum, page_data)
    if not ok_b:
        raise ValueError(f"Page {pnum} blocked at Gate B: {reason_b}")

    rec = pipeline_core.load_page_approval(chapter_out_dir, pnum)
    b_rec = rec.get("page_approval") or rec.get("draft_approval") or {}
    sources = b_rec.get("approved_sources") if isinstance(b_rec, dict) else {}
    if not isinstance(sources, dict):
        raise ValueError(f"Page {pnum} blocked at Gate B: missing approved_sources")

    for panel in page_data.get("panels", []):
        if not isinstance(panel, dict):
            continue
        pid = str(panel["panel_id"])
        entry = sources.get(pid)
        if not isinstance(entry, dict):
            raise ValueError(f"Page {pnum} blocked at Gate B: missing approved source for {pid}")
        expected_sha = entry.get("source_sha256")
        active_draft = drafts_dir / f"{pid}.png"
        if not active_draft.is_file():
            raise ValueError(
                f"Page {pnum} blocked at Gate B: missing active draft PNG {active_draft}"
            )
        if pipeline_core.sha256_file(active_draft) != expected_sha:
            raise ValueError(
                f"Page {pnum} blocked at Gate B: active draft {active_draft} "
                f"modified since approval"
            )


def _write_stage_run_records(
    *,
    chapter_out_dir: Path,
    chapter_id: str,
    stage: str,
    sb_sha: str,
    target_pages: list[dict[str, Any]],
) -> None:
    run_id = f"{stage}-{pipeline_core._utc_now_iso().replace(':', '').replace('-', '')}"
    for pg in target_pages:
        pnum = int(pg["page_number"])
        approval_rec = pipeline_core.load_page_approval(chapter_out_dir, pnum)
        record = pipeline_core.create_run_record(
            chapter_id=chapter_id,
            page_number=pnum,
            run_id=run_id,
            stage=stage,
            storyboard_sha256=sb_sha,
            nemu_sha256=pipeline_core.compute_nemu_hash(pg),
            layout_sha256=pipeline_core.compute_layout_hash(pg),
            nemu_approval=approval_rec.get("nemu_approval"),
            page_approval=approval_rec.get("page_approval") or approval_rec.get("draft_approval"),
            panels=[
                {"panel_id": str(p.get("panel_id", "")), "seed_requested": p.get("seed")}
                for p in pg.get("panels", [])
                if isinstance(p, dict)
            ],
        )
        pipeline_core.write_run_record(chapter_out_dir, run_id, pnum, record)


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
    stage: str = "direct",
    page: int | None = None,
    approve_nemu: bool = False,
    approve_draft: bool = False,
    accept_chapter: Path | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Run the MangaForge chapter pipeline in nemu, draft, refine, or direct mode."""
    if stage not in VALID_STAGES:
        raise ValueError(f"Invalid stage {stage!r}; expected one of {sorted(VALID_STAGES)}")

    sb_src = storyboard.resolve()
    if not sb_src.is_file():
        raise FileNotFoundError(f"Storyboard not found: {storyboard}")

    sb_data = json.loads(sb_src.read_text(encoding="utf-8"))
    if not isinstance(sb_data, dict) or not str(sb_data.get("chapter_id", "")).strip():
        raise ValueError(f"Invalid storyboard JSON (missing chapter_id): {storyboard}")

    workspace_dir = workspace.resolve()
    chapter_id = str(sb_data["chapter_id"]).strip()
    registry_path = workspace_dir / ".mangaforge" / "characters" / "registry.json"
    chapter_out_dir = (
        out_dir.resolve()
        if out_dir is not None
        else (workspace_dir / ".mangaforge" / "out" / chapter_id)
    )
    panels_dir = chapter_out_dir / "panels"
    drafts_dir = chapter_out_dir / "drafts"
    pages_dir = chapter_out_dir / "pages"
    draft_pages_dir = chapter_out_dir / "draft_pages"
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
    if stage != "nemu" and sb_src != dest_storyboard.resolve():
        if dest_storyboard.is_file():
            try:
                old_sb = json.loads(dest_storyboard.read_text(encoding="utf-8"))
                if isinstance(old_sb, dict):
                    _invalidate_changed_pages(chapter_out_dir, old_sb, sb_data)
            except (OSError, json.JSONDecodeError, ValueError):
                pass
        _write_storyboard(dest_storyboard, sb_data)

    target_pages = _select_target_pages(sb_data, page)
    expected_ids = _expected_panel_ids(target_pages)
    active_registry = registry_path if registry_path.is_file() else None
    clean_server = server.strip() if isinstance(server, str) and server.strip() else None
    reading_order = str(sb_data.get("reading_order", "rtl"))

    # Stage: Nēmu (wireframe PNG + HTML, zero ComfyUI calls)
    if stage == "nemu":
        should_write_dest = (sb_src == dest_storyboard.resolve()) or (not dest_storyboard.is_file())
        nemu_outputs: list[dict[str, Path]] = []
        for pg in target_pages:
            pnum = int(pg["page_number"])
            if approve_nemu:
                pipeline_core.approve_gate_a(chapter_out_dir, pnum, pg, chapter_id=chapter_id)
                pg["nemu_approval"] = True
            else:
                nemu_hash = pipeline_core.compute_nemu_hash(pg)
                layout_hash = pipeline_core.compute_layout_hash(pg)
                existing = pipeline_core.load_page_approval(chapter_out_dir, pnum)
                existing_nemu = existing.get("nemu_hash") or existing.get("approved_nemu_hash")
                existing_layout = existing.get("layout_hash") or existing.get(
                    "approved_layout_hash"
                )
                same_hashes = (
                    bool(existing) and existing_nemu == nemu_hash and existing_layout == layout_hash
                )
                same_approved_nemu = (
                    bool(existing)
                    and existing_nemu == nemu_hash
                    and isinstance(existing.get("nemu_approval"), dict)
                    and existing["nemu_approval"].get("approved") is True
                )
                if not same_hashes and not same_approved_nemu:
                    pipeline_core.save_page_approval(
                        chapter_out_dir,
                        pnum,
                        {
                            "chapter_id": chapter_id,
                            "page_number": pnum,
                            "nemu_approval": None,
                            "draft_approval": None,
                            "page_approval": None,
                            "nemu_hash": nemu_hash,
                            "layout_hash": layout_hash,
                        },
                    )
                ok_a, _ = pipeline_core.check_gate_a(chapter_out_dir, pnum, pg)
                pg["nemu_approval"] = True if ok_a else None
            png_path, html_path = pipeline_core.render_nemu_page(
                pg,
                chapter_out_dir,
                reading_order=reading_order,
                chapter_id=chapter_id,
            )
            nemu_outputs.append({"png": png_path, "html": html_path})
        active_sb_path = dest_storyboard if should_write_dest else sb_src
        if should_write_dest:
            _write_storyboard(dest_storyboard, sb_data)
        _write_stage_run_records(
            chapter_out_dir=chapter_out_dir,
            chapter_id=chapter_id,
            stage="nemu",
            sb_sha=pipeline_core.sha256_file(active_sb_path),
            target_pages=target_pages,
        )
        if accept_chapter is not None:
            pipeline_core.update_story_state(
                accept_chapter,
                chapter_id,
                chapter_accepted=False,
                qa_passed=False,
            )
        return {
            "chapter_id": chapter_id,
            "stage": "nemu",
            "workspace_dir": workspace_dir,
            "registry_path": active_registry,
            "storyboard_path": active_sb_path,
            "nemu_outputs": nemu_outputs,
            "panels_dir": panels_dir,
            "drafts_dir": drafts_dir,
            "rendered_panels": [],
            "qa_report_path": None,
            "qa_report": None,
            "pages_dir": pages_dir,
            "page_paths": [],
            "pdf_path": None,
            "cbz_path": None,
            "export_blocked": False,
            "missing_panels": [],
        }

    # Stage: Draft (requires Gate A, renders into drafts/, QA, composes draft_pages/)
    if stage == "draft":
        for pg in target_pages:
            pnum = int(pg["page_number"])
            if approve_nemu:
                pipeline_core.approve_gate_a(chapter_out_dir, pnum, pg, chapter_id=chapter_id)
                pg["nemu_approval"] = True
            ok_a, reason_a = pipeline_core.check_gate_a(chapter_out_dir, pnum, pg)
            if not ok_a:
                raise ValueError(f"Page {pnum} blocked at Gate A: {reason_a}")

        drafts_dir.mkdir(parents=True, exist_ok=True)
        rendered_drafts: list[Path] = []
        if not mock:
            if clean_server is not None:
                rendered_drafts = comfy_client.render_storyboard(
                    storyboard_path=dest_storyboard,
                    server_url=clean_server,
                    registry_path=active_registry,
                    workspace_dir=workspace_dir,
                    out_dir=drafts_dir,
                    mode="draft",
                    page_filter=page,
                    drafts_dir=drafts_dir,
                )
            elif not any((drafts_dir / f"{pid}.png").is_file() for pid in expected_ids):
                raise ValueError(
                    "No --server URL provided and no existing draft PNGs found; "
                    "pass --server <URL> or --mock."
                )

        qa_report_draft: dict[str, Any] | None = None
        if not mock:
            qa_report_draft = _run_qa_with_rerolls(
                target_panels_dir=drafts_dir,
                expected_ids=expected_ids,
                dest_storyboard=dest_storyboard,
                qa_report_path=qa_report_path,
                qa_mode=qa_mode,
                max_rerolls=max_rerolls,
                ollama_url=ollama_url,
                vlm_model=vlm_model,
                active_registry=active_registry,
                workspace_dir=workspace_dir,
                clean_server=clean_server,
                render_mode="draft",
                drafts_dir=drafts_dir,
                page_filter=page,
            )

        draft_pages_dir.mkdir(parents=True, exist_ok=True)
        draft_page_paths: list[Path] = []
        for pg in target_pages:
            pnum = int(pg["page_number"])
            out_draft_page = draft_pages_dir / f"page_{pnum:02d}.png"
            manga_compositor.compose_page(
                pg,
                drafts_dir,
                out_draft_page,
                mock=mock,
                raw_panels=raw_panels,
            )
            draft_page_paths.append(out_draft_page)

            if approve_draft:
                draft_sources: dict[str, str | Path | dict[str, Any]] = {
                    str(p["panel_id"]): f"drafts/{p['panel_id']}.png"
                    for p in pg.get("panels", [])
                    if isinstance(p, dict) and p.get("panel_id")
                }
                pipeline_core.approve_gate_b(
                    chapter_out_dir,
                    pnum,
                    pg,
                    draft_sources,
                    composed_draft_path=out_draft_page,
                )
                pg["draft_approval"] = True
                pg["page_approval"] = True
            else:
                ok_b, _ = pipeline_core.check_gate_b(chapter_out_dir, pnum, pg)
                pg["draft_approval"] = True if ok_b else None
                pg["page_approval"] = True if ok_b else None

        _write_storyboard(dest_storyboard, sb_data)
        _write_stage_run_records(
            chapter_out_dir=chapter_out_dir,
            chapter_id=chapter_id,
            stage="draft",
            sb_sha=pipeline_core.sha256_file(dest_storyboard),
            target_pages=target_pages,
        )
        if accept_chapter is not None:
            pipeline_core.update_story_state(
                accept_chapter,
                chapter_id,
                chapter_accepted=False,
                qa_passed=False,
            )

        if review:
            _launch_reviewer(
                storyboard_path=dest_storyboard,
                panels_dir=panels_dir,
                pages_dir=draft_pages_dir,
                port=port,
                mock=mock,
                clean_server=clean_server,
                active_registry=active_registry,
                workspace_dir=workspace_dir,
                drafts_dir=drafts_dir,
                draft_pages_dir=draft_pages_dir,
                chapter_out_dir=chapter_out_dir,
            )

        return {
            "chapter_id": chapter_id,
            "stage": "draft",
            "workspace_dir": workspace_dir,
            "registry_path": active_registry,
            "storyboard_path": dest_storyboard,
            "panels_dir": panels_dir,
            "drafts_dir": drafts_dir,
            "rendered_panels": rendered_drafts,
            "qa_report_path": qa_report_path if qa_report_draft is not None else None,
            "qa_report": qa_report_draft,
            "pages_dir": draft_pages_dir,
            "page_paths": draft_page_paths,
            "pdf_path": None,
            "cbz_path": None,
            "export_blocked": False,
            "missing_panels": qa_report_draft.get("missing_panels", [])
            if qa_report_draft is not None
            else [],
        }

    # Stage: Refine (requires Gate A + Gate B + matching draft PNG SHA-256) or Direct
    if stage == "refine":
        for pg in target_pages:
            pnum = int(pg["page_number"])
            if approve_nemu:
                pipeline_core.approve_gate_a(chapter_out_dir, pnum, pg, chapter_id=chapter_id)
                pg["nemu_approval"] = True
            if approve_draft:
                refine_sources: dict[str, str | Path | dict[str, Any]] = {
                    str(p["panel_id"]): f"drafts/{p['panel_id']}.png"
                    for p in pg.get("panels", [])
                    if isinstance(p, dict) and p.get("panel_id")
                }
                composed_draft = draft_pages_dir / f"page_{pnum:02d}.png"
                pipeline_core.approve_gate_b(
                    chapter_out_dir,
                    pnum,
                    pg,
                    refine_sources,
                    composed_draft_path=composed_draft if composed_draft.is_file() else None,
                )
                pg["draft_approval"] = True
                pg["page_approval"] = True
            _verify_gate_b_sources(chapter_out_dir, drafts_dir, pg)
        _write_storyboard(dest_storyboard, sb_data)

    # Render panels via ComfyUI when --server is provided (unless --mock).
    rendered_panels: list[Path] = []
    if not mock:
        if clean_server is not None:
            rendered_panels = comfy_client.render_storyboard(
                storyboard_path=dest_storyboard,
                server_url=clean_server,
                registry_path=active_registry,
                workspace_dir=workspace_dir,
                out_dir=panels_dir,
                mode="refine" if stage == "refine" else "final",
                page_filter=page,
                drafts_dir=drafts_dir if stage == "refine" else None,
            )
        elif not panels_dir.is_dir() or not any(
            (panels_dir / f"{pid}.png").is_file() for pid in expected_ids
        ):
            raise ValueError(
                "No --server URL provided and no existing panel PNGs found; "
                "pass --server <URL> or --mock."
            )

    # Run Auto-QA and bounded per-panel rerolls when not in mock mode.
    qa_report: dict[str, Any] | None = None
    missing_panels: list[str] = []
    if not mock:
        qa_report = _run_qa_with_rerolls(
            target_panels_dir=panels_dir,
            expected_ids=expected_ids,
            dest_storyboard=dest_storyboard,
            qa_report_path=qa_report_path,
            qa_mode=qa_mode,
            max_rerolls=max_rerolls,
            ollama_url=ollama_url,
            vlm_model=vlm_model,
            active_registry=active_registry,
            workspace_dir=workspace_dir,
            clean_server=clean_server,
            render_mode="refine" if stage == "refine" else "final",
            drafts_dir=drafts_dir if stage == "refine" else None,
            page_filter=page,
        )
        raw_missing = qa_report.get("missing_panels", [])
        if isinstance(raw_missing, list):
            missing_panels = [str(m) for m in raw_missing]

    qa_failed_count = int(qa_report.get("failed", 0)) if qa_report is not None else 0
    qa_unavailable_count = int(qa_report.get("unavailable", 0)) if qa_report is not None else 0
    export_blocked = (not mock) and (
        bool(missing_panels) or qa_failed_count > 0 or qa_unavailable_count > 0
    )

    # Compose final pages (in non-mock mode, never fill missing slots with mock panels).
    pages_dir.mkdir(parents=True, exist_ok=True)
    page_paths: list[Path] = []
    missing_set = set(missing_panels)
    for pg in target_pages:
        pnum = int(pg["page_number"])
        pg_panel_ids = [
            str(p["panel_id"])
            for p in pg.get("panels", [])
            if isinstance(p, dict) and p.get("panel_id")
        ]
        if not mock and any(pid in missing_set for pid in pg_panel_ids):
            print(
                f"[run_chapter] skipping compose for page {pnum}: missing panel PNG(s)",
                file=sys.stderr,
            )
            continue
        out_page = pages_dir / f"page_{pnum:02d}.png"
        manga_compositor.compose_page(
            pg,
            panels_dir,
            out_page,
            mock=mock,
            raw_panels=raw_panels,
        )
        page_paths.append(out_page)

    formats = _parse_export_formats(export)
    pdf_path: Path | None = None
    cbz_path: Path | None = None
    if export_blocked:
        print(
            "[run_chapter] export blocked: QA failed/unavailable or missing panel PNGs "
            f"(failed={qa_failed_count}, unavailable={qa_unavailable_count}, "
            f"missing={missing_panels})",
            file=sys.stderr,
        )
    elif page_paths:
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

    _write_stage_run_records(
        chapter_out_dir=chapter_out_dir,
        chapter_id=chapter_id,
        stage=stage,
        sb_sha=pipeline_core.sha256_file(dest_storyboard),
        target_pages=target_pages,
    )

    if accept_chapter is not None:
        qa_passed = (
            (not mock)
            and (not export_blocked)
            and (qa_report is not None)
            and qa_failed_count == 0
            and qa_unavailable_count == 0
            and not bool(missing_panels)
        )
        pipeline_core.update_story_state(
            accept_chapter,
            chapter_id,
            chapter_accepted=qa_passed,
            qa_passed=qa_passed,
            chapter_out_dir=chapter_out_dir,
            storyboard=sb_data,
            source_sha256=pipeline_core.sha256_file(dest_storyboard),
        )

    # Optional Web Reviewer Level 2 server for final 20% polish.
    if review:
        _launch_reviewer(
            storyboard_path=dest_storyboard,
            panels_dir=panels_dir,
            pages_dir=pages_dir,
            port=port,
            mock=mock,
            clean_server=clean_server,
            active_registry=active_registry,
            workspace_dir=workspace_dir,
            drafts_dir=drafts_dir,
            draft_pages_dir=draft_pages_dir,
            chapter_out_dir=chapter_out_dir,
        )

    return {
        "chapter_id": chapter_id,
        "stage": stage,
        "workspace_dir": workspace_dir,
        "registry_path": active_registry,
        "storyboard_path": dest_storyboard,
        "panels_dir": panels_dir,
        "drafts_dir": drafts_dir,
        "rendered_panels": rendered_panels,
        "qa_report_path": qa_report_path if qa_report is not None else None,
        "qa_report": qa_report,
        "pages_dir": pages_dir,
        "page_paths": page_paths,
        "pdf_path": pdf_path,
        "cbz_path": cbz_path,
        "export_blocked": export_blocked,
        "missing_panels": missing_panels,
    }


def _launch_reviewer(
    *,
    storyboard_path: Path,
    panels_dir: Path,
    pages_dir: Path,
    port: int,
    mock: bool,
    clean_server: str | None,
    active_registry: Path | None,
    workspace_dir: Path,
    drafts_dir: Path,
    draft_pages_dir: Path,
    chapter_out_dir: Path,
) -> None:
    srv = reviewer_server.create_server(
        storyboard_path=storyboard_path,
        panels_dir=panels_dir,
        pages_dir=pages_dir,
        host="127.0.0.1",
        port=port,
        mock=mock,
        comfy_server=clean_server,
        registry_path=active_registry,
        workspace_dir=workspace_dir,
        drafts_dir=drafts_dir,
        draft_pages_dir=draft_pages_dir,
        chapter_out_dir=chapter_out_dir,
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


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run MangaForge end-to-end chapter pipeline "
            "(registry -> nemu/draft/refine -> QA -> compose -> review)."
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
    parser.add_argument(
        "--stage",
        choices=["nemu", "draft", "refine", "direct"],
        default="direct",
        help="Pipeline stage to run (default: direct).",
    )
    parser.add_argument(
        "--page",
        type=int,
        default=None,
        help="Optional page_number filter to run only a single page.",
    )
    parser.add_argument(
        "--approve-nemu",
        action="store_true",
        help="Record Gate A (nēmu) approval for the selected page(s).",
    )
    parser.add_argument(
        "--approve-draft",
        action="store_true",
        help="Record Gate B (draft) approval for the selected page(s).",
    )
    parser.add_argument(
        "--accept-chapter",
        type=Path,
        default=None,
        help="Optional Story_State.md path to update only after full QA & Gate B acceptance.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help=(
            "Optional chapter output directory "
            "(defaults to <workspace>/.mangaforge/out/<chapter_id>)."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for the MangaForge chapter orchestrator."""
    args = _build_parser().parse_args(argv)
    try:
        result = run_chapter(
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
            stage=args.stage,
            page=args.page,
            approve_nemu=args.approve_nemu,
            approve_draft=args.approve_draft,
            accept_chapter=args.accept_chapter,
            out_dir=args.out_dir,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"[run_chapter] error: {exc}", file=sys.stderr)
        return 1
    if result.get("export_blocked"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
