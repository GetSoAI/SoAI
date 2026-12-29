"""SoAI - Owner admission for recorded image output materialization [backend/orchestrator/scheduling/image_materialization_handoff.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.lock_registry import TTLAsyncLockRegistry
from core.errors.exceptions import StateError
from core.logging.trace import get_logger
from core.orchestrator.scheduler_work import (
    SCHEDULER_WORK_TYPE_EVALUATE_ROUTING_KEY,
    SchedulerWorkItem,
)
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.image_execution import ImageExecutionSafety
from core.studio.image_recipe import ImageRecipeRecord
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.task import Task
from orchestrator.scheduling.dispatching_dependencies import SchedulerDispatchingDependencies
from orchestrator.scheduling.owner_dispatch_admission import admit_owner_dispatch
from orchestrator.scheduling.purge_state import SchedulerPurgeState

__all__ = ("schedule_image_materialization",)


LOGGER_NAME = "SoAI.orchestrator.scheduling.image_materialization_handoff"


async def schedule_image_materialization(
    deps: SchedulerDispatchingDependencies,
    task: Task,
    *,
    owner_admission_locks: TTLAsyncLockRegistry[tuple[str, str]],
    purge_state: SchedulerPurgeState,
) -> None:
    handoff = spawn_tracked_task(
        _admit_materialization(deps, task, owner_admission_locks, purge_state),
        name="image-materialization-owner-admission",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("image-materialization-owner-admission"),
        owner="image-materialization-owner-admission",
        finalizer_tracker=deps.finalizer_tracker,
        owner_observes_result=True,
    )
    await uncancel_then_cleanup(handoff, retain_resources_until_complete=True)


async def _admit_materialization(
    deps: SchedulerDispatchingDependencies,
    task: Task,
    owner_admission_locks: TTLAsyncLockRegistry[tuple[str, str]],
    purge_state: SchedulerPurgeState,
) -> None:
    execution = resolve_task_image_execution(task)
    if execution is None or execution.safety is not ImageExecutionSafety.OUTPUTS_STAGED:
        raise StateError("Image materialization handoff requires recorded output bytes.")
    recipe = ImageRecipeRecord.from_dict(task.metadata["image_recipe"])
    plugin_name = recipe.selected_candidate(execution.snapshot).plugin_name
    if not task.require_orchestration_context().routing_key:
        raise StateError("Image materialization requires its recorded routing key.")
    admitted: Task | None = None

    async def admit() -> None:
        nonlocal admitted
        if deps.shutdown_event.is_set():
            return
        admitted = await admit_owner_dispatch(
            deps,
            task,
            plugin_name,
            get_logger(LOGGER_NAME),
        )

    async with owner_admission_locks.lock((task.owner_type, task.owner_id)):
        await purge_state.run_when_not_purging(plugin_name, admit)
    if admitted is None:
        return
    context = admitted.require_orchestration_context()
    if not context.routing_key:
        raise StateError("Image materialization requires its recorded routing key.")
    _ = spawn_tracked_task(
        _materialize_and_reconsider(deps, admitted, context.routing_key),
        name=f"image-materialization-{admitted.task_id}",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("image-materialization"),
        owner="image-materialization",
        finalizer_tracker=deps.finalizer_tracker,
    )
    await deps.queue.tracking.unregister_pending_task_token_for_key(admitted, context.routing_key)


async def _materialize_and_reconsider(
    deps: SchedulerDispatchingDependencies, task: Task, routing_key: str
) -> None:
    try:
        await deps.inference_executor.materialize_image_outputs(task)
    finally:
        await uncancel_then_cleanup(
            deps.queue_scheduler_work(
                SchedulerWorkItem(SCHEDULER_WORK_TYPE_EVALUATE_ROUTING_KEY, routing_key)
            )
        )
