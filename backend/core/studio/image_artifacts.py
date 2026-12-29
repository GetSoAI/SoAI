"""SoAI - Attempt-owned image artifact records [backend/core/studio/image_artifacts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.files.commit_receipt import FileCommitReceipt
from core.media.image_contracts import IMAGE_CONTENT_TYPES, ImageGeometry
from core.media.image_geometry import decode_image_geometry
from core.media.image_outcome_fields import (
    decode_image_actual_seed,
    decode_image_failure,
    encode_image_failure,
)
from core.media.image_runtime_result import ImageBlockedOutput, ImageFailedOutput
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.epoch import require_unix_epoch_ms
from core.validation.record_fields import require_int
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    type ImageArtifactOutcome = ImageProducedArtifact | ImageBlockedOutput | ImageFailedOutput

__all__ = (
    "validate_image_artifact_identities",
    "ImageProducedArtifact",
    "ImagePublicationState",
    "ImageArtifactAvailability",
    "decode_image_artifact_outcome",
    "encode_image_artifact_outcome",
    "image_outcomes_match_allowing_availability",
)


class ImagePublicationState(StrEnum):
    SAVED = "saved"
    UNSAVED = "unsaved"
    UNCERTAIN = "uncertain"


class ImageArtifactAvailability(StrEnum):
    AVAILABLE = "available"
    MISSING = "missing"
    REPLACED = "replaced"
    UNVERIFIED = "unverified"


def _with_image_availability(
    expected: ImageArtifactOutcome, observed: ImageArtifactOutcome
) -> ImageArtifactOutcome:
    if (
        isinstance(expected, ImageProducedArtifact)
        and expected.publication is ImagePublicationState.SAVED
        and isinstance(observed, ImageProducedArtifact)
    ):
        return replace(
            expected, availability=observed.availability, verified_at_ms=observed.verified_at_ms
        )
    return expected


def image_outcomes_match_allowing_availability(
    expected: tuple[ImageArtifactOutcome, ...], observed: tuple[ImageArtifactOutcome, ...]
) -> bool:
    return (
        len(expected) == len(observed)
        and any(
            isinstance(outcome, ImageProducedArtifact)
            and outcome.publication is ImagePublicationState.SAVED
            for outcome in expected
        )
        and all(
            _with_image_availability(before, after) == after
            for before, after in zip(expected, observed, strict=True)
        )
    )


@dataclass(frozen=True, slots=True)
class ImageProducedArtifact:
    index: int
    intent_id: str
    staged: FileCommitReceipt
    content_type: str
    geometry: ImageGeometry
    actual_seed: str | None
    publication: ImagePublicationState = ImagePublicationState.UNSAVED
    availability: ImageArtifactAvailability = ImageArtifactAvailability.UNVERIFIED
    receipt: FileCommitReceipt | None = None
    verified_at_ms: int | None = None

    def __post_init__(self) -> None:
        require_int(self.index, label="index", minimum=0, build_error=ValidationError)
        require_canonical_trimmed_json_text(
            self.intent_id, error_message="Image output intent is invalid."
        )
        if self.verified_at_ms is not None:
            require_unix_epoch_ms(
                self.verified_at_ms, error_message="Image verification time is invalid."
            )
            if self.publication is not ImagePublicationState.SAVED:
                raise ValidationError(
                    "Only saved image outputs can carry verification observations."
                )
        decode_image_actual_seed(self.actual_seed)
        decode_image_geometry({"width": self.geometry.width, "height": self.geometry.height})
        if self.content_type not in IMAGE_CONTENT_TYPES:
            raise ValidationError("Image output content type is invalid.")
        if self.staged.file_identity.size <= 0:
            raise ValidationError("Image output requires nonempty staged content.")
        if self.publication is ImagePublicationState.SAVED:
            if self.receipt is None:
                raise ValidationError("Saved image output requires its publication receipt.")
            if (
                self.receipt.sha256_hex != self.staged.sha256_hex
                or self.receipt.file_identity.size != self.staged.file_identity.size
            ):
                raise ValidationError(
                    "Saved image output differs from its recorded staged content."
                )
        elif self.receipt is not None:
            raise ValidationError(
                "A verified publication receipt must retain saved publication state."
            )
        if (
            self.publication is not ImagePublicationState.SAVED
            and self.availability is not ImageArtifactAvailability.UNVERIFIED
        ):
            raise ValidationError("Unsaved image output cannot claim saved-file availability.")

    def to_dict(self) -> JSONDict:
        return {
            "type": "produced",
            "index": self.index,
            "intent_id": self.intent_id,
            "staged": self.staged.to_dict(),
            "content_type": self.content_type,
            "geometry": {"width": self.geometry.width, "height": self.geometry.height},
            "actual_seed": self.actual_seed,
            "publication": self.publication.value,
            "availability": self.availability.value,
            "verified_at_ms": self.verified_at_ms,
            "receipt": self.receipt.to_dict() if self.receipt is not None else None,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageProducedArtifact:
        if (
            not is_json_dict(value)
            or set(value)
            != {
                "type",
                "index",
                "intent_id",
                "staged",
                "content_type",
                "geometry",
                "actual_seed",
                "publication",
                "availability",
                "verified_at_ms",
                "receipt",
            }
            or value["type"] != "produced"
        ):
            raise ValidationError("Image artifact fields are invalid.")
        publication_value = value["publication"]
        availability_value = value["availability"]
        if not isinstance(publication_value, str) or not isinstance(availability_value, str):
            raise ValidationError("Image publication or availability state is invalid.")
        try:
            publication = ImagePublicationState(publication_value)
            availability = ImageArtifactAvailability(availability_value)
        except ValueError as exception:
            raise ValidationError(
                "Image publication or availability state is invalid."
            ) from exception
        return cls(
            index=require_int(
                value["index"], label="index", minimum=0, build_error=ValidationError
            ),
            intent_id=require_canonical_trimmed_json_text(
                value["intent_id"], error_message="Image output intent is invalid."
            ),
            staged=FileCommitReceipt.from_dict(value["staged"]),
            content_type=require_canonical_trimmed_json_text(
                value["content_type"], error_message="Image output content type is invalid."
            ),
            geometry=decode_image_geometry(value["geometry"]),
            actual_seed=decode_image_actual_seed(value["actual_seed"]),
            verified_at_ms=(
                require_unix_epoch_ms(
                    value["verified_at_ms"], error_message="Image verification time is invalid."
                )
                if value["verified_at_ms"] is not None
                else None
            ),
            publication=publication,
            availability=availability,
            receipt=(
                FileCommitReceipt.from_dict(value["receipt"])
                if value["receipt"] is not None
                else None
            ),
        )


def decode_image_artifact_outcome(value: JSONValue) -> ImageArtifactOutcome:
    if not is_json_dict(value):
        raise ValidationError("Image artifact outcome must be an object.")
    if value.get("type") == "produced":
        return ImageProducedArtifact.from_dict(value)
    index = require_int(value.get("index"), label="index", minimum=0, build_error=ValidationError)
    if value.get("type") == "blocked":
        if set(value) != {"type", "index", "reason"} or value["reason"] != "content_filter":
            raise ValidationError("Blocked image outcome must declare content filtering.")
        return ImageBlockedOutput(index)
    if value.get("type") == "failed" and set(value) == {"type", "index", "error"}:
        return ImageFailedOutput(index, decode_image_failure(value["error"]))
    raise ValidationError("Image artifact outcome type or fields are invalid.")


def encode_image_artifact_outcome(value: ImageArtifactOutcome) -> JSONDict:
    if isinstance(value, ImageProducedArtifact):
        return value.to_dict()
    if isinstance(value, ImageBlockedOutput):
        return {"type": "blocked", "index": value.index, "reason": value.reason}
    return {"type": "failed", "index": value.index, "error": encode_image_failure(value.error)}


def validate_image_artifact_identities(outputs: tuple[ImageProducedArtifact, ...]) -> None:
    intent_ids: set[str] = set()
    staged_paths: set[tuple[str, str]] = set()
    saved_paths: set[tuple[str, str]] = set()
    for outcome in outputs:
        staged_path = (outcome.staged.root_path, outcome.staged.relative_path)
        if outcome.intent_id in intent_ids or staged_path in staged_paths:
            raise ValidationError("Image output intents must own independent staged content.")
        intent_ids.add(outcome.intent_id)
        staged_paths.add(staged_path)
        if outcome.receipt is not None:
            saved_path = (outcome.receipt.root_path, outcome.receipt.relative_path)
            if saved_path in saved_paths:
                raise ValidationError("Image output receipts must identify distinct publications.")
            saved_paths.add(saved_path)
