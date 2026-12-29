"""SoAI - Bounded counted Studio output progress [backend/core/studio/output_progress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_runtime_result import ImageBlockedOutput, ImageFailedOutput
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.output_count import require_studio_total_count
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from core.studio.image_artifacts import ImageArtifactOutcome

__all__ = ("StudioOutputProgress", "is_settled_studio_output", "can_continue_studio_output")


def is_settled_studio_output(outcome: ImageArtifactOutcome) -> bool:
    return (
        not isinstance(outcome, ImageProducedArtifact)
        or outcome.publication is ImagePublicationState.SAVED
    )


def can_continue_studio_output(outcome: ImageArtifactOutcome) -> bool:
    if isinstance(outcome, ImageFailedOutput):
        return (outcome.error.details or {}).get("reason") == "image_output_isolated"
    return is_settled_studio_output(outcome)


@dataclass(frozen=True, slots=True)
class StudioOutputProgress:
    total: int
    saved: int = 0
    failed: int = 0
    blocked: int = 0

    def __post_init__(self) -> None:
        require_studio_total_count(self.total)
        for count in (self.saved, self.failed, self.blocked):
            require_non_negative_int_strict(count, error_message="Image progress is invalid.")
        if self.settled > self.total:
            raise ValidationError("Image progress exceeds the accepted total.")

    @property
    def settled(self) -> int:
        return self.saved + self.failed + self.blocked

    def include(self, outcome: ImageArtifactOutcome) -> StudioOutputProgress:
        if not is_settled_studio_output(outcome):
            return self
        return StudioOutputProgress(
            self.total,
            self.saved + isinstance(outcome, ImageProducedArtifact),
            self.failed + isinstance(outcome, ImageFailedOutput),
            self.blocked + isinstance(outcome, ImageBlockedOutput),
        )

    def to_dict(self) -> JSONDict:
        return {
            "total": self.total,
            "saved": self.saved,
            "failed": self.failed,
            "blocked": self.blocked,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> StudioOutputProgress:
        if not is_json_dict(value) or set(value) != {"total", "saved", "failed", "blocked"}:
            raise ValidationError("Image progress fields are invalid.")
        return cls(
            require_studio_total_count(value["total"]),
            require_non_negative_int_strict(
                value["saved"], error_message="Image saved count is invalid."
            ),
            require_non_negative_int_strict(
                value["failed"], error_message="Image failed count is invalid."
            ),
            require_non_negative_int_strict(
                value["blocked"], error_message="Image blocked count is invalid."
            ),
        )
