"""SoAI - Accepted image operation deadlines [backend/core/studio/operation_deadline.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from dataclasses import dataclass

from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.tasks.execution_budget import ExecutionBudget, ExecutionBudgetSource
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.epoch import require_unix_epoch_ms
from core.validation.record_fields import require_int

__all__ = (
    "DEFAULT_IMAGE_EXECUTION_DURATION_MS",
    "IMAGE_OPERATION_EXPIRED_MESSAGE",
    "ImageOperationDeadline",
)

DEFAULT_IMAGE_EXECUTION_DURATION_MS = 43_200_000


IMAGE_OPERATION_EXPIRED_MESSAGE = "The image operation reached its deadline before every output was saved. Review its saved outputs before submitting again."


@dataclass(frozen=True, slots=True)
class ImageOperationDeadline:
    accepted_at_ms: int
    duration_ms: int
    expires_at_ms: int

    def __post_init__(self) -> None:
        require_unix_epoch_ms(
            self.accepted_at_ms, error_message="Image acceptance time is invalid."
        )
        require_unix_epoch_ms(self.expires_at_ms, error_message="Image expiry time is invalid.")
        require_int(self.duration_ms, label="duration_ms", minimum=1, build_error=ValidationError)
        if self.expires_at_ms != self.accepted_at_ms + self.duration_ms:
            raise ValidationError("Image expiry must equal acceptance time plus duration.")

    def to_dict(self) -> JSONDict:
        return {
            "accepted_at_ms": self.accepted_at_ms,
            "duration_ms": self.duration_ms,
            "expires_at_ms": self.expires_at_ms,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageOperationDeadline:
        if not is_json_dict(value) or set(value) != {
            "accepted_at_ms",
            "duration_ms",
            "expires_at_ms",
        }:
            raise ValidationError("Image deadline fields are invalid.")
        return cls(
            require_unix_epoch_ms(
                value["accepted_at_ms"], error_message="Image acceptance time is invalid."
            ),
            require_int(
                value["duration_ms"], label="duration_ms", minimum=1, build_error=ValidationError
            ),
            require_unix_epoch_ms(
                value["expires_at_ms"], error_message="Image expiry time is invalid."
            ),
        )

    def restore_execution_budget(
        self, *, now_ms: int, observed_at_ms: int | None = None
    ) -> ExecutionBudget:
        require_unix_epoch_ms(now_ms, error_message="Current image operation time is invalid.")
        if now_ms < self.accepted_at_ms:
            raise ValidationError("The clock precedes the accepted image operation time.")
        if observed_at_ms is not None:
            require_unix_epoch_ms(
                observed_at_ms, error_message="Image clock checkpoint is invalid."
            )
            if observed_at_ms < self.accepted_at_ms or now_ms < observed_at_ms:
                raise ValidationError(
                    "The image operation clock moved behind its persisted checkpoint."
                )
        remaining_seconds = max(0, self.expires_at_ms - now_ms) / 1000.0
        current_monotonic = time.monotonic()
        deadline = MonotonicDeadline(current_monotonic + remaining_seconds)
        duration_seconds = self.duration_ms / 1000.0
        return ExecutionBudget(
            started_monotonic=deadline.deadline_monotonic - duration_seconds,
            deadline=deadline,
            source=ExecutionBudgetSource.CALLER_REQUEST,
            caller_deadline=deadline,
            caller_seconds=duration_seconds,
        )

    def require_open_for_acceptance(
        self, *, now_ms: int, admission_deadline: MonotonicDeadline | None = None
    ) -> None:
        if (
            (admission_deadline is not None and admission_deadline.expired())
            or now_ms < self.accepted_at_ms
            or now_ms >= self.expires_at_ms
        ):
            raise build_image_request_validation_error(
                "The image operation deadline expired before acceptance. Submit a new request.",
                reason="image_deadline_expired",
            )
