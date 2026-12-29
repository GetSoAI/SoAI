"""SoAI - Affirmative model-owned local image execution declarations [backend/core/media/image_local_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.media.image_artifact_checksums import decode_image_artifact_checksums
from core.types.dict import FrozenJsonDict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("LocalImageExecutionDeclaration",)


@dataclass(frozen=True, slots=True)
class LocalImageExecutionDeclaration:
    artifact_revision: str
    artifact_checksums: FrozenJsonDict
    pipeline_implementation: str

    def __post_init__(self) -> None:
        require_canonical_trimmed_json_text(
            self.artifact_revision, error_message="Image artifact revision is invalid."
        )
        require_canonical_trimmed_json_text(
            self.pipeline_implementation, error_message="Image pipeline identity is invalid."
        )
        decode_image_artifact_checksums(dict(self.artifact_checksums))

    def to_dict(self) -> JSONDict:
        return {
            "execution_location": "local",
            "artifact_revision": self.artifact_revision,
            "artifact_checksums": dict(self.artifact_checksums),
            "pipeline_implementation": self.pipeline_implementation,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> LocalImageExecutionDeclaration:
        if (
            not is_json_dict(value)
            or set(value)
            != {
                "execution_location",
                "artifact_revision",
                "artifact_checksums",
                "pipeline_implementation",
            }
            or value["execution_location"] != "local"
        ):
            raise ValidationError(
                "Image execution requires an affirmative local runtime declaration."
            )
        return cls(
            artifact_revision=require_canonical_trimmed_json_text(
                value["artifact_revision"], error_message="Image artifact revision is invalid."
            ),
            artifact_checksums=decode_image_artifact_checksums(value["artifact_checksums"]),
            pipeline_implementation=require_canonical_trimmed_json_text(
                value["pipeline_implementation"],
                error_message="Image pipeline identity is invalid.",
            ),
        )
