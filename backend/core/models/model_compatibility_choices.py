"""SoAI - Bounded per-model compatibility choices [backend/core/models/model_compatibility_choices.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field

from core.concurrency.ttl_cache import TTLCache, TTLCacheDependencies
from core.models.model_context import ModelContext
from core.models.provider_backing import get_model_provider_id

__all__ = ("ModelCompatibilityChoiceCache", "model_compatibility_key")


@dataclass(slots=True)
class ModelCompatibilityChoiceCache:
    _choices: TTLCache[tuple[str, ...], str] = field(
        default_factory=lambda: TTLCache(TTLCacheDependencies(ttl_seconds=1800, max_size=4096))
    )

    async def get(self, model_context: ModelContext, *, scope: tuple[str, ...] = ()) -> str | None:
        return self._choices.get(model_compatibility_key(model_context, scope=scope))

    async def remember(
        self, model_context: ModelContext, choice: str, *, scope: tuple[str, ...] = ()
    ) -> None:
        self._choices.put(model_compatibility_key(model_context, scope=scope), choice)


def model_compatibility_key(
    model_context: ModelContext, *, scope: tuple[str, ...] = ()
) -> tuple[str, ...]:
    provider_details = model_context.provider_details or {}
    revision = provider_details.get("revision")
    return (
        model_context.plugin,
        model_context.universal_id,
        model_context.source_model_id,
        get_model_provider_id(provider_details) or "",
        str(revision) if isinstance(revision, int) and not isinstance(revision, bool) else "",
    ) + scope
