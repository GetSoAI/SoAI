"""SoAI - Retained evidence for rejected durable image records [backend/core/studio/rejected_record.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.studio.image_execution import IMAGE_RECORD_CONTRACT_VERSION
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.integers import is_strict_int

__all__ = ("ImageRecordRejection", "IMAGE_RECORD_REJECTION_MESSAGE")

IMAGE_RECORD_REJECTION_MESSAGE = (
    "This image task cannot resume because its saved execution record is invalid or unsupported. "
    "Review the task diagnostics and update the application or plugin before submitting again. "
    "Its owned files remain retained for reconciliation."
)


@dataclass(frozen=True, slots=True)
class ImageRecordRejection:
    retained_metadata: str | None
    retained_result: str | None

    def to_dict(self) -> JSONDict:
        return {
            "type": "image_record_rejection",
            "contract_version": IMAGE_RECORD_CONTRACT_VERSION,
            "retained_metadata": self.retained_metadata,
            "retained_result": self.retained_result,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageRecordRejection:
        if not is_json_dict(value) or set(value) != {
            "type",
            "contract_version",
            "retained_metadata",
            "retained_result",
        }:
            raise ValidationError("Rejected image record evidence is invalid.")
        if (
            value["type"] != "image_record_rejection"
            or not is_strict_int(value["contract_version"])
            or value["contract_version"] != IMAGE_RECORD_CONTRACT_VERSION
        ):
            raise ValidationError("Rejected image record evidence is unsupported.")
        metadata, result = value["retained_metadata"], value["retained_result"]
        if (metadata is not None and not isinstance(metadata, str)) or (
            result is not None and not isinstance(result, str)
        ):
            raise ValidationError("Rejected image record evidence must preserve its original text.")
        return cls(metadata, result)
