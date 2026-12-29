"""SoAI - Qualified local image runtime attempt authority [backend/core/studio/image_attempt_authority.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import StateError, ValidationError
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.studio.image_execution import (
    IMAGE_RECORD_CONTRACT_VERSION,
    ImageExecutionRecord,
    ImageExecutionSafety,
)
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_int
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("ImageAttemptAuthority",)


@dataclass(frozen=True, slots=True)
class ImageAttemptAuthority:
    attempt_token: str
    snapshot: ImageExecutionSnapshot

    def __post_init__(self) -> None:
        require_canonical_trimmed_json_text(
            self.attempt_token, error_message="Image runtime attempt token is invalid."
        )
        if self.snapshot.lifecycle_epoch is None:
            raise ValidationError("Image runtime authority requires a bound lifecycle epoch.")

    @classmethod
    def create(cls, snapshot: ImageExecutionSnapshot) -> ImageAttemptAuthority:
        return cls(create_prefixed_hex_id("image-attempt"), snapshot)

    @classmethod
    def from_execution(cls, execution: ImageExecutionRecord) -> ImageAttemptAuthority:
        if (
            execution.safety is not ImageExecutionSafety.MAY_HAVE_EXECUTED
            or execution.attempt_token is None
        ):
            raise StateError("Image runtime invocation requires its authorized attempt marker.")
        return cls(execution.attempt_token, execution.snapshot)

    def to_dict(self) -> JSONDict:
        return {
            "contract_version": IMAGE_RECORD_CONTRACT_VERSION,
            "attempt_token": self.attempt_token,
            "snapshot": self.snapshot.to_dict(),
        }

    def require_completed_response(self, value: JSONValue) -> JSONDict:
        if not is_json_dict(value) or set(value) != {"type", "image_execution", "result"}:
            raise ValidationError("Qualified image completion fields are invalid.")
        if value["type"] != "completed":
            raise ValidationError("Image runtime did not establish completed execution.")
        authority = ImageAttemptAuthority.from_dict(value["image_execution"])
        if authority.to_dict() != self.to_dict():
            raise ValidationError("Image runtime completion has different attempt authority.")
        result = value["result"]
        if not is_json_dict(result):
            raise ValidationError("Image runtime completion requires its indexed batch.")
        return result

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageAttemptAuthority:
        if not is_json_dict(value) or set(value) != {
            "contract_version",
            "attempt_token",
            "snapshot",
        }:
            raise ValidationError("Image runtime authority fields are invalid.")
        version = require_int(
            value["contract_version"],
            label="contract_version",
            minimum=1,
            build_error=ValidationError,
        )
        if version != IMAGE_RECORD_CONTRACT_VERSION:
            raise ValidationError("Image runtime authority contract is unsupported.")
        return cls(
            require_canonical_trimmed_json_text(
                value["attempt_token"], error_message="Image runtime attempt token is invalid."
            ),
            ImageExecutionSnapshot.from_dict(value["snapshot"]),
        )
