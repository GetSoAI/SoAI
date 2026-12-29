"""SoAI - Task orchestration persistence operations [backend/core/tasks/orchestration_persistence.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.write_acceptance import completed_write_outcome
from core.errors.exception_logging import log_exception
from core.errors.exceptions import DatabaseError, StateError, ValidationError
from core.state.errors import DatabaseTimeoutError
from core.tasks.orchestration_context_cache import merge_orchestration_context_snapshot
from core.tasks.orchestration_context_persistence import deserialize_orchestration_context
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from core.types.json import is_json_dict

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.tasks.task import Task
    from core.types.json import JSONDict

__all__ = (
    "cache_and_persist_orchestration_state",
    "persist_orchestration_state",
    "persist_orchestration_snapshot_under_lock",
    "persist_with_logging",
)

OPERATION_CORE_TASKS_ORCHESTRATION_PERSISTENCE_PERSIST_WITH_LOGGING = (
    "core.tasks.orchestration_persistence.persist_with_logging"
)


async def persist_orchestration_state(registry: TaskRegistryProtocol, task_id: str) -> bool:
    async with task_lock_control(registry, task_id) as lock_control:
        task = await load_task_with_drop_control(registry, lock_control, task_id)
        if task is None or task.status.is_terminal() or task.orchestration_context is None:
            return False
        return await persist_orchestration_snapshot_under_lock(registry, task)


async def persist_orchestration_snapshot_under_lock(
    registry: TaskRegistryProtocol,
    task: Task,
    *,
    reject_cancelled: bool = False,
    expected_image_state: JSONDict | None = None,
) -> bool:
    operation = create_ephemeral_task(
        _persist_and_reconcile_orchestration_write(
            registry,
            task,
            reject_cancelled=reject_cancelled,
            expected_image_state=expected_image_state,
        ),
        name="core.tasks.orchestration_persistence.write",
        log_exceptions=False,
    )
    return await uncancel_then_cleanup(
        operation, retain_resources_until_complete=True, propagate_cancellation=True
    )


async def _persist_and_reconcile_orchestration_write(
    registry: TaskRegistryProtocol,
    task: Task,
    *,
    reject_cancelled: bool,
    expected_image_state: JSONDict | None,
) -> bool:
    state_dict: JSONDict = task.require_orchestration_context().to_persistable_dict()
    write_operation = (
        registry.database_tasks.update_orchestration_state(
            task.task_id,
            state_dict,
            reject_cancelled=reject_cancelled,
            expected_image_state=expected_image_state,
        )
        if expected_image_state is not None
        else registry.database_tasks.update_orchestration_state(
            task.task_id, state_dict, reject_cancelled=reject_cancelled
        )
    )
    write = create_ephemeral_task(
        write_operation,
        name="core.tasks.orchestration_persistence.database_write",
        log_exceptions=False,
    )
    try:
        return bool(await write)
    except DatabaseTimeoutError:
        outcome = await completed_write_outcome(write, registry.database_operation_status)
        if outcome is not DatabaseOperationStatusValue.COMMITTED:
            raise
        row = await registry.database_tasks.get_unified_task(task.task_id)
        if row is None or row.get("status") not in ACTIVE_TASK_STATUS_VALUES:
            return False
        if reject_cancelled and row.get("cancellation_requested_at_ms") is not None:
            return False
        actual_state = row.get("orchestration_state")
        if not is_json_dict(actual_state):
            return False
        return deserialize_orchestration_context(actual_state) == deserialize_orchestration_context(
            state_dict
        )


async def persist_with_logging(
    registry: TaskRegistryProtocol,
    task_id: str,
    *,
    logger: LoggerProtocol,
    operation: str,
    trace_id: str | None = None,
) -> tuple[bool, Exception | None]:
    message = f"Failed to persist orchestration state for task [{task_id}]."
    try:
        persisted = await persist_orchestration_state(registry, task_id)
    except (
        DatabaseError,
        ValidationError,
        RuntimeError,
        OSError,
        TypeError,
        ValueError,
    ) as exception:
        log_exception(
            logger,
            exception,
            message=message,
            trace_id=trace_id,
            operation=OPERATION_CORE_TASKS_ORCHESTRATION_PERSISTENCE_PERSIST_WITH_LOGGING,
        )
        return (False, exception)
    if not persisted:
        state_error = StateError(message, operation=operation, details={"task_id": task_id})
        log_exception(
            logger,
            state_error,
            message=message,
            trace_id=trace_id,
            operation=OPERATION_CORE_TASKS_ORCHESTRATION_PERSISTENCE_PERSIST_WITH_LOGGING,
        )
        return (False, state_error)
    return (True, None)


async def cache_and_persist_orchestration_state(
    registry: TaskRegistryProtocol,
    task: Task,
    *,
    logger: LoggerProtocol,
    operation: str,
    trace_id: str | None = None,
) -> tuple[bool, Exception | None]:
    merged_task = await merge_orchestration_context_snapshot(registry, task)
    return await persist_with_logging(
        registry,
        merged_task.task_id,
        logger=logger,
        operation=operation,
        trace_id=trace_id,
    )
