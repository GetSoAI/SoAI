"""SoAI - Configured image phase limits [backend/core/studio/operation_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.config.protocols import ConfigProtocol
from core.errors.exceptions import ConfigurationError
from core.studio.image_execution import ImageExecutionRecord
from core.studio.operation_deadline import ImageOperationDeadline
from core.timing.epoch import epoch_ms
from core.validation.epoch import EPOCH_MS_MAX
from core.validation.strict_numbers import require_finite_float_strict

__all__ = (
    "IMAGE_TIMEOUT_CLEANUP_MESSAGE",
    "IMAGE_TIMEOUT_CLEANUP_PHASE",
    "IMAGE_NATIVE_CLEANUP_MESSAGE",
    "IMAGE_NATIVE_CLEANUP_PHASE",
    "image_initial_capacity_seconds",
    "resolve_image_admission_deadline",
    "resolve_image_execution_duration_ms",
    "resolve_image_response_timeout_seconds",
    "image_execution_expired",
    "image_execution_replay_expired",
)

IMAGE_TIMEOUT_CLEANUP_PHASE = "image_timeout_cleanup"
IMAGE_NATIVE_CLEANUP_PHASE = "image_native_cleanup"
IMAGE_NATIVE_CLEANUP_MESSAGE = (
    "The image backend is still stopping. Capacity remains reserved until cleanup is verified."
)
IMAGE_TIMEOUT_CLEANUP_MESSAGE = (
    "The image job exceeded its execution deadline. Its backend is still stopping, "
    "so capacity remains reserved until cleanup finishes."
)


def _duration(config: ConfigProtocol, field: str) -> int:
    seconds = require_finite_float_strict(
        config.get_float(f"MODELS.ROUTING.IMAGE_OPERATIONS.{field}"),
        error_message="Image phase limits must be finite.",
    )
    if seconds <= 0 or seconds > (EPOCH_MS_MAX - epoch_ms()) / 1000:
        raise ConfigurationError("Image phase limits must be positive and representable.")
    duration = int(seconds * 1000)
    if duration < 1:
        raise ConfigurationError("Image phase limits must be at least one millisecond.")
    return duration


def resolve_image_admission_deadline(config: ConfigProtocol) -> ImageOperationDeadline:
    duration = _duration(config, "ADMISSION_TIMEOUT_SEC")
    now = epoch_ms()
    return ImageOperationDeadline(now, duration, now + duration)


def resolve_image_execution_duration_ms(config: ConfigProtocol) -> int:
    return _duration(config, "EXECUTION_TIMEOUT_SEC")


def image_initial_capacity_seconds(execution_duration_ms: int) -> float:
    return execution_duration_ms / 1000


def resolve_image_response_timeout_seconds(config: ConfigProtocol) -> float:
    admission_ms = resolve_image_admission_deadline(config).duration_ms
    execution_ms = resolve_image_execution_duration_ms(config)
    return (admission_ms + execution_ms) / 1000 + image_initial_capacity_seconds(execution_ms)


def image_execution_expired(execution: ImageExecutionRecord, *, now_ms: int) -> bool:
    return (
        execution.execution_started_at_ms is not None
        and now_ms >= execution.execution_started_at_ms + execution.execution_duration_ms
    )


def image_execution_replay_expired(execution: ImageExecutionRecord, *, now_ms: int) -> bool:
    return (
        not execution.has_workspace_publication_to_reconcile
        and not execution.has_settled_studio_output
        and image_execution_expired(execution, now_ms=now_ms)
    )
