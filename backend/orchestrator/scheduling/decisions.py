"""SoAI - Scheduler action generation selection and execution [backend/orchestrator/scheduling/decisions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.context import create_system_cancellation_id
from core.di.validation import require_dependencies
from core.errors.error_types import ErrorType
from core.logging.trace import get_logger
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.orchestrator.routing_config import RoutingConfig
from core.orchestrator.scheduler_work import (
    SCHEDULER_WORK_TYPE_EVALUATE_ROUTING_KEY,
    SchedulerWorkItem,
)
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.image_execution import ImageExecutionSafety
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.protocols import (
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
)
from core.timing.epoch import epoch_ms
from orchestrator.image_deadline_settlement import settle_unusable_image_deadline
from orchestrator.internal_protocols import OrchestratorTaskOutcomesProtocol
from orchestrator.lifecycle.service_interfaces.internal_protocols import (
    OrchestratorLifecycleCoordinatorProtocol,
)
from orchestrator.lifecycle.start_task_tracking import scheduler_start_cancellation_id
from orchestrator.scheduling.action_generator import SchedulerActionGeneration
from orchestrator.scheduling.actions import SchedulerAction, SchedulerActionType
from orchestrator.scheduling.execution_selection import (
    SchedulerActionExecutionSelection,
    SchedulerActionExecutionSelectionDependencies,
)
from orchestrator.scheduling.internal_protocols import SchedulerCapacityProtocol
from orchestrator.scheduling.plugin_action_failure import PluginActionFailure
from orchestrator.scheduling.task_preparation import (
    SchedulerTaskPreparation,
    SchedulerTaskPreparationDependencies,
)
from orchestrator.scheduling.work_item_collection import collect_routing_keys

if TYPE_CHECKING:
    from core.tasks.task import Task
    from core.types.json import JSONDict
    from orchestrator.lifecycle.start_task_tracking import SchedulerStartTaskTracker

__all__ = (
    "SchedulerDecisionDependencies",
    "SchedulerDecisions",
)

LOGGER_NAME = "SoAI.orchestrator.scheduling.decisions"
PENDING_TASK_CANCELLED_REASON = "Task cancelled while awaiting the scheduler."


@dataclass(frozen=True, slots=True)
class SchedulerDecisionDependencies:
    queue: OrchestratorQueueProtocol
    lifecycle: OrchestratorLifecycleCoordinatorProtocol
    outcomes: OrchestratorTaskOutcomesProtocol
    cancellation_binder: TaskCancellationBinderProtocol
    finalizer_tracker: TaskFinalizerTrackerProtocol
    queue_scheduler_work: Callable[[SchedulerWorkItem], Coroutine[None, None, None]]
    dispatch_waiters: Callable[[str, str, JSONDict], Awaitable[None]]
    materialize_pending_image_outputs: Callable[[Task], Awaitable[None]]
    action_generation: SchedulerActionGeneration
    capacity_service: SchedulerCapacityProtocol
    scheduler_start_task_tracker: SchedulerStartTaskTracker
    max_concurrent_plugins: int
    fair_dispatch_enabled: bool
    fair_dispatch_cap: int

    def __post_init__(self) -> None:
        require_dependencies(
            owner="SchedulerDecisionDependencies",
            action_generation=self.action_generation,
            cancellation_binder=self.cancellation_binder,
            capacity_service=self.capacity_service,
            dispatch_waiters=self.dispatch_waiters,
            materialize_pending_image_outputs=self.materialize_pending_image_outputs,
            fair_dispatch_cap=self.fair_dispatch_cap,
            fair_dispatch_enabled=self.fair_dispatch_enabled,
            finalizer_tracker=self.finalizer_tracker,
            lifecycle=self.lifecycle,
            max_concurrent_plugins=self.max_concurrent_plugins,
            outcomes=self.outcomes,
            queue=self.queue,
            queue_scheduler_work=self.queue_scheduler_work,
            scheduler_start_task_tracker=self.scheduler_start_task_tracker,
        )


class SchedulerDecisions:
    def __init__(self, deps: SchedulerDecisionDependencies) -> None:
        self._deps = deps
        self._max_concurrent_plugins: int = deps.max_concurrent_plugins
        self._fair_dispatch_enabled: bool = deps.fair_dispatch_enabled
        self._fair_dispatch_cap: int = deps.fair_dispatch_cap
        self._scheduler_decision_lock = asyncio.Lock()
        self._eviction_tasks: dict[str, asyncio.Task[None]] = {}
        self._task_preparation = SchedulerTaskPreparation(
            SchedulerTaskPreparationDependencies(
                lifecycle=self._deps.lifecycle,
                dispatch_waiters=self._deps.dispatch_waiters,
                fail_waiters=self._deps.outcomes.fail_waiters,
                reevaluate_routing_key=self._reevaluate_routing_key,
            ),
        )
        database_tasks = self._deps.queue.task_registry.database_tasks
        set_deferral_reason = self._deps.queue.tracking.set_deferral_reason
        routing_config: RoutingConfig = self._deps.queue.routing_config
        self._action_selection = SchedulerActionExecutionSelection(
            SchedulerActionExecutionSelectionDependencies(
                cancellation_binder=self._deps.cancellation_binder,
                finalizer_tracker=self._deps.finalizer_tracker,
                queue_scheduler_work=self._deps.queue_scheduler_work,
                capacity_service=self._deps.capacity_service,
                max_concurrent_plugins=self._max_concurrent_plugins,
                fair_dispatch_enabled=self._fair_dispatch_enabled,
                fair_dispatch_cap=self._fair_dispatch_cap,
                database_tasks=database_tasks,
                set_deferral_reason=set_deferral_reason,
                owner_running_limits_default=routing_config.owner_running_limits_default,
                owner_running_limits_by_owner_type=dict(
                    routing_config.owner_running_limits_by_owner_type,
                ),
            ),
        )

    def update_config(
        self,
        max_concurrent_plugins: int,
        fair_dispatch_enabled: bool,
        fair_dispatch_cap: int,
    ) -> None:
        self._max_concurrent_plugins = max_concurrent_plugins
        self._fair_dispatch_enabled = fair_dispatch_enabled
        self._fair_dispatch_cap = fair_dispatch_cap
        self._action_selection.update_config(
            max_concurrent_plugins,
            fair_dispatch_enabled,
            fair_dispatch_cap,
        )

    def update_routing_config(self, routing_config: RoutingConfig) -> None:
        self._action_selection.update_owner_running_limits(
            routing_config.owner_running_limits_default,
            dict(routing_config.owner_running_limits_by_owner_type),
        )

    async def _reevaluate_routing_key(self, routing_key: str) -> None:
        await self._deps.queue_scheduler_work(
            SchedulerWorkItem(SCHEDULER_WORK_TYPE_EVALUATE_ROUTING_KEY, routing_key),
        )

    def _spawn_action_task(self, action: SchedulerAction) -> asyncio.Task[None] | None:
        logger = get_logger(LOGGER_NAME)
        if action.action_type == SchedulerActionType.START:
            tracker = self._deps.scheduler_start_task_tracker
            if tracker.is_stopping(action.plugin_name):
                return None
            running = tracker.get_running(action.plugin_name)
            if running is not None:
                return running
        eviction_victim = (
            action.victim_plugin
            if action.action_type == SchedulerActionType.EVICT_AND_START
            else None
        )
        if eviction_victim is not None:
            running_eviction = self._eviction_tasks.get(eviction_victim)
            if running_eviction is not None:
                return running_eviction
        log_message, coro_factory = self._task_preparation.prepare(action)
        logger.debug("Scheduler decision (%s): %s", action.action_type.name, log_message)
        cancellation_id: str
        if action.action_type in (SchedulerActionType.START, SchedulerActionType.DISPATCH):
            if action.action_type == SchedulerActionType.START:
                cancellation_id = scheduler_start_cancellation_id(action.plugin_name)
            else:
                cancellation_id = create_system_cancellation_id(
                    f"scheduler_{action.action_type.name.lower()}_{action.plugin_name}",
                )
        else:
            cancellation_id = action.task.cancellation_id
        task = spawn_tracked_task(
            coro_factory(),
            name=f"orchestrator-scheduler-{action.action_type.name.lower()}-{action.task.task_id}",
            owner=f"scheduler_{action.action_type.name.lower()}",
            logger=logger,
            metadata={"plugin": action.plugin_name, "uid": action.universal_id},
            cancellation_id=cancellation_id,
            cancellation_binder=self._deps.cancellation_binder,
            finalizer_tracker=self._deps.finalizer_tracker,
        )
        if action.action_type == SchedulerActionType.START:
            self._deps.scheduler_start_task_tracker.track(action.plugin_name, task)
            task.add_done_callback(
                lambda completed: self._schedule_after_start(action, completed),
            )
        elif eviction_victim is not None:
            self._eviction_tasks[eviction_victim] = task
            task.add_done_callback(
                lambda completed: self._forget_eviction(eviction_victim, completed),
            )
        return task

    def _forget_eviction(self, victim_plugin: str, completed: asyncio.Task[None]) -> None:
        if self._eviction_tasks.get(victim_plugin) is completed:
            del self._eviction_tasks[victim_plugin]

    def _schedule_after_start(self, action: SchedulerAction, completed: asyncio.Task[None]) -> None:
        if completed.cancelled():
            return
        _ = spawn_tracked_task(
            self._reevaluate_routing_key(action.pending_key or action.universal_id),
            name=f"orchestrator-scheduler-start-completed-{action.task.task_id}",
            owner="scheduler_start_completed",
            logger=get_logger(LOGGER_NAME),
            cancellation_id=create_system_cancellation_id("scheduler_start_completed"),
            cancellation_binder=self._deps.cancellation_binder,
            finalizer_tracker=self._deps.finalizer_tracker,
        )

    async def evaluate_and_execute(self, work_items: Collection[SchedulerWorkItem]) -> None:
        logger = get_logger(LOGGER_NAME)
        tracker = self._deps.scheduler_start_task_tracker
        stop_generation = tracker.stop_generation
        routing_keys_to_evaluate = await collect_routing_keys(work_items, queue=self._deps.queue)
        if not routing_keys_to_evaluate:
            return
        for routing_key in tuple(routing_keys_to_evaluate):
            task, _, status = await self._deps.queue.tracking.peek_pending_task(routing_key)
            if (
                task is None
                or task.status.is_terminal()
                or (status is not None and status.is_terminal())
            ):
                continue
            execution = resolve_task_image_execution(task)
            if execution is not None and execution.safety is ImageExecutionSafety.OUTPUTS_STAGED:
                await self._deps.materialize_pending_image_outputs(task)
                routing_keys_to_evaluate.discard(routing_key)
            elif execution is not None and await settle_unusable_image_deadline(
                self._deps.outcomes, task, now_ms=epoch_ms()
            ):
                routing_keys_to_evaluate.discard(routing_key)
        if not routing_keys_to_evaluate:
            return
        prefetched_data = await self._deps.action_generation.prefetch_scheduler_data(
            routing_keys_to_evaluate,
        )
        async with self._scheduler_decision_lock:
            all_possible_actions, failures_to_process, cancelled_tasks = (
                await self._deps.action_generation.generate_scheduler_actions(
                    routing_keys_to_evaluate,
                    prefetched_data,
                )
            )
            if not all_possible_actions and not failures_to_process and not cancelled_tasks:
                return
            actions_to_execute = (
                await self._action_selection.select_actions_to_execute(
                    all_possible_actions,
                    prefetched_data,
                )
                if all_possible_actions
                else []
            )
            if not actions_to_execute and not failures_to_process and not cancelled_tasks:
                return
            logger.trace(
                "Scheduler cycle decisions: %s actions to execute, %s failures to process.",
                len(actions_to_execute),
                len(failures_to_process),
            )
        if cancelled_tasks:
            pending_cancellations = [
                self._deps.outcomes.cancel_task(task, PENDING_TASK_CANCELLED_REASON)
                for task in cancelled_tasks
            ]
            await asyncio.gather(
                *pending_cancellations,
                return_exceptions=False,
            )
        dispatch_tasks: list[Awaitable[None]] = []
        for action in actions_to_execute:
            if action.action_type == SchedulerActionType.START and tracker.stopped_since(
                action.plugin_name, stop_generation
            ):
                await self._reevaluate_routing_key(action.pending_key or action.universal_id)
                continue
            action_task = self._spawn_action_task(action)
            if action_task is not None and action.action_type == SchedulerActionType.DISPATCH:
                dispatch_tasks.append(action_task)
        if dispatch_tasks:
            await asyncio.gather(*dispatch_tasks, return_exceptions=False)
        dispatch_keys = {
            action.pending_key or action.universal_id
            for action in actions_to_execute
            if action.action_type == SchedulerActionType.DISPATCH
        }
        if dispatch_keys:
            dispatch_tasks = [self._reevaluate_routing_key(key) for key in dispatch_keys]
            await asyncio.gather(*dispatch_tasks, return_exceptions=False)
        if failures_to_process:
            fail_tasks = [
                self._settle_action_failure(key, failure)
                for key, failure in failures_to_process.items()
            ]
            await asyncio.gather(*fail_tasks, return_exceptions=False)

    async def _settle_action_failure(self, key: str, failure: PluginActionFailure) -> None:
        if failure.rejected_task is not None:
            if failure.error_type is ErrorType.TIMEOUT_ERROR:
                current, _, status = await self._deps.queue.tracking.peek_pending_task(key)
                if (
                    current is None
                    or status is not TaskStatus.AWAITING_SCHEDULER
                    or not is_current_routing_binding(failure.rejected_task, current)
                    or await self._deps.queue.is_task_cancelled(current)
                ):
                    await self._reevaluate_routing_key(key)
                    return
            await self._deps.outcomes.fail_task(
                failure.rejected_task,
                failure.message,
                allow_failover=False,
                error_type=failure.error_type,
                public_error=failure.public_error,
            )
            await self._reevaluate_routing_key(key)
            return
        await self._deps.outcomes.fail_waiters(
            key,
            failure.message,
            error_type=failure.error_type,
            public_error=failure.public_error,
        )
