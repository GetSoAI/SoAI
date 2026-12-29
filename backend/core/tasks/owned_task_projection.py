"""SoAI - Safe public owned-operation task projection [backend/core/tasks/owned_task_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.media.image_outcome_fields import encode_image_failure
from core.studio.image_operations import studio_image_operations
from core.studio.image_terminal_result import ImageTerminalResult
from core.studio.rejected_record import ImageRecordRejection
from core.studio.task_metadata import has_image_task_metadata, studio_image_scope_matches
from core.studio.task_projection import (
    project_image_outcomes,
    project_image_terminal_cleanup,
    resolve_active_image_cleanup_message,
)
from core.studio.tool_intent import STUDIO_TOOL_INTENT_KEY
from core.tasks.enums import TaskStatus
from core.tasks.protocols_serialization import TaskSerializationSurfaceProtocol
from core.tasks.task_public_fields import (
    PublicTaskTerminalFields,
    TaskTerminalFields,
    resolve_public_task_terminal_fields,
)
from core.tasks.type_catalog import TASK_TYPE_STUDIO_JOB, TASK_TYPE_TEXT_TRANSLATION
from core.types.json import JSONDict, JSONValue, is_json_dict

if TYPE_CHECKING:
    from core.errors.payload import ErrorPublicPayload

__all__ = ("OwnedTaskPublicProjection", "project_owned_task")


@dataclass(frozen=True, slots=True)
class OwnedTaskPublicProjection:
    terminal_fields: PublicTaskTerminalFields
    result: JSONDict | None
    metadata: JSONDict


def _recorded_image_operation(task: TaskSerializationSurfaceProtocol) -> JSONDict:
    recipe = task.metadata.get("image_recipe")
    requested = recipe.get("requested") if is_json_dict(recipe) else None
    operation = requested.get("operation") if is_json_dict(requested) else None
    return (
        {"operation": operation}
        if isinstance(operation, str) and operation in studio_image_operations()
        else {}
    )


def _terminal_image_result(value: JSONValue) -> tuple[JSONDict, ErrorPublicPayload | None]:
    terminal = ImageTerminalResult.from_dict(value)
    result: JSONDict = {
        "outcomes": project_image_outcomes(terminal.execution, terminal=True),
        **project_image_terminal_cleanup(terminal),
    }
    if terminal.failure is not None:
        result["public_error"] = encode_image_failure(terminal.failure)
    return result, terminal.failure


def project_owned_task(
    task: TaskSerializationSurfaceProtocol,
) -> OwnedTaskPublicProjection | None:
    is_translation = task.task_type == TASK_TYPE_TEXT_TRANSLATION
    is_private_tool = STUDIO_TOOL_INTENT_KEY in task.metadata
    result: JSONDict | None = None
    failure: ErrorPublicPayload | None = None
    metadata: JSONDict = {}
    image_cleanup_message = None
    if not (is_translation or is_private_tool):
        context = task.orchestration_context
        if not has_image_task_metadata(task.metadata) and (
            context is None or context.image_execution is None
        ):
            if task.task_type != TASK_TYPE_STUDIO_JOB:
                return None
        elif "image_record_rejected" in task.metadata:
            ImageRecordRejection.from_dict(task.result)
            result = {"outcomes": [], "cleanup_pending": True}
        elif task.task_type != TASK_TYPE_STUDIO_JOB or studio_image_scope_matches(task.metadata):
            metadata = _recorded_image_operation(task)
            if task.status.is_terminal():
                result, failure = _terminal_image_result(task.result)
            else:
                image_cleanup_message = resolve_active_image_cleanup_message(task.progress_details)
    if task.status is TaskStatus.FAILED:
        fields = resolve_public_task_terminal_fields(
            TaskTerminalFields(
                status=task.status,
                error_code=None,
                error_type=str(failure.code) if failure is not None else task.error_type,
                status_message=None,
                error_message=None,
                public_error_message=(
                    failure.message if failure is not None else task.public_error_message
                ),
            )
        )
    else:
        message = None
        if not is_translation:
            message = (
                "Task completed"
                if task.status is TaskStatus.COMPLETED
                else "Cancelled" if task.status is TaskStatus.CANCELLED else None
            )
        if image_cleanup_message is not None:
            message = image_cleanup_message
        fields = PublicTaskTerminalFields(status_message=message, error_message=None)
    return OwnedTaskPublicProjection(terminal_fields=fields, result=result, metadata=metadata)
