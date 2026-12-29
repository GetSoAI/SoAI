"""SoAI - Scheduler action generation coordinator [backend/orchestrator/scheduling/action_generator.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.error_types import ErrorType
from core.errors.http_status_classification import resolve_execution_error_type_for_http_status
from core.logging.trace import get_logger
from core.models.model_info_fields import coerce_plugin_name
from core.orchestrator.routing_config import VirtualModelConfig
from core.orchestrator.scheduler_work import SchedulerWait
from core.tasks.enums import TaskStatus
from core.timing.constants import LONG_IDLE_TIMEOUT_SEC, LONG_REQUEST_TIMEOUT_SEC
from orchestrator.queueing.deferred_task_context_repair import (
    try_repair_deferred_task_context,
)
from orchestrator.scheduling.action_generation_dependencies import (
    SchedulerActionGenerationDependencies,
)
from orchestrator.scheduling.actions import SchedulerAction, SchedulerActionType
from orchestrator.scheduling.model_drains import ModelDrain, ModelDrains
from orchestrator.scheduling.plugin_action_determination import (
    PluginActionEvaluation,
    determine_plugin_action,
)
from orchestrator.scheduling.plugin_action_failure import (
    PluginActionFailure,
    build_scheduler_wait_timeout_failure,
)
from orchestrator.scheduling.plugin_action_state_handlers import MODEL_TRANSITION_STATES
from orchestrator.scheduling.scheduler_data_prefetch import (
    SchedulerPrefetchData,
    prefetch_scheduler_data,
)
from orchestrator.scheduling.virtual_model_evaluation import (
    evaluate_virtual_model_routing,
)

if TYPE_CHECKING:
    from core.state.protocols import ImmutablePluginStates
    from core.tasks.task import Task
    from core.types.json import JSONDict

__all__ = ("SchedulerActionGeneration",)

LOGGER_NAME = "SoAI.orchestrator.scheduling.action_generator"


class SchedulerActionGeneration:
    def __init__(self, deps: SchedulerActionGenerationDependencies) -> None:
        self._deps = deps
        self.model_drains = ModelDrains()
        self._max_concurrent_plugins: int = deps.max_concurrent_plugins

    def update_config(self, max_concurrent_plugins: int) -> None:
        self._max_concurrent_plugins = max_concurrent_plugins

    async def prefetch_scheduler_data(
        self,
        routing_keys_to_evaluate: set[str],
    ) -> SchedulerPrefetchData:
        return await prefetch_scheduler_data(self._deps, routing_keys_to_evaluate)

    async def generate_scheduler_actions(
        self,
        routing_keys_to_evaluate: set[str],
        prefetched_data: SchedulerPrefetchData,
    ) -> tuple[list[SchedulerAction], dict[str, PluginActionFailure], list[Task]]:
        all_states = prefetched_data.all_states
        plugin_persistence = prefetched_data.plugin_persistence
        lifecycle_locks = prefetched_data.lifecycle_locks
        model_info_map = prefetched_data.model_info_map
        virtual_model_map = prefetched_data.virtual_model_map
        actions: list[SchedulerAction] = []
        drains: list[ModelDrain] = []
        failures_to_process: dict[str, PluginActionFailure] = {}
        cancelled_tasks: list[Task] = []
        for key in routing_keys_to_evaluate:
            if key in failures_to_process:
                continue
            result = await self._evaluate_single_routing_key(
                key,
                virtual_model_map,
                model_info_map,
                lifecycle_locks,
                all_states,
                plugin_persistence,
                prefetched_data,
            )
            if result.drain is not None:
                drains.append(result.drain)
            if result.action:
                actions.append(result.action)
            if result.failure is not None:
                failures_to_process[result.pending_key] = result.failure
            if result.cancelled_task is not None:
                cancelled_tasks.append(result.cancelled_task)
        await self.model_drains.update(self._deps.queue, routing_keys_to_evaluate, drains)
        return (
            [action for action in actions if self.model_drains.allows(action)],
            failures_to_process,
            cancelled_tasks,
        )

    async def _evaluate_single_routing_key(
        self,
        key: str,
        virtual_model_map: dict[str, VirtualModelConfig],
        model_info_map: dict[str, JSONDict],
        lifecycle_locks: dict[str, bool],
        all_states: ImmutablePluginStates,
        plugin_persistence: dict[str, bool],
        prefetched_data: SchedulerPrefetchData,
    ) -> _EvaluationResult:
        task, _, task_status = await self._deps.queue.tracking.peek_pending_task(key)
        if not task:
            return _EvaluationResult(pending_key=key)
        if (
            task_status is not None
            and task_status.is_terminal()
            and not task.execution_timeout_pending
        ):
            await self._deps.queue.tracking.unregister_pending_task_token_for_key(task, key)
            return _EvaluationResult(pending_key=key)
        if await self._deps.queue.is_task_cancelled(task):
            return _EvaluationResult(pending_key=key, cancelled_task=task)

        async def deferred(
            pending: Task, route: str, wait: SchedulerWait | None
        ) -> _EvaluationResult:
            if task_status is TaskStatus.AWAITING_SCHEDULER:
                elapsed = await self._deps.queue.tracking.record_scheduler_wait(pending, wait)
                limit = (
                    LONG_IDLE_TIMEOUT_SEC
                    if wait is SchedulerWait.TRANSITION
                    else LONG_REQUEST_TIMEOUT_SEC
                )
                if (
                    wait in {SchedulerWait.TRANSITION, SchedulerWait.UNRESOLVED}
                    and elapsed >= limit * 1000
                ):
                    return _EvaluationResult(
                        pending_key=route, failure=build_scheduler_wait_timeout_failure(pending)
                    )
            return _EvaluationResult(pending_key=route)

        context = self._deps.queue.require_orchestration_context(task)
        if context.event is None:
            return _EvaluationResult(
                pending_key=key,
                failure=_make_server_failure("Task missing inference event."),
            )
        vm_result = await evaluate_virtual_model_routing(
            self._deps,
            task,
            context,
            key,
            virtual_model_map,
        )
        if vm_result.status == "on_cooldown":
            return await deferred(task, key, SchedulerWait.UNRESOLVED)
        if vm_result.status == "unavailable":
            if vm_result.public_error is not None:
                return _EvaluationResult(
                    pending_key=key,
                    failure=PluginActionFailure(
                        message=vm_result.public_error.message,
                        operator_reason=vm_result.failure_reason or vm_result.public_error.message,
                        error_type=resolve_execution_error_type_for_http_status(
                            vm_result.public_error.http_status or 400
                        ),
                        public_error=vm_result.public_error,
                        rejected_task=task,
                    ),
                )
            vm_failure = (
                _make_server_failure(vm_result.failure_reason)
                if vm_result.failure_reason is not None
                else None
            )
            return _EvaluationResult(pending_key=key, failure=vm_failure)
        task = vm_result.task
        context = vm_result.context
        pending_key = vm_result.pending_key
        universal_id = vm_result.universal_id
        if not universal_id:
            return await deferred(task, pending_key, SchedulerWait.UNRESOLVED)
        model_info = (
            vm_result.model_info
            if vm_result.model_info is not None
            else model_info_map.get(universal_id)
        )
        if not model_info:
            return _EvaluationResult(
                pending_key=pending_key,
                failure=_make_server_failure(f"Model {universal_id} not found."),
            )
        plugin_name = (
            vm_result.plugin_name
            if vm_result.plugin_name is not None
            else coerce_plugin_name(model_info)
        )
        if plugin_name is None:
            return _EvaluationResult(
                pending_key=pending_key,
                failure=_make_server_failure(f"Model {universal_id} missing plugin field."),
            )
        if not context.execution_universal_ids and key not in virtual_model_map:
            logger = get_logger(LOGGER_NAME)
            logger.warning(
                "Repairing task [%s] missing execution plan for routing key '%s' (model=%s, plugin=%s).",
                task.task_id,
                key,
                universal_id,
                plugin_name,
            )
            repair_result = await try_repair_deferred_task_context(
                self._deps.queue,
                task,
                context,
                deferral_key=universal_id,
                logger=logger,
                operation="orchestrator.queue.defer.persist_repair_context",
                expected_plugin_name=plugin_name,
            )
            if not repair_result.plugin_matches:
                await self._deps.queue.tracking.set_deferral_reason(
                    pending_key,
                    "Task execution plan repair failed (model plugin mismatch).",
                )
                return await deferred(task, pending_key, SchedulerWait.UNRESOLVED)
            if not repair_result.persisted:
                await self._deps.queue.tracking.set_deferral_reason(
                    pending_key,
                    "Task execution plan repair failed (could not persist orchestration state).",
                )
                return await deferred(task, pending_key, SchedulerWait.UNRESOLVED)
            task = repair_result.task
            context = repair_result.context
        if lifecycle_locks.get(plugin_name, False):
            discovery = self._deps.plugin_manager.lifecycle.discovery_ownership
            await self._deps.queue.tracking.set_deferral_reason(
                pending_key,
                (
                    f"Plugin '{plugin_name}' is stopping model discovery for queued work."
                    if discovery.preempt_discovery(plugin_name)
                    else f"Plugin '{plugin_name}' is locked for a lifecycle operation."
                ),
            )
            status = all_states.get(plugin_name, {}).get("status")
            wait = (
                SchedulerWait.TRANSITION
                if status in MODEL_TRANSITION_STATES
                else SchedulerWait.UNRESOLVED
            )
            return await deferred(task, pending_key, wait)
        evaluation = PluginActionEvaluation(
            task=task,
            context=context,
            universal_id=universal_id,
            plugin_name=plugin_name,
            model_info=model_info,
            pending_key=pending_key,
            all_states=all_states,
            plugin_persistence=plugin_persistence,
            prefetched_data=prefetched_data,
            max_concurrent_plugins=self._max_concurrent_plugins,
        )
        action_result = await determine_plugin_action(self._deps, evaluation)
        if (
            action_result.action is not None
            and action_result.action.action_type != SchedulerActionType.DISPATCH
            and self._deps.plugin_manager.lifecycle.download_keeps_engine_running(plugin_name)
        ):
            await self._deps.queue.tracking.set_deferral_reason(
                pending_key,
                f"Plugin '{plugin_name}' starts another model after its model download.",
            )
            return await deferred(task, pending_key, SchedulerWait.CAPACITY)
        drain = None
        if task_status is TaskStatus.AWAITING_SCHEDULER:
            drain = await self.model_drains.candidate(self._deps.queue, evaluation, action_result)
        if action_result.outcome == "deferred":
            result = await deferred(task, pending_key, action_result.wait)
            result.drain = drain
            return result
        if task_status is TaskStatus.AWAITING_SCHEDULER and action_result.action is not None:
            await self._deps.queue.tracking.record_scheduler_wait(task, None)
        return _EvaluationResult(
            pending_key=pending_key,
            action=action_result.action,
            drain=drain,
            failure=action_result.failure,
        )


def _make_server_failure(message: str) -> PluginActionFailure:
    return PluginActionFailure(
        message=message,
        operator_reason=message,
        error_type=ErrorType.SERVER_ERROR,
    )


class _EvaluationResult:
    __slots__ = ("action", "drain", "cancelled_task", "failure", "pending_key")

    def __init__(
        self,
        pending_key: str,
        action: SchedulerAction | None = None,
        failure: PluginActionFailure | None = None,
        drain: ModelDrain | None = None,
        cancelled_task: Task | None = None,
    ) -> None:
        self.pending_key = pending_key
        self.action = action
        self.drain = drain
        self.failure = failure
        self.cancelled_task = cancelled_task
