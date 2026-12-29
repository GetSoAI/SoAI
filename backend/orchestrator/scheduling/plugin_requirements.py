"""SoAI - Scheduler plugin capability/modality requirements [backend/orchestrator/scheduling/plugin_requirements.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_descriptor_decoding import decode_image_model_descriptor
from core.openai.capability_checks import (
    has_openai_modality,
    is_openai_audio_input_supported,
    is_openai_vision_input_supported,
)
from core.openai.capability_taxonomy import OpenAIModality
from core.openai.effective_profile import (
    OPENAI_MODALITY_MEDIA_CAPABILITY_LINKS,
    parse_openai_capability_overrides,
)
from core.openai.text_generation_eligibility import (
    is_instruction_text_execution_permitted,
    is_openai_execution_capability_permitted,
)
from core.translation.contracts import TRANSLATION_CAPABILITY

if TYPE_CHECKING:
    from core.media.image_contracts import ImageModelDescriptor
    from core.types.json import JSONValue

__all__ = (
    "RequirementEvaluation",
    "evaluate_model_requirements",
)


@dataclass(frozen=True, slots=True)
class RequirementEvaluation:
    meets: bool
    missing_capabilities: tuple[str, ...]
    missing_modalities: tuple[str, ...]


def evaluate_model_requirements(
    *,
    model_info: Mapping[str, JSONValue],
    capabilities: tuple[str, ...],
    modalities: tuple[str, ...],
    image_descriptor: ImageModelDescriptor | None = None,
) -> RequirementEvaluation:
    declared_operations: set[str] = set()
    if {"image_edits", "image_upscale"}.intersection(capabilities):
        if image_descriptor is None and "image_descriptor" in model_info:
            try:
                image_descriptor = decode_image_model_descriptor(model_info["image_descriptor"])
            except ValidationError:
                image_descriptor = None
        if image_descriptor is not None:
            declared_operations = {entry.operation for entry in image_descriptor.operations}
    missing_capabilities: list[str] = []
    for capability in capabilities or ():
        if capability == "image_upscale":
            disabled = parse_openai_capability_overrides(
                model_info.get("openai_capabilities_overrides")
            )
            supported = (
                "image_upscale" in declared_operations
                and "images" not in disabled.get("endpoints", set())
                and has_openai_modality(model_info.get("modalities"), OpenAIModality.VISION.value)
            )
        elif capability == TRANSLATION_CAPABILITY:
            supported = is_instruction_text_execution_permitted(model_info)
        else:
            supported = is_openai_execution_capability_permitted(model_info, capability)
        if not supported:
            missing_capabilities.append(capability)
    declared_image_input = bool(
        ("image_edits" in capabilities and "image_edit" in declared_operations)
        or ("image_upscale" in capabilities and "image_upscale" in declared_operations)
    )
    media_modalities = {
        modality
        for _category, modality, capability in OPENAI_MODALITY_MEDIA_CAPABILITY_LINKS
        if capability in capabilities
    }
    requires_chat_input = bool(
        {"chat_completions", "responses", "completions"}.intersection(capabilities)
    )
    missing_modalities: list[str] = []
    for modality in modalities or ():
        if modality in media_modalities and not requires_chat_input:
            if not has_openai_modality(model_info.get("modalities"), modality):
                missing_modalities.append(modality)
            continue
        if modality == OpenAIModality.VISION.value:
            vision_supported = (
                has_openai_modality(model_info.get("modalities"), modality)
                if declared_image_input
                else is_openai_vision_input_supported(
                    modalities=model_info.get("modalities"),
                    openai_capabilities=model_info.get("openai_capabilities"),
                )
            )
            if not vision_supported:
                missing_modalities.append(modality)
            continue
        if modality == OpenAIModality.AUDIO.value:
            if not is_openai_audio_input_supported(
                modalities=model_info.get("modalities"),
                openai_capabilities=model_info.get("openai_capabilities"),
            ):
                missing_modalities.append(modality)
            continue
        if not has_openai_modality(model_info.get("modalities"), modality):
            missing_modalities.append(modality)
    missing_capabilities_sorted = tuple(sorted(dict.fromkeys(missing_capabilities)))
    missing_modalities_sorted = tuple(sorted(dict.fromkeys(missing_modalities)))
    return RequirementEvaluation(
        meets=(not missing_capabilities_sorted) and (not missing_modalities_sorted),
        missing_capabilities=missing_capabilities_sorted,
        missing_modalities=missing_modalities_sorted,
    )
