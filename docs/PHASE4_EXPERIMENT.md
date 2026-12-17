# Phase 4 experiment: Gate B + readable-panel QA + reroll

Branch: `experiment/phase1-core-assembly` (experiment only, not merged).

## Rubric (user, 2026-12-17)

A panel passes only when a reader can immediately tell **who is doing
what**, limbs/pose/positions are **logically correct**, and the image
**tells its story on its own**. Beautiful ink or dynamic composition
never compensates for a logic error: any hard fail forces `fail`,
whatever the axis scores say.

Axis scores (0-10): `readability` (action clarity), `anatomy_logic`,
`character_count` (count + identity vs intent), `composition`
(storytelling), `ink_cleanliness` (monochrome, no stray text/frame).
Pass needs readability and anatomy >= 6.5, count and composition >= 6,
ink >= 5, weighted overall >= 6.5, and zero hard fails. Readability or
anatomy below 5 fails outright; anything in between is `needs_human`.

Hard fails: `action_unreadable`, `anatomy_logic`, `pose_position_logic`,
`wrong_character_count`, `extra_objects`, `color_residue`,
`text_or_frame`, `blank_image`, `wrong_size`.

Calibration (real Eps images, seeds 200-203, user verdicts): only the
two-people rooftop scene passes. The fight is unreadable with wrong
limbs, the studying scene has a missing/illogical hand, an impossibly
high seat and five people instead of three, and the soccer scene fails
at first glance on logic, poses and image errors.

## Pieces

- `mangaforce_core/qa.py` — typed QA model, verdict derivation, pixel
  QA, vision reviewer, manual/agent verdict import, Gate B, reroll loop,
  exception queue, calibration fixture.
- `mangaforce_core/qa_cli.py` — demo/show/exceptions/override/reject/
  reroll-plan.
- `tests/test_phase4_qa.py` — pixel QA, rubric, vision parser + mock
  HTTP, Gate B block/override/invalidate, reroll caps, calibration.

## Pixel QA is a side gate only

Pillow checks size, colour residue (mean saturation / colourful-pixel
fraction), blank white/black, contrast and ink coverage. It can
hard-fail colour or blank images, but a pixel-only record can never
pass a panel (`needs_human` at best). Audit lesson: pixel-only QA once
passed 20/20 bad pages. Passing requires a vision or human/agent review.

## Reviewers

- Vision: `OpenAICompatibleVisionReviewer` sends the panel image plus
  intent (beat, must_show, characters, expected count) and the strict
  rubric to an OpenAI-compatible chat endpoint. Env:
  `MANGAFORCE_VISION_BASE_URL`, `MANGAFORCE_VISION_MODEL`,
  `MANGAFORCE_VISION_API_KEY` (falls back to `MANGAFORCE_LLM_*` /
  `OPENAI_API_KEY`). The key is never logged or persisted. The parser
  tolerates markdown fences/prose around one JSON object and maps
  hard-fail aliases.
- Manual/agent: `load_manual_verdicts` + `apply_manual_verdict` read a
  JSON list (`panel_id`, `image_path`, `scores`, `hard_fails`, `notes`,
  `source: human|agent`, `seed`) so a human or the agent can record an
  eyeball verdict with no vision API key. The calibration demo uses
  this path with the user's own verdicts.

## Gate B

`require_gate_b(board, report, images, prompts=None, page_number=None)`
returns the chosen variant per panel or raises `GateBError` listing
every blocked panel. A panel enters assembly/export only when QA passes
or a human override with an explicit reason is recorded. Verdicts are
bound to the image hash and the storyboard+panel+prompt context hash:
editing the storyboard, prompt or image afterwards invalidates the
verdict. There is no default bypass. A page exports only when all its
panels pass or carry overrides.

## Reroll + exception queue

`run_reroll_loop` generates through the phase-2 job engine, reviews,
and rerolls failed panels with new seeds (`seed + attempt * 1000`),
keeping every variant on disk for comparison. Caps are hard:
`max_rerolls_per_panel`, `max_total_generations`,
`max_estimated_gpu_seconds`. Panels that already pass are never
regenerated. When a cap is hit the panel lands in the exception queue
(`QAReport.exceptions()`): variants tried, rerolls, hard-fail reasons,
generations/seconds spent — and nothing spends past the cap.

## Demo

```bash
python3 -m mangaforce_core.qa_cli demo --root out/complex_scenes \
    --out out/phase4_demo/qa.json
python3 -m mangaforce_core.qa_cli exceptions --qa out/phase4_demo/qa.json
python3 -m mangaforce_core.qa_cli override --qa out/phase4_demo/qa.json \
    --panel fight --reason "human accepts" --by human
python3 -m mangaforce_core.qa_cli reroll-plan --qa out/phase4_demo/qa.json
```

Expected demo result: `two_people` passes; Gate B blocks `fight`,
`studying`, `playing` with their hard-fail reasons; the three blocked
panels form the exception queue.

## Limits

- Vision review is implemented and mock-tested, but **not yet called
  against a real vision API** (no key configured in this experiment);
  do not claim automatic vision QA is accurate until it is measured
  against the calibration set and more.
- Pixel QA cannot judge action, anatomy or character count.
- Reroll changes only the seed; prompt repair, pose/regional control
  and inpainting are later work.
- `uv`/ruff/mypy/pytest were unavailable in this environment; tests ran
  under `python3 -m unittest`.
