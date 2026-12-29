"""SoAI - Accepted image artifact and runtime binding [backend/core/studio/image_execution_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.media.image_artifact_checksums import decode_image_artifact_checksums
from core.media.image_execution_binding import ImageExecutionBinding
from core.types.dict import FrozenJsonDict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_int
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("ImageExecutionSnapshot",)


@dataclass(frozen=True, slots=True)
class ImageExecutionSnapshot:
    binding: ImageExecutionBinding
    universal_id: str
    source_model_id: str
    runtime_id: str
    artifact_revision: str
    artifact_checksums: FrozenJsonDict
    installed_variant: str
    pipeline_implementation: str
    lifecycle_epoch: int | None

    def __post_init__(self) -> None:
        for value in (
            self.universal_id,
            self.source_model_id,
            self.runtime_id,
            self.artifact_revision,
            self.installed_variant,
            self.pipeline_implementation,
        ):
            require_canonical_trimmed_json_text(
                value, error_message="Image execution identity is invalid."
            )
        if self.lifecycle_epoch is not None:
            require_int(
                self.lifecycle_epoch,
                label="lifecycle_epoch",
                minimum=0,
                build_error=ValidationError,
            )
        if ImageExecutionBinding.from_dict(self.binding.to_dict()) != self.binding:
            raise ValidationError("Image execution binding must retain its canonical identity.")
        decode_image_artifact_checksums(dict(self.artifact_checksums))

    def matches_artifact_binding(self, other: ImageExecutionSnapshot) -> bool:
        return (
            self.binding == other.binding
            and self.universal_id == other.universal_id
            and self.source_model_id == other.source_model_id
            and self.artifact_revision == other.artifact_revision
            and self.artifact_checksums == other.artifact_checksums
            and self.installed_variant == other.installed_variant
            and self.pipeline_implementation == other.pipeline_implementation
        )

    def to_dict(self) -> JSONDict:
        return {
            "binding": self.binding.to_dict(),
            "universal_id": self.universal_id,
            "source_model_id": self.source_model_id,
            "runtime_id": self.runtime_id,
            "artifact_revision": self.artifact_revision,
            "artifact_checksums": dict(self.artifact_checksums),
            "installed_variant": self.installed_variant,
            "pipeline_implementation": self.pipeline_implementation,
            "lifecycle_epoch": self.lifecycle_epoch,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageExecutionSnapshot:
        if not is_json_dict(value) or set(value) != {
            "binding",
            "universal_id",
            "source_model_id",
            "runtime_id",
            "artifact_revision",
            "artifact_checksums",
            "installed_variant",
            "pipeline_implementation",
            "lifecycle_epoch",
        }:
            raise ValidationError("Image execution snapshot fields are invalid.")
        return cls(
            binding=ImageExecutionBinding.from_dict(value["binding"]),
            universal_id=require_canonical_trimmed_json_text(
                value["universal_id"], error_message="Image execution identity is invalid."
            ),
            source_model_id=require_canonical_trimmed_json_text(
                value["source_model_id"], error_message="Image source model identity is invalid."
            ),
            runtime_id=require_canonical_trimmed_json_text(
                value["runtime_id"], error_message="Image runtime identity is invalid."
            ),
            artifact_revision=require_canonical_trimmed_json_text(
                value["artifact_revision"], error_message="Image execution identity is invalid."
            ),
            artifact_checksums=decode_image_artifact_checksums(value["artifact_checksums"]),
            installed_variant=require_canonical_trimmed_json_text(
                value["installed_variant"], error_message="Image execution identity is invalid."
            ),
            pipeline_implementation=require_canonical_trimmed_json_text(
                value["pipeline_implementation"],
                error_message="Image execution identity is invalid.",
            ),
            lifecycle_epoch=(
                require_int(
                    value["lifecycle_epoch"],
                    label="lifecycle_epoch",
                    minimum=0,
                    build_error=ValidationError,
                )
                if value["lifecycle_epoch"] is not None
                else None
            ),
        )
