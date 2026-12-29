"""SoAI - Studio image catalog projections [backend/orchestrator/scheduling/studio_image_catalog_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import SoAIError
from core.media.built_in_image_identity import is_built_in_image_universal_id
from core.models.model_info_fields import coerce_plugin_name
from core.studio.image_operations import studio_image_operations
from core.studio.task_projection import project_studio_image_member, project_studio_image_reason
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONDict, JSONValue

if TYPE_CHECKING:
    from core.media.image_capability_inspection import ImageDiscoveryVariantEvidence
    from core.media.image_contracts import ImageOperation
    from core.media.image_quantization import ImageQuantizationRequirements
    from core.orchestrator.routing_config import VirtualModelConfig
    from core.studio.capture_candidate import ImageCaptureCandidate

    type _MemberResolution = dict[ImageOperation, ImageCaptureCandidate | str]
    type _BackendResolutions = dict[str, str | SoAIError]

__all__ = (
    "StudioImageCatalogStructure",
    "StudioImageEntry",
    "StudioImageProjection",
    "project_studio_image_catalog",
    "project_studio_image_pools",
)


@dataclass(frozen=True, slots=True)
class StudioImageEntry:
    model: str
    name: str
    type: Literal["model", "pool"]
    members: tuple[str, ...]
    overrides: tuple[tuple[str, FrozenJsonDict], ...] = ()


@dataclass(frozen=True, slots=True)
class StudioImageProjection:
    entries: tuple[StudioImageEntry, ...]
    resolutions: dict[str, _MemberResolution]
    unqualified_backends: dict[str, str]
    variant_evidence: dict[str, ImageDiscoveryVariantEvidence]
    saved_values: dict[str, JSONDict] | None = None
    quantizations: dict[str, ImageQuantizationRequirements] = field(
        default_factory=dict[str, "ImageQuantizationRequirements"]
    )

    def candidates(self) -> tuple[ImageCaptureCandidate, ...]:
        return tuple(
            resolved
            for operations in self.resolutions.values()
            for resolved in operations.values()
            if not isinstance(resolved, str)
        )


@dataclass(frozen=True, slots=True)
class StudioImageCatalogStructure:
    projection: StudioImageProjection
    records: dict[str, JSONDict]
    pool_names: frozenset[str]

    def local_plugins(self) -> frozenset[str]:
        return frozenset(
            plugin
            for member in self.projection.resolutions
            if (record := self.records.get(member)) is not None
            and record.get("local_image_execution") is not None
            and (plugin := coerce_plugin_name(record)) is not None
        )

    def select_upscaler(self, model: str) -> StudioImageCatalogStructure | None:
        selected_type = "pool" if model in self.pool_names else "model"
        selected = next(
            (
                entry
                for entry in self.projection.entries
                if entry.model == model and entry.type == selected_type
            ),
            None,
        )
        if selected is None:
            return None
        projection = StudioImageProjection(
            (selected,),
            {
                member: {"image_upscale": self.projection.resolutions[member]["image_upscale"]}
                for member in selected.members
            },
            {},
            {
                member: evidence
                for member in selected.members
                if (evidence := self.projection.variant_evidence.get(member)) is not None
            },
            quantizations={
                member: requirements
                for member in selected.members
                if (requirements := self.projection.quantizations.get(member)) is not None
            },
        )
        return StudioImageCatalogStructure(
            projection,
            {member: self.records[member] for member in selected.members if member in self.records},
            frozenset({model}) if selected_type == "pool" else frozenset(),
        )


def project_studio_image_pools(
    virtual_models: dict[str, VirtualModelConfig],
) -> tuple[StudioImageEntry, ...]:
    return tuple(
        StudioImageEntry(
            name,
            name,
            "pool",
            tuple(dict.fromkeys(member.universal_id for member in pool.models)),
            tuple(
                (member.universal_id, freeze_json_dict(member.parameters))
                for member in pool.models
                if member.parameters
            ),
        )
        for name, pool in sorted(virtual_models.items())
        if pool.is_enabled
    )


def project_studio_image_catalog(
    projection: StudioImageProjection, backends: _BackendResolutions
) -> JSONDict:
    defaults = projection.saved_values or {}
    models: list[JSONValue] = []
    unavailable_models: list[JSONValue] = []
    for entry in projection.entries:
        operations: JSONDict = {}
        unavailable: JSONDict = {}
        overrides = dict(entry.overrides)
        for operation in studio_image_operations():
            candidates: list[JSONValue] = []
            excluded: list[JSONValue] = []
            options: list[JSONValue] = []
            for member in entry.members:
                resolved = projection.resolutions[member][operation]
                backend = (
                    backends[member]
                    if not isinstance(resolved, str) or member in projection.unqualified_backends
                    else None
                )
                if isinstance(backend, SoAIError):
                    resolved = project_studio_image_reason(
                        backend, default="image_backend_unavailable"
                    )
                if isinstance(resolved, str):
                    excluded.append({"model": member, "reason": resolved})
                    continue
                candidates.append(member)
                options.append(
                    project_studio_image_member(
                        resolved, defaults.get(member, {}), dict(overrides.get(member, {}))
                    )
                )
            if candidates:
                operations[operation] = {
                    "candidates": candidates,
                    "excluded": excluded,
                    "members": options,
                }
            else:
                unavailable[operation] = {"excluded": excluded}
        identity: JSONDict = {
            "model": entry.model,
            "name": entry.name,
            "type": entry.type,
            "built_in": is_built_in_image_universal_id(entry.model),
        }
        if entry.type == "model" and (requirements := projection.quantizations.get(entry.model)):
            identity["image_quantization"] = requirements.to_public_dict()
        if operations:
            models.append(
                {**identity, "operations": operations, "unavailable_operations": unavailable}
            )
        else:
            unavailable_models.append({**identity, "operations": unavailable})
    return {"models": models, "unavailable_models": unavailable_models}
