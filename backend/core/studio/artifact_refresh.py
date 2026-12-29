"""SoAI - Transient Studio saved-output refresh results [backend/core/studio/artifact_refresh.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from core.errors.exceptions import (
    ConcurrencyError,
    NotFoundError,
    SecurityError,
    SoAIError,
    SoAITimeoutError,
    ValidationError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.media.image_input_snapshot import ImageInputSnapshot
from core.media.image_outcome_fields import encode_image_failure
from core.studio.image_artifacts import (
    ImageArtifactAvailability,
    ImageProducedArtifact,
    ImagePublicationState,
)
from core.types.json import JSONDict, JSONValue
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from collections.abc import Iterable

    from core.studio.image_execution import ImageExecutionRecord
    from core.studio.workspace_binding import ImageWorkspaceBinding

__all__ = (
    "StudioArtifactOwner",
    "StudioSavedOutput",
    "StudioArtifactObservation",
    "StudioArtifactObservationsWrite",
    "StudioArtifactSnapshot",
    "StudioVerificationPage",
    "StudioComparisonSource",
    "missing_comparison_source",
    "StudioOutputRefresh",
    "StudioOutputRefreshOutcome",
    "build_studio_verification_timeout",
    "missing_artifact",
    "studio_artifact_record_changed",
    "studio_artifact_workspace_changed",
    "revalidate_studio_output_refreshes",
    "classify_receipt_observation",
)


@dataclass(frozen=True, slots=True)
class StudioArtifactSnapshot:
    image_bytes: bytes
    content_type: str
    workspace_path: str
    sha256: str
    download_filename: str


@dataclass(frozen=True, slots=True)
class StudioArtifactObservation:
    output: ImageProducedArtifact
    availability: ImageArtifactAvailability
    observed_at_ms: int


@dataclass(frozen=True, slots=True)
class StudioArtifactObservationsWrite:
    indices: tuple[int, ...]
    execution: ImageExecutionRecord | None = None


@dataclass(frozen=True, slots=True)
class StudioArtifactOwner:
    task_id: str
    user_id: int
    created_at_ms: int
    tracking_id: str
    execution: ImageExecutionRecord
    workspace: ImageWorkspaceBinding
    maximum_bytes: int
    account: JSONDict = field(compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class StudioSavedOutput:
    owner: StudioArtifactOwner
    output: ImageProducedArtifact
    receipt: FileCommitReceipt


@dataclass(frozen=True, slots=True)
class StudioVerificationPage:
    owner: StudioArtifactOwner
    outputs: tuple[tuple[int, ImagePublicationState | None], ...]
    next_after_index: int | None
    saved: tuple[ImageProducedArtifact, ...] = ()


@dataclass(frozen=True, slots=True)
class StudioComparisonSource:
    original: ImageInputSnapshot
    output: FileCommitReceipt
    maximum_bytes: int
    workspace: ImageWorkspaceBinding
    account: JSONDict = field(compare=False, repr=False)


def missing_comparison_source() -> NotFoundError:
    failure = NotFoundError("Studio output has no readable original.")
    failure.public_message = (
        "The original image is unavailable. Open another output to compare its images."
    )
    return failure


def missing_artifact() -> NotFoundError:
    failure = NotFoundError("Studio artifact has no authorized recorded save receipt.")
    failure.public_message = "This saved image is unavailable. Refresh the operation and select an output with a recorded save."
    return failure


def classify_receipt_observation(failure: SoAIError) -> ImageArtifactAvailability | None:
    if isinstance(failure, NotFoundError):
        return ImageArtifactAvailability.MISSING
    if isinstance(failure, FileContentChangedError):
        return ImageArtifactAvailability.REPLACED
    return None


def build_studio_verification_timeout() -> SoAITimeoutError:
    failure = SoAITimeoutError("Studio output verification exceeded its request deadline.")
    failure.public_message = "Checking the saved images took too long, so some were not checked. Their last observed state is shown. Retry the refresh later."
    return failure


class StudioOutputRefreshOutcome(StrEnum):
    OBSERVED = "observed"
    INCONCLUSIVE = "inconclusive"
    NOT_STARTED = "not_started"


@dataclass(frozen=True, slots=True)
class StudioOutputRefresh:
    index: int
    outcome: StudioOutputRefreshOutcome
    failure: ErrorPublicPayload | None = None
    receipt: FileCommitReceipt | None = None

    def __post_init__(self) -> None:
        require_non_negative_int_strict(
            self.index, error_message="Studio refresh output index must be nonnegative."
        )
        observed = self.outcome is StudioOutputRefreshOutcome.OBSERVED
        if observed != (self.failure is None) or observed != (self.receipt is not None):
            raise ValidationError(
                "A Studio refresh requires either its observed receipt or its cause."
            )

    def to_dict(self) -> JSONDict:
        return {
            "index": self.index,
            "outcome": self.outcome.value,
            "error": encode_image_failure(self.failure) if self.failure is not None else None,
        }


def studio_artifact_record_changed() -> ConcurrencyError:
    failure = ConcurrencyError("Studio artifact verification lost its recorded owner.")
    failure.public_message = (
        "The image record changed during verification. Refresh the operation and retry the read."
    )
    return failure


def revalidate_studio_output_refreshes(
    current: Iterable[ImageProducedArtifact],
    refreshes: Iterable[StudioOutputRefresh],
) -> list[JSONValue]:
    current_receipts = {output.index: output.receipt for output in current}
    return [
        (
            StudioOutputRefresh(
                refresh.index,
                StudioOutputRefreshOutcome.INCONCLUSIVE,
                project_public_error(studio_artifact_record_changed()),
            )
            if refresh.outcome is StudioOutputRefreshOutcome.OBSERVED
            and refresh.receipt != current_receipts.get(refresh.index)
            else refresh
        ).to_dict()
        for refresh in refreshes
        if refresh.index in current_receipts
    ]


def studio_artifact_workspace_changed() -> SecurityError:
    failure = SecurityError("Studio artifact workspace authorization changed.")
    failure.public_message = (
        "This image was saved in a different workspace. Switch back to that workspace to open it."
    )
    return failure
