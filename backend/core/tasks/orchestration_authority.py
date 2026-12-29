"""SoAI - Current task execution and routing authority [backend/core/tasks/orchestration_authority.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.studio.execution_policy import (
    resolve_task_image_execution,
    resolve_task_image_tracking_id,
)
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION

__all__ = (
    "is_current_image_timeout_owner",
    "is_current_execution_attempt",
    "is_current_routing_binding",
    "is_current_routing_context",
    "is_current_translation_invocation",
)


def is_current_translation_invocation(task: Task, current: Task | None) -> bool:
    if (
        current is None
        or current.task_id != task.task_id
        or task.task_type != TASK_TYPE_TEXT_TRANSLATION
        or current.task_type != TASK_TYPE_TEXT_TRANSLATION
    ):
        return False
    expected = task.orchestration_context
    actual = current.orchestration_context
    if expected is None or actual is None:
        return False
    checkpoint = expected.translation_checkpoint
    observed = actual.translation_checkpoint
    return (
        checkpoint is not None
        and observed is not None
        and checkpoint.manifest_fingerprint == observed.manifest_fingerprint
        and checkpoint.generation == observed.generation
        and checkpoint.batch_index == observed.batch_index
        and checkpoint.sequence <= observed.sequence
        and is_current_routing_context(replace(expected, translation_checkpoint=observed), actual)
    )


def is_current_image_timeout_owner(task: Task, current: Task | None) -> bool:
    if current is None or current.task_id != task.task_id:
        return False
    if current.status is not TaskStatus.FAILED or not current.execution_timeout_pending:
        return False
    expected_context = task.orchestration_context
    current_context = current.orchestration_context
    if expected_context is None or current_context is None:
        return False
    expected = resolve_task_image_execution(task)
    actual = resolve_task_image_execution(current)
    if expected is None or actual is None or expected.attempt_token is None:
        return False
    return expected.matches_attempt_authority(actual) and is_current_routing_context(
        replace(expected_context, image_execution=actual), current_context
    )


def is_current_execution_attempt(
    task: Task, current: Task | None, *, allow_availability_updates: bool = False
) -> bool:
    if current is None or current.task_id != task.task_id:
        return False
    if "image_record_rejected" in current.metadata or "image_record_rejected" in task.metadata:
        return False
    expected_image = resolve_task_image_execution(task)
    current_image = resolve_task_image_execution(current)
    if expected_image is None and current_image is None:
        expected = task.orchestration_context
        actual = current.orchestration_context
        if expected is not None and expected.translation_checkpoint is not None:
            return (
                actual is not None
                and expected.translation_checkpoint == actual.translation_checkpoint
                and expected.tracking_id == actual.tracking_id
            )
        if actual is not None and actual.translation_checkpoint is not None:
            return False
        return (expected.execution_generation if expected is not None else 0) == (
            actual.execution_generation if actual is not None else 0
        )
    return (
        expected_image is not None
        and current_image is not None
        and expected_image.matches_attempt_authority(current_image)
        and (
            expected_image.update_sequence == current_image.update_sequence
            or (
                allow_availability_updates
                and expected_image.matches_checkpoint_allowing_availability(current_image)
            )
        )
        and resolve_task_image_tracking_id(task) == resolve_task_image_tracking_id(current)
    )


def is_current_routing_binding(expected: Task, current: Task | None) -> bool:
    if current is None or not is_current_execution_attempt(
        expected, current, allow_availability_updates=True
    ):
        return False
    expected_context = expected.orchestration_context
    current_context = current.orchestration_context
    if expected_context is None or current_context is None:
        return (
            resolve_task_image_tracking_id(expected) is not None
            or expected_context is current_context
        )
    return is_current_routing_context(expected_context, current_context)


def is_current_routing_context(
    expected_context: OrchestrationContext, current_context: OrchestrationContext
) -> bool:
    return (
        expected_context.execution_generation == current_context.execution_generation
        and expected_context.tracking_id == current_context.tracking_id
        and expected_context.translation_checkpoint == current_context.translation_checkpoint
        and expected_context.virtual_model_name == current_context.virtual_model_name
        and expected_context.execution_universal_ids == current_context.execution_universal_ids
        and expected_context.routing_key == current_context.routing_key
        and expected_context.plugin_name == current_context.plugin_name
        and expected_context.excluded_universal_ids == current_context.excluded_universal_ids
        and expected_context.image_binding == current_context.image_binding
        and (
            expected_context.image_execution is current_context.image_execution
            or (
                expected_context.image_execution is not None
                and current_context.image_execution is not None
                and expected_context.image_execution.matches_checkpoint_allowing_availability(
                    current_context.image_execution
                )
            )
        )
        and expected_context.parameter_snapshot == current_context.parameter_snapshot
        and expected_context.parameter_overrides == current_context.parameter_overrides
        and expected_context.startup_params == current_context.startup_params
        and expected_context.inference_params == current_context.inference_params
        and expected_context.startup_param_fingerprint == current_context.startup_param_fingerprint
    )
