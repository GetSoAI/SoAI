"""SoAI - Model context for provider requests [backend/core/models/model_context.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_dict

__all__ = ("ModelContext", "image_artifact_evidence", "snapshot_model_context")


@dataclass(slots=True)
class ModelContext:
    universal_id: str
    source_model_id: str
    plugin: str
    model_path: str | None = None
    parameters: JSONDict = field(default_factory=dict[str, JSONValue])
    provider_details: JSONDict | None = None
    reasoning_effort_omitted: bool = False
    artifact_evidence: JSONDict | None = None


def image_artifact_evidence(info: Mapping[str, JSONValue]) -> JSONDict | None:
    observation = info.get("artifact_observation")
    declaration = info.get("local_image_execution")
    if not isinstance(observation, dict) or not isinstance(declaration, dict):
        return None
    components = observation.get("settled_components")
    if not isinstance(components, dict) or not components:
        return None
    return copy_json_dict(
        {
            "artifact_observation": {
                "artifact_id": observation.get("artifact_id"),
                "settled_components": components,
            },
            "local_image_execution": declaration,
        }
    )


def snapshot_model_context(context: ModelContext) -> ModelContext:
    return replace(
        context,
        parameters=copy_json_dict(context.parameters),
        artifact_evidence=(
            copy_json_dict(context.artifact_evidence)
            if context.artifact_evidence is not None
            else None
        ),
        provider_details=(
            copy_json_dict(context.provider_details)
            if context.provider_details is not None
            else None
        ),
    )
