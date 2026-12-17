"""Prompt builder v2: tag formats, block injection, recipes (2026-12-17)."""

from __future__ import annotations

import unittest
from dataclasses import replace

from mangaforce_core.gate import approve, prepare_requests
from mangaforce_core.models import PanelIntent
from mangaforce_core.prompts import (
    DEFAULT_MODEL,
    ModelFamily,
    PromptFormat,
    PromptOptions,
    build_prompt,
    build_prompt_detailed,
    composition_conflicts,
    demo_swordsman,
    detect_model_family,
    forbidden_words_in,
    recipe_for_model,
)
from mangaforce_core.storyboard import (
    Character,
    PagePlan,
    Scene,
    StoryPanel,
    Storyboard,
)
from mangaforce_core.validate import validate_storyboard

KAITO = Character(
    id="kaito",
    name="Kaito",
    appearance="1boy, messy black hair, spiky hair, scar on cheek",
    outfit="long dark coat, black boots, katana, dark blue scabbard",
)


def _panel(**kwargs) -> StoryPanel:
    defaults = dict(
        id="p1",
        scene_id="s1",
        beat_id="b1",
        source_ref="test",
        intent=PanelIntent(beat="Anh đứng trên sân thượng", must_show=("long coat",)),
        characters=("kaito",),
        location="city rooftop",
        location_block="concrete rooftop, parapet, city skyline",
        shot="wide",
        composition="solo-low-angle",
        base_tags="1boy, solo, standing on rooftop, sunset, wind",
        seed=42,
    )
    defaults.update(kwargs)
    return StoryPanel(**defaults)


class FamilyRecipeTest(unittest.TestCase):
    def test_detect_families(self) -> None:
        self.assertIs(detect_model_family(DEFAULT_MODEL), ModelFamily.NOOBAI_EPS)
        self.assertIs(
            detect_model_family("Anime_Manga_Vpred/NoobAI-XL-Vpred-1.0.safetensors"),
            ModelFamily.NOOBAI_VPRED,
        )
        self.assertIs(
            detect_model_family("NSFW_Pony/prefectPonyXL_v6.safetensors"),
            ModelFamily.PONY,
        )
        self.assertIs(
            detect_model_family("illustriousXL_v01.safetensors"),
            ModelFamily.ILLUSTRIOUS,
        )
        self.assertIs(detect_model_family("qwen-image"), ModelFamily.NATURAL)

    def test_eps_recipe_is_measured_baseline(self) -> None:
        recipe = recipe_for_model(DEFAULT_MODEL)
        self.assertEqual(
            (recipe.width, recipe.height, recipe.steps, recipe.cfg_scale),
            (832, 1216, 28, 5.0),
        )
        self.assertTrue(recipe.recommended)
        self.assertIs(recipe.prompt_format, PromptFormat.DANBOORU_TAGS)

    def test_vpred_recipe_flagged_experimental(self) -> None:
        recipe = recipe_for_model("NoobAI-XL-Vpred-1.0.safetensors")
        self.assertFalse(recipe.recommended)
        self.assertTrue(recipe.experimental)
        built = build_prompt_detailed(
            _panel(), {"kaito": KAITO},
            PromptOptions(model="NoobAI-XL-Vpred-1.0.safetensors"),
        )
        self.assertIn("recipe_not_recommended:noobai_vpred", built.warnings)


