"""SoAI - Studio creation deletion requests, phases and limits [backend/core/studio/deletion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum

from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.mutations.identifiers import require_mutation_request_id
from core.studio.creation_batch import (
    read_studio_batch_task_id,
    require_distinct_studio_creation_ids,
    require_studio_batch_items,
)
from core.types.json import JSONDict
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = (
    "STUDIO_DELETION_ACTIVE_PHASES",
    "STUDIO_DELETION_ATTEMPT_DEADLINE_MS",
    "StudioDeletionPhase",
    "StudioDeletionRequest",
    "build_studio_deletion_expired_error",
    "read_studio_deletion_request",
    "studio_deletion_attempt_expired",
)

STUDIO_DELETION_ATTEMPT_DEADLINE_MS = 900_000


def studio_deletion_attempt_expired(attempt_started_at_ms: int, *, now_ms: int) -> bool:
    return now_ms - attempt_started_at_ms >= STUDIO_DELETION_ATTEMPT_DEADLINE_MS


def build_studio_deletion_expired_error() -> SoAITimeoutError:
    failure = SoAITimeoutError("Studio creation deletion exceeded its attempt deadline.")
    failure.public_message = (
        "Deleting this creation took too long and was stopped. Files already removed stay "
        "removed. Retry the deletion to continue."
    )
    failure.public_details = {"reason": "studio_deletion_expired"}
    return failure


class StudioDeletionPhase(StrEnum):
    PENDING = "pending"
    CANCELLING = "cancelling"
    CLEANING = "cleaning"
    DELETED = "deleted"
    FAILED = "failed"

    @property
    def active(self) -> bool:
        return self in STUDIO_DELETION_ACTIVE_PHASES


STUDIO_DELETION_ACTIVE_PHASES: frozenset[StudioDeletionPhase] = frozenset(
    {StudioDeletionPhase.PENDING, StudioDeletionPhase.CANCELLING, StudioDeletionPhase.CLEANING}
)


@dataclass(frozen=True, slots=True)
class StudioDeletionRequest:
    request_id: str
    task_ids: tuple[str, ...]

    @property
    def target_digest(self) -> str:
        return hashlib.sha256("\n".join(self.task_ids).encode("utf-8")).hexdigest()


def read_studio_deletion_request(payload: JSONDict) -> StudioDeletionRequest:
    if set(payload) != {"request_id", "task_ids"}:
        raise build_image_request_validation_error(
            "Studio deletion requires exactly request_id and task_ids.",
            param="task_ids",
            reason="studio_deletion_fields_invalid",
        )
    try:
        request_id = require_mutation_request_id(
            require_canonical_trimmed_json_text(
                payload["request_id"], error_message="Studio deletion request_id is invalid."
            )
        )
    except ValidationError as exception:
        raise build_image_request_validation_error(
            "Studio deletion requires a lowercase UUIDv7 request_id.",
            param="request_id",
            reason="image_request_field_invalid",
        ) from exception
    items = require_studio_batch_items(
        payload["task_ids"], param="task_ids", label="Studio creations"
    )
    task_ids = [
        read_studio_batch_task_id(item, param=f"task_ids[{position}]")
        for position, item in enumerate(items)
    ]
    require_distinct_studio_creation_ids(
        task_ids,
        param="task_ids",
        message="Each Studio creation can appear only once in a deletion request.",
    )
    return StudioDeletionRequest(request_id, tuple(sorted(task_ids)))
