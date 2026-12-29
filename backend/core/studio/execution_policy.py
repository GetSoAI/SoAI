"""SoAI - Trusted image task execution policy resolution [backend/core/studio/execution_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.studio.accepted_parameters import require_accepted_image_parameters
from core.studio.image_execution import ImageExecutionRecord
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.image_terminal_result import ImageTerminalResult
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.output_progress import StudioOutputProgress
from core.studio.rejected_record import ImageRecordRejection
from core.studio.task_metadata import (
    has_image_task_metadata,
    resolve_image_task_recipe,
    validate_image_execution_policy,
)
from core.tasks.enums import TaskStatus
from core.tasks.execution_budget import ExecutionBudget
from core.tasks.protocols_serialization import TaskSerializationSurfaceProtocol
from core.types.dict import freeze_json_dict

if TYPE_CHECKING:
    from collections.abc import Mapping

    from core.tasks.task import Task
    from core.types.json import JSONValue

__all__ = (
    "build_accepted_image_task",
    "resolve_task_image_execution",
    "resolve_task_image_tracking_id",
    "resolve_task_image_assets",
    "resolve_task_image_budget",
    "resolve_task_image_failure",
)


def build_accepted_image_task(
    task: Task,
    recipe: ImageRecipeRecord,
    assets: ImageTaskAssets,
    deadline: ImageOperationDeadline,
    *,
    execution_duration_ms: int,
    metadata: Mapping[str, JSONValue],
) -> Task:
    context = task.require_orchestration_context()
    execution = context.image_execution
    if execution is None:
        raise StateError("Image preparation lost execution authority.")
    history = {"studio_history": recipe.history_fields()} if "studio_submission" in metadata else {}
    return replace(
        task.with_orchestration_context(
            replace(
                context,
                execution_budget=None,
                image_execution=replace(
                    execution,
                    execution_duration_ms=execution_duration_ms,
                    archived_outputs=(
                        StudioOutputProgress(recipe.total_count)
                        if recipe.total_count is not None
                        else None
                    ),
                ),
            )
        ),
        metadata=freeze_json_dict(
            {
                **metadata,
                **history,
                "image_recipe": recipe.to_dict(),
                "operation_deadline": deadline.to_dict(),
                "task_assets": assets.to_dict(),
            }
        ),
    )


def resolve_task_image_failure(task: TaskSerializationSurfaceProtocol) -> ErrorPublicPayload | None:
    if task.status is not TaskStatus.FAILED:
        return None
    if "image_record_rejected" in task.metadata:
        ImageRecordRejection.from_dict(task.result)
        return None
    if resolve_task_image_execution(task) is None:
        return None
    return ImageTerminalResult.from_dict(task.result).failure


def resolve_task_image_execution(
    task: TaskSerializationSurfaceProtocol,
) -> ImageExecutionRecord | None:
    if "image_record_rejected" in task.metadata:
        raise StateError("Rejected image ownership requires reconciliation before execution.")
    context = task.orchestration_context
    execution = context.image_execution if context is not None else None
    if execution is None and not has_image_task_metadata(task.metadata):
        return None
    if task.status.is_terminal():
        terminal = ImageTerminalResult.from_dict(task.result)
        if context is not None:
            terminal.require_runtime_authority(context.tracking_id, execution)
        execution = terminal.execution
    if execution is None:
        raise StateError("Accepted image execution authority is unavailable.")
    validate_image_execution_policy(task.metadata, execution)
    return execution


def resolve_task_image_tracking_id(task: TaskSerializationSurfaceProtocol) -> str | None:
    if resolve_task_image_execution(task) is None:
        return None
    context = task.orchestration_context
    if task.status.is_terminal():
        return ImageTerminalResult.from_dict(task.result).tracking_id
    if context is None:
        raise StateError("Accepted image routing authority is unavailable.")
    return context.tracking_id


def resolve_task_image_assets(
    task: TaskSerializationSurfaceProtocol,
) -> ImageTaskAssets | None:
    execution = resolve_task_image_execution(task)
    if execution is None:
        return None
    context = task.orchestration_context
    recipe = resolve_image_task_recipe(
        task.metadata, execution, context.request_payload if context is not None else None
    )
    if (
        context is not None
        and context.event is not None
        and context.event.payload != dict(recipe.effective_request)
    ):
        raise ValidationError("Image event differs from its immutable accepted recipe.")
    if task.status.is_terminal():
        assets = ImageTerminalResult.from_dict(task.result).assets
        recipe.validate_assets(assets)
        recipe.resources.validate_inputs(assets.inputs)
        return assets
    if context is not None:
        require_accepted_image_parameters(
            context, accepted=recipe.selected_candidate(execution.snapshot)
        )
    assets = ImageTaskAssets.from_dict(task.metadata.get("task_assets"))
    recipe.validate_assets(assets)
    recipe.resources.validate_inputs(assets.inputs)
    if assets.released_originals or assets.released_execution_copies:
        raise StateError("Active image execution cannot use released input content.")
    return assets


def resolve_task_image_budget(
    task: TaskSerializationSurfaceProtocol, *, now_ms: int
) -> ExecutionBudget | None:
    execution = resolve_task_image_execution(task)
    if execution is None:
        return None
    accepted = ImageOperationDeadline.from_dict(task.metadata.get("operation_deadline"))
    accepted.restore_execution_budget(now_ms=now_ms, observed_at_ms=execution.clock_observed_at_ms)
    if execution.execution_started_at_ms is None:
        return None
    return ImageOperationDeadline(
        execution.execution_started_at_ms,
        execution.execution_duration_ms,
        execution.execution_started_at_ms + execution.execution_duration_ms,
    ).restore_execution_budget(
        now_ms=now_ms,
        observed_at_ms=execution.clock_observed_at_ms,
    )
