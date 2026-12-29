"""SoAI - Durable image terminal authority for task merges [backend/core/tasks/image_terminal_state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.media.image_outcome_fields import decode_image_failure, encode_image_failure
from core.studio.image_terminal_result import ImageFinalizationClaim, ImageTerminalResult
from core.studio.rejected_record import ImageRecordRejection
from core.studio.task_metadata import has_image_task_metadata
from core.tasks.enums import TaskStatus
from core.tasks.errors import TaskFinalizationPersistenceError
from core.tasks.protocols_serialization import TaskSerializationSurfaceProtocol

if TYPE_CHECKING:
    from core.errors.payload import ErrorPublicPayload
    from core.tasks.orchestration_context import OrchestrationContext

__all__ = (
    "build_image_finalization_claim",
    "select_image_terminal_owner",
    "merge_image_terminal_timeout_context",
)


def merge_image_terminal_timeout_context(
    context: OrchestrationContext | None,
    incoming_context: OrchestrationContext | None,
    terminal: TaskSerializationSurfaceProtocol,
) -> OrchestrationContext | None:
    claim = context.execution_timeout_claim if context is not None else None
    if context is None or claim is None or "image_record_rejected" in terminal.metadata:
        return None
    if terminal.status is not TaskStatus.FAILED or (
        terminal.error_type != str(claim.public_error.code)
        or terminal.public_error_message != claim.public_error.message
    ):
        return None
    result = ImageTerminalResult.from_dict(terminal.result)
    result.require_runtime_authority(context.tracking_id, context.image_execution)
    incoming_claim = (
        incoming_context.execution_timeout_claim if incoming_context is not None else None
    )
    if incoming_context is not None and incoming_claim is not None:
        result.require_runtime_authority(
            incoming_context.tracking_id, incoming_context.image_execution
        )
        if (
            incoming_claim.delivery_version != claim.delivery_version
            or incoming_claim.public_error != claim.public_error
        ):
            raise StateError("Image timeout delivery claims conflict for the terminal owner.")
        if incoming_claim.delivery_started:
            claim = incoming_claim
    return replace(
        context,
        image_execution=result.execution,
        execution_timeout_claim=claim,
        delivery_in_progress=True,
        delivery_version=claim.delivery_version,
    )


def build_image_finalization_claim(
    task: TaskSerializationSurfaceProtocol,
    *,
    public_error: ErrorPublicPayload | None = None,
) -> ImageFinalizationClaim | None:
    context = task.orchestration_context
    execution = context.image_execution if context is not None else None
    if execution is None:
        if has_image_task_metadata(task.metadata):
            raise TaskFinalizationPersistenceError(
                "Accepted image work has no execution authority."
            )
        return None
    if context is None:
        raise TaskFinalizationPersistenceError("Accepted image work has no routing authority.")
    return ImageFinalizationClaim(
        execution,
        context.tracking_id,
        task.status.value,
        failure=(
            decode_image_failure(encode_image_failure(public_error))
            if public_error is not None
            else None
        ),
    )


def select_image_terminal_owner[TaskSurface: TaskSerializationSurfaceProtocol](
    current: TaskSurface, incoming: TaskSurface
) -> TaskSurface | None:
    if "image_record_rejected" in current.metadata or "image_record_rejected" in incoming.metadata:
        selected = current if "image_record_rejected" in current.metadata else incoming
        other = incoming if selected is current else current
        ImageRecordRejection.from_dict(selected.result)
        if selected.status is not TaskStatus.FAILED:
            raise StateError("Rejected image evidence requires its historical failed outcome.")
        if other.status.is_terminal() and (
            other.status != selected.status
            or other.completed_at_ms != selected.completed_at_ms
            or other.result != selected.result
        ):
            raise StateError("Rejected image ownership cannot replace another terminal outcome.")
        return selected
    current_context = current.orchestration_context
    incoming_context = incoming.orchestration_context
    current_owned = has_image_task_metadata(current.metadata) or (
        current_context is not None and current_context.image_execution is not None
    )
    incoming_owned = has_image_task_metadata(incoming.metadata) or (
        incoming_context is not None and incoming_context.image_execution is not None
    )
    if not current_owned and not incoming_owned:
        return None
    current_result = (
        ImageTerminalResult.from_dict(current.result) if current.status.is_terminal() else None
    )
    incoming_result = (
        ImageTerminalResult.from_dict(incoming.result) if incoming.status.is_terminal() else None
    )
    if current_result is None:
        return incoming if incoming_result is not None else None
    if incoming_result is None:
        return current
    if current.status != incoming.status or current.completed_at_ms != incoming.completed_at_ms:
        raise StateError("Image settlement cannot change its historical terminal outcome.")
    if current_result.failure != incoming_result.failure:
        raise StateError("Image settlement cannot change its historical failure cause.")
    current_execution, incoming_execution = current_result.execution, incoming_result.execution
    if (
        current_result.tracking_id != incoming_result.tracking_id
        or not current_execution.matches_attempt_authority(incoming_execution)
    ):
        raise StateError("Image terminal settlement cannot replace its execution authority.")
    if incoming_execution.update_sequence > current_execution.update_sequence:
        if incoming_execution.clock_observed_at_ms < current_execution.clock_observed_at_ms:
            raise StateError("Image settlement cannot move its clock checkpoint backwards.")
        return incoming
    if (
        incoming_execution.update_sequence == current_execution.update_sequence
        and incoming_result.to_dict() != current_result.to_dict()
    ):
        raise StateError("Image terminal ownership facts conflict at the same sequence.")
    return current
