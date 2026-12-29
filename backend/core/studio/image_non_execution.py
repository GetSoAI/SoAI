"""SoAI - Verified evidence that an authorized image attempt did not execute [backend/core/studio/image_non_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.studio.image_execution import IMAGE_RECORD_CONTRACT_VERSION
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_int
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = ("ImageNonExecutionProof",)


@dataclass(frozen=True, slots=True)
class ImageNonExecutionProof:
    attempt_token: str
    snapshot: ImageExecutionSnapshot

    def __post_init__(self) -> None:
        require_canonical_trimmed_json_text(
            self.attempt_token, error_message="Image non-execution proof token is invalid."
        )

    def to_dict(self) -> JSONDict:
        return {
            "contract_version": IMAGE_RECORD_CONTRACT_VERSION,
            "type": "not_executed",
            "attempt_token": self.attempt_token,
            "snapshot": self.snapshot.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageNonExecutionProof:
        if not is_json_dict(value) or set(value) != {
            "contract_version",
            "type",
            "attempt_token",
            "snapshot",
        }:
            raise ValidationError("Image non-execution proof fields are invalid.")
        version = require_int(
            value["contract_version"],
            label="contract_version",
            minimum=1,
            build_error=ValidationError,
        )
        if version != IMAGE_RECORD_CONTRACT_VERSION or value["type"] != "not_executed":
            raise ValidationError("Image non-execution proof contract is unsupported.")
        return cls(
            require_canonical_trimmed_json_text(
                value["attempt_token"], error_message="Image non-execution proof token is invalid."
            ),
            ImageExecutionSnapshot.from_dict(value["snapshot"]),
        )
