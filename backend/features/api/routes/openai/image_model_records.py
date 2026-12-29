"""SoAI - Batched image reference records [backend/features/api/routes/openai/image_model_records.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from core.models.reference_resolution import resolve_model_reference

if TYPE_CHECKING:
    from core.models.reference_resolution import ResolvedModelReference
    from core.types.json import JSONDict
    from features.api.runtime.context import ApiContext

__all__ = ("load_openai_image_model_records",)


async def load_openai_image_model_records(
    api_context: ApiContext,
    model_names: Sequence[str],
    *,
    catalog_universal_ids: Mapping[str, str] | None = None,
) -> dict[str, tuple[JSONDict, ...]]:
    dependencies = api_context.dependencies
    references: dict[str, ResolvedModelReference] = {}
    identities: dict[str, None] = {}
    for name in dict.fromkeys(model_names):
        reference = await resolve_model_reference(
            model_name=name,
            catalog_universal_id=(
                catalog_universal_ids.get(name) if catalog_universal_ids is not None else None
            ),
            model_resolution_service=dependencies.model_resolution_service,
            virtual_model_get=dependencies.model_virtual_model_service.virtual_model_get,
        )
        if reference is not None and reference.is_enabled:
            references[name] = reference
            identities.update(dict.fromkeys(reference.universal_ids))
    records = (
        await dependencies.model_information_service.model_get_info_batch(list(identities))
        if identities
        else {}
    )
    return {
        name: tuple(
            records[identity] for identity in reference.universal_ids if identity in records
        )
        for name, reference in references.items()
    }
