"""SoAI - Truthful causes for incomplete image outcome sets [backend/core/studio/image_outcome_classification.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from core.errors.error_types import ErrorType
from core.errors.exceptions import ModelOutputContractError, SoAIError, ValidationError
from core.errors.external_service_exception import ExternalServiceError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.errors.status_mapping import error_type_to_status_code
from core.media.image_outcome_fields import project_image_failure_details
from core.media.image_runtime_result import ImageFailedOutput
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.types.json import JSONDict, JSONValue

if TYPE_CHECKING:
    from core.studio.image_artifacts import ImageArtifactOutcome

__all__ = ("ImageOutcomeFailure", "build_incomplete_image_failure")


class ImageOutcomeFailure(ExternalServiceError):
    __slots__ = ()


def _status_for_code(code: str, fallback: int) -> int:
    try:
        return error_type_to_status_code(ErrorType(code))
    except ValueError:
        return fallback


def build_incomplete_image_failure(
    outcomes: Sequence[ImageArtifactOutcome], requested_count: int
) -> SoAIError | None:
    saved: list[JSONValue] = []
    unsaved: list[int] = []
    failed: list[ImageFailedOutput] = []
    blocked: list[JSONValue] = []
    for outcome in outcomes:
        if isinstance(outcome, ImageProducedArtifact):
            if outcome.publication is ImagePublicationState.SAVED:
                saved.append(outcome.index)
            else:
                unsaved.append(outcome.index)
        elif isinstance(outcome, ImageFailedOutput):
            failed.append(outcome)
        else:
            blocked.append(outcome.index)
    if not unsaved and not failed and not blocked:
        return None
    failed_indices: list[JSONValue] = [*sorted([*unsaved, *(outcome.index for outcome in failed)])]
    details: JSONDict = {
        "requested_count": requested_count,
        "saved_indices": saved,
        "failed_indices": failed_indices,
        "blocked_indices": blocked,
    }
    failure: SoAIError
    if unsaved:
        failure = ModelOutputContractError("Image execution did not save every requested output.")
        payload = ErrorPublicPayload(
            code=failure.code,
            message="The image backend did not produce every requested output. Review the operation's saved and failed outputs before submitting again.",
            details=details,
            http_status=failure.http_status,
        )
    elif failed:
        cause = next(
            (
                outcome.error
                for outcome in failed
                if outcome.error.code == ErrorType.MODEL_OUTPUT_CONTRACT.value
            ),
            failed[0].error,
        )
        failure = (
            ModelOutputContractError(cause.message)
            if cause.code == ErrorType.MODEL_OUTPUT_CONTRACT.value
            else ImageOutcomeFailure(cause.message)
        )
        payload = ErrorPublicPayload(
            code=cause.code,
            message=cause.message,
            param=cause.param,
            details={**(project_image_failure_details(cause.details) or {}), **details},
            http_status=_status_for_code(str(cause.code), failure.http_status),
        )
    else:
        failure = ValidationError("The model content filter blocked requested image outputs.")
        payload = ErrorPublicPayload(
            code=failure.code,
            message=f"The model's content filter blocked {len(blocked)} of {requested_count} requested images. Revise the prompt and submit again.",
            param="prompt",
            details={**details, "reason": "content_filter"},
            http_status=failure.http_status,
        )
    apply_public_error_payload(failure, payload)
    return failure
