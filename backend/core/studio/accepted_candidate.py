"""SoAI - Immutable accepted image member parameters [backend/core/studio/accepted_candidate.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.types.dict import FrozenJsonDict, freeze_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_numbers import require_non_negative_int_strict
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("ImageAcceptedCandidate",)


@dataclass(frozen=True, slots=True)
class ImageAcceptedCandidate:
    snapshot: ImageExecutionSnapshot
    plugin_name: str
    parameters: FrozenJsonDict
    parameter_version: int
    resolved_parameters: FrozenJsonDict | None = None

    def __post_init__(self) -> None:
        require_canonical_trimmed_json_text(
            self.plugin_name, error_message="Accepted image member requires its plugin identity."
        )
        require_non_negative_int_strict(
            self.parameter_version, error_message="Accepted image parameter version is invalid."
        )

    def matches_contract(self, other: ImageAcceptedCandidate) -> bool:
        return (
            self.snapshot.matches_artifact_binding(other.snapshot)
            and self.plugin_name == other.plugin_name
            and self.parameters == other.parameters
            and self.parameter_version == other.parameter_version
            and self.resolved_parameters == other.resolved_parameters
        )

    def to_dict(self) -> JSONDict:
        return {
            "resolved_parameters": (
                dict(self.resolved_parameters) if self.resolved_parameters is not None else None
            ),
            "snapshot": self.snapshot.to_dict(),
            "plugin_name": self.plugin_name,
            "parameters": dict(self.parameters),
            "parameter_version": self.parameter_version,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageAcceptedCandidate:
        if not is_json_dict(value) or set(value) != {
            "resolved_parameters",
            "snapshot",
            "plugin_name",
            "parameters",
            "parameter_version",
        }:
            raise ValidationError("Accepted image member fields are invalid.")
        parameters = value["parameters"]
        if not is_json_dict(parameters):
            raise ValidationError("Accepted image member parameters must be an object.")
        resolved = value["resolved_parameters"]
        if resolved is not None and not is_json_dict(resolved):
            raise ValidationError("Accepted image resolved parameters are invalid.")
        return cls(
            ImageExecutionSnapshot.from_dict(value["snapshot"]),
            require_canonical_trimmed_json_text(
                value["plugin_name"],
                error_message="Accepted image member requires its plugin identity.",
            ),
            freeze_json_dict(parameters),
            require_non_negative_int_strict(
                value["parameter_version"],
                error_message="Accepted image parameter version is invalid.",
            ),
            freeze_json_dict(resolved) if resolved is not None else None,
        )