class BlockInjectionTest(unittest.TestCase):
    def test_block_order_and_anchor_repeat(self) -> None:
        built = build_prompt_detailed(_panel(), {"kaito": KAITO})
        self.assertEqual(
            [name for name, _ in built.blocks],
            ["base", "style", "location", "shot", "composition", "character"],
        )
        # Anchor identity tags repeat once; ordinary tags dedupe.
        self.assertEqual(built.prompt.count("1boy"), 2)
        self.assertEqual(built.prompt.count("solo"), 2)
        self.assertEqual(built.prompt.count("monochrome"), 1)
        self.assertEqual(forbidden_words_in(built.prompt), [])
        self.assertIn("multiple people", built.negative_prompt)
        self.assertIn("floating", built.negative_prompt)

    def test_demo_recreates_measured_tt_prompt(self) -> None:
        panel, registry = demo_swordsman()
        built = build_prompt_detailed(panel, registry)
        self.assertEqual(built.warnings, ())
        for anchor in (
            "standing on rooftop",
            "hand on hilt",
            "ink (medium)",
            "masterpiece, best quality",
            "water tower",
            "from below, dynamic angle",
            "dark blue scabbard",
        ):
            self.assertIn(anchor, built.prompt)
        self.assertLess(
            built.prompt.index("monochrome"), built.prompt.index("water tower")
        )
        self.assertLess(
            built.prompt.index("water tower"), built.prompt.index("scar on cheek")
        )

    def test_beat_prose_excluded_from_tags_with_warning(self) -> None:
        panel = _panel(base_tags="")
        built = build_prompt_detailed(panel, {"kaito": KAITO})
        self.assertNotIn("sân thượng", built.prompt)
        self.assertIn("long coat", built.prompt)  # must_show tag survives
        self.assertTrue(
            any(w.startswith("beat_prose_excluded") for w in built.warnings)
        )

    def test_prose_base_tags_dropped_with_warning(self) -> None:
        panel = _panel(
            base_tags="a young man standing alone on a rooftop at dusk, wind"
        )
        built = build_prompt_detailed(panel, {"kaito": KAITO})
        self.assertNotIn("young man standing", built.prompt)
        self.assertTrue(any(w.startswith("base_tags_prose") for w in built.warnings))

    def test_missing_character_block_warns(self) -> None:
        built = build_prompt_detailed(_panel(), {})
        self.assertIn("missing_character_block:kaito", built.warnings)

    def test_format_override_natural_keeps_prose(self) -> None:
        built = build_prompt_detailed(
            _panel(),
            {"kaito": KAITO},
            PromptOptions(format_override="natural_language"),
        )
        self.assertIs(built.prompt_format, PromptFormat.NATURAL_LANGUAGE)
        self.assertIn("Anh đứng trên sân thượng", built.prompt)
        self.assertIn("no border, no frame", built.prompt)

    def test_natural_model_uses_prose_by_default(self) -> None:
        built = build_prompt_detailed(
            _panel(), {"kaito": KAITO}, PromptOptions(model="qwen-image")
        )
        self.assertIs(built.prompt_format, PromptFormat.NATURAL_LANGUAGE)

    def test_pony_score_tags_optional(self) -> None:
        plain = build_prompt_detailed(
            _panel(), {"kaito": KAITO},
            PromptOptions(model="prefectPonyXL_v6.safetensors"),
        )
        scored = build_prompt_detailed(
            _panel(), {"kaito": KAITO},
            PromptOptions(
                model="prefectPonyXL_v6.safetensors", pony_score_tags=True
            ),
        )
        self.assertNotIn("score_9", plain.prompt)
        self.assertIn("score_9, score_8_up", scored.prompt)

    def test_composition_conflict_drops_wide_tags(self) -> None:
        self.assertTrue(composition_conflicts("wide", "close-up-face"))
        panel = _panel(composition="close-up-face")
        built = build_prompt_detailed(panel, {"kaito": KAITO})
        self.assertNotIn("full scenery", built.prompt)
        self.assertTrue(
            any("conflicts" in warning for warning in built.warnings)
        )

    def test_build_prompt_backward_compatible(self) -> None:
        prompt, negative = build_prompt(_panel(), {"kaito": KAITO})
        self.assertIn("scar on cheek", prompt)
        self.assertIn("speech bubble", negative)


class GateProvenanceTest(unittest.TestCase):
    def _board(self) -> Storyboard:
        panel = _panel()
        return Storyboard(
            chapter_id="t",
            title="t",
            characters=(KAITO,),
            scenes=(Scene(id="s1", title="s", panel_ids=("p1",)),),
            panels=(panel,),
            pages=(PagePlan(page_number=1, template="splash1", panel_ids=("p1",)),),
        )

    def test_prepare_requests_carries_blocks_and_recipe(self) -> None:
        from mangaforce_core.prompts import apply_prompts

        board = approve(apply_prompts(self._board()))
        requests, _ = prepare_requests(board)
        request = requests[0]
        self.assertEqual(request.model, DEFAULT_MODEL)
        self.assertEqual(
            (request.width, request.height, request.steps, request.cfg_scale),
            (832, 1216, 28, 5.0),
        )
        meta = request.prompt_meta
        self.assertEqual(meta["prompt_format"], "danbooru_tags")
        self.assertEqual(
            list(meta["blocks"]),
            ["base", "style", "location", "shot", "composition", "character"],
        )
        self.assertEqual(meta["recipe"]["family"], "noobai_eps")
        self.assertIn("gate_note", meta)

    def test_edited_prompt_wins_and_is_flagged(self) -> None:
        from mangaforce_core.prompts import apply_prompts

        board = apply_prompts(self._board())
        edited = replace(
            board,
            panels=(replace(board.panels[0], prompt="1boy, solo, rooftop"),),
        )
        requests, _ = prepare_requests(approve(edited))
        self.assertEqual(requests[0].prompt, "1boy, solo, rooftop")
        self.assertIn("edited_prompt_override", requests[0].prompt_meta["warnings"])

    def test_validator_flags_forbidden_and_prose_base_tags(self) -> None:
        from mangaforce_core.prompts import apply_prompts

        board = apply_prompts(self._board())
        bad = replace(
            board,
            panels=(
                replace(
                    board.panels[0],
                    base_tags="manga panel, a very long prose sentence here now",
                ),
            ),
        )
        codes = {issue.code for issue in validate_storyboard(bad).issues}
        self.assertIn("forbidden_base_tag", codes)
        self.assertIn("base_tags_prose", codes)


if __name__ == "__main__":
    unittest.main()
