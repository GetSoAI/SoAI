"""SoAI - Studio preset V1 field catalog and limits [backend/core/studio_presets/constants.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "STUDIO_PRESET_BACKDROPS",
    "STUDIO_PRESET_DISPLAY_FIELDS",
    "STUDIO_PRESET_GENERATION_FIELDS",
    "STUDIO_PRESET_MAX_MODEL_ID_CHARS",
    "STUDIO_PRESET_MAX_SECTIONS_JSON_BYTES",
    "STUDIO_PRESET_MODES",
    "STUDIO_PRESET_OUTPUT_ASPECTS",
    "STUDIO_PRESET_OVERRIDE_FIELDS",
    "STUDIO_PRESET_PROMPT_FIELDS",
    "STUDIO_PRESET_SECTION_IDS",
    "STUDIO_PRESET_SEED_MODES",
    "STUDIO_PRESET_UPSCALE_FIELDS",
    "studio_preset_section_fields",
)

STUDIO_PRESET_MAX_SECTIONS_JSON_BYTES = 262_144
STUDIO_PRESET_MAX_MODEL_ID_CHARS = 256

STUDIO_PRESET_SECTION_IDS = ("generation", "prompt", "upscale", "display")
STUDIO_PRESET_GENERATION_FIELDS = frozenset(
    {
        "mode",
        "model_id",
        "size_key",
        "custom_width",
        "custom_height",
        "output",
        "upscaler_id",
        "count",
        "count_custom",
        "overrides",
        "negative_prompt",
        "noise_percent",
        "seed_mode",
        "seed",
    }
)
STUDIO_PRESET_PROMPT_FIELDS = frozenset({"prompt", "translate", "translate_model"})
STUDIO_PRESET_UPSCALE_FIELDS = frozenset({"model_id", "factor", "target_width", "target_height"})
STUDIO_PRESET_DISPLAY_FIELDS = frozenset(
    {
        "image_backdrop",
        "show_upscale_originals",
        "enter_generates",
        "remember_mode",
        "show_clear_button",
        "output_encoding",
    }
)
STUDIO_PRESET_MODES = frozenset({"create", "edit", "upscale"})
STUDIO_PRESET_SEED_MODES = frozenset({"default", "random", "fixed", "increment"})
STUDIO_PRESET_BACKDROPS = frozenset({"blurred", "solid", "checkerboard"})
STUDIO_PRESET_OUTPUT_ASPECTS = frozenset({"native", "original"})
STUDIO_PRESET_OVERRIDE_FIELDS = frozenset({"num_inference_steps", "guidance_scale", "strength"})


def studio_preset_section_fields(section: str) -> frozenset[str] | None:
    if section == "generation":
        return STUDIO_PRESET_GENERATION_FIELDS
    if section == "prompt":
        return STUDIO_PRESET_PROMPT_FIELDS
    if section == "upscale":
        return STUDIO_PRESET_UPSCALE_FIELDS
    if section == "display":
        return STUDIO_PRESET_DISPLAY_FIELDS
    return None
