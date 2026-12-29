"""SoAI - Scoped image codec compatibility observations [backend/core/openai/image_format_compatibility.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.errors.exceptions import ValidationError
from core.logging.trace import get_logger
from core.models.model_compatibility_choices import (
    ModelCompatibilityChoiceCache,
    model_compatibility_key,
)
from core.serialization.json import serialize_json_compact_stable_strict
from core.validation.integers import is_positive_strict_int

if TYPE_CHECKING:
    from core.concurrency.protocols import AsyncLockRegistryProtocol
    from core.media.vision_preparation_async import VisionPreparationResources
    from core.models.model_context import ModelContext
    from core.plugins.protocols import PluginManagerProtocol

__all__ = (
    "ImageFormatCompatibilityResources",
    "capture_image_format_scope",
    "read_image_format_choice",
    "remember_image_format_requirement",
)


LOGGER_NAME = "SoAI.core.openai.image_format_compatibility"


@dataclass(frozen=True, slots=True)
class ImageFormatCompatibilityResources:
    choices: ModelCompatibilityChoiceCache
    locks: AsyncLockRegistryProtocol[tuple[str, ...]]
    plugins: PluginManagerProtocol
    preparation: VisionPreparationResources

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageFormatCompatibilityResources",
            choices=self.choices,
            locks=self.locks,
            plugins=self.plugins,
            preparation=self.preparation,
        )


def capture_image_format_scope(
    resources: ImageFormatCompatibilityResources,
    model_context: ModelContext,
    *,
    endpoint: str,
    encoding_policy: str,
) -> tuple[str, ...] | None:
    generation = resources.plugins.describe_worker_ownership(model_context.plugin).get(
        "worker_generation"
    )
    if not is_positive_strict_int(generation):
        return None
    return "image_format", endpoint, str(generation), encoding_policy


def _encoding_rank(encoding: str | None) -> int:
    if encoding == "image/webp":
        return 0
    if encoding == "image/png":
        return 1
    if encoding == "image/jpeg":
        return 2
    return -1


async def read_image_format_choice(
    resources: ImageFormatCompatibilityResources,
    model_context: ModelContext,
    scope: tuple[str, ...] | None,
) -> str | None:
    if scope is None:
        return None
    key = model_compatibility_key(model_context, scope=scope)
    async with resources.locks.lock(key):
        choice = await resources.choices.get(model_context, scope=scope)
        get_logger(LOGGER_NAME).debug(
            "Image format choice read: plugin=%s generation=%s endpoint=%s choice=%s scope_sha256=%s provider_revision=%s",
            model_context.plugin,
            scope[2],
            scope[1],
            choice,
            hashlib.sha256(serialize_json_compact_stable_strict(list(key)).encode()).hexdigest(),
            (model_context.provider_details or {}).get("revision"),
        )
        return choice if _encoding_rank(choice) >= 0 else None


async def remember_image_format_requirement(
    resources: ImageFormatCompatibilityResources,
    model_context: ModelContext,
    scope: tuple[str, ...] | None,
    encoding: str,
) -> None:
    if _encoding_rank(encoding) < 0:
        raise ValidationError("Image codec compatibility requires a supported encoding.")
    if scope is None:
        return
    key = model_compatibility_key(model_context, scope=scope)
    async with resources.locks.lock(key):
        current = await resources.choices.get(model_context, scope=scope)
        if _encoding_rank(current) <= _encoding_rank(encoding):
            await resources.choices.remember(model_context, encoding, scope=scope)
            get_logger(LOGGER_NAME).debug(
                "Image format requirement confirmed: plugin=%s generation=%s endpoint=%s encoding=%s scope_sha256=%s provider_revision=%s",
                model_context.plugin,
                scope[2],
                scope[1],
                encoding,
                hashlib.sha256(
                    serialize_json_compact_stable_strict(list(key)).encode()
                ).hexdigest(),
                (model_context.provider_details or {}).get("revision"),
            )
