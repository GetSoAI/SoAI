"""SoAI - Fair admission during local model changes [backend/orchestrator/scheduling/model_drains.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.models.provider_backing import is_provider_backed_model
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.orchestrator.scheduler_work import SchedulerWait
from core.state.state_names import ORCH_STATE_STOPPED, PLUGIN_STATE_STOPPED
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task import Task
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from orchestrator.queueing.request_scheduling import request_scheduling_key
from orchestrator.scheduling.actions import SchedulerAction, SchedulerActionType
from orchestrator.scheduling.plugin_action_determination import PluginActionEvaluation
from orchestrator.scheduling.plugin_action_state_handlers import RESIDENT_STATES, PluginActionResult

__all__ = ("ModelDrain", "ModelDrains")


@dataclass(frozen=True, slots=True)
class ModelDrain:
    resident: str
    pending_key: str
    task: Task

    def is_finalizing_blocker(self, evaluation: PluginActionEvaluation) -> bool:
        if self.pending_key != evaluation.pending_key or not is_current_routing_binding(
            self.task, evaluation.task
        ):
            return False
        target = evaluation.plugin_name
        if target != self.resident and evaluation.all_states.get(target, {}).get("status") not in {
            ORCH_STATE_STOPPED,
            PLUGIN_STATE_STOPPED,
        }:
            return False
        state = evaluation.prefetched_data.plugin_states_snapshot.get(self.resident)
        return (
            state is not None
            and state.finalize_pending
            and not evaluation.plugin_persistence.get(self.resident)
            and evaluation.all_states.get(self.resident, {}).get("status") in RESIDENT_STATES
        )

    async def current(self, queue: OrchestratorQueueProtocol) -> bool:
        head, _, status = await queue.tracking.peek_pending_task(self.pending_key)
        return (
            head is not None
            and status is TaskStatus.AWAITING_SCHEDULER
            and is_current_routing_binding(self.task, head)
            and not await queue.is_task_cancelled(head)
        )


class ModelDrains:
    def __init__(self) -> None:
        self._enabled = True
        self._residents: dict[str, ModelDrain] = {}

    def configure(self, enabled: bool, cap: int) -> None:
        self._enabled = enabled and cap > 0
        self._residents.clear()

    async def candidate(
        self,
        queue: OrchestratorQueueProtocol,
        evaluation: PluginActionEvaluation,
        result: PluginActionResult,
    ) -> ModelDrain | None:
        plugin = evaluation.plugin_name
        if (
            not self._enabled
            or evaluation.plugin_persistence.get(plugin)
            or is_provider_backed_model(evaluation.model_info)
        ):
            return None
        action = result.action
        if action is not None and action.action_type is SchedulerActionType.EVICT_AND_START:
            resident = action.victim_plugin
        elif action is not None and action.action_type is SchedulerActionType.RELOAD:
            resident = plugin
        elif result.wait is SchedulerWait.CAPACITY:
            residents = {
                name
                for name, state in evaluation.all_states.items()
                if state.get("status") in RESIDENT_STATES
                and not evaluation.plugin_persistence.get(name)
                and evaluation.prefetched_data.all_plugin_outstanding.get(name, 0) > 0
            }
            resident = plugin if plugin in residents else min(residents, default=None)
        else:
            if result.wait is SchedulerWait.UNRESOLVED:
                for drain in self._residents.values():
                    if drain.is_finalizing_blocker(evaluation):
                        return drain
            return None
        if not resident:
            return None
        task = evaluation.task
        elapsed = await queue.tracking.pending_wait_elapsed_ms(task)
        if elapsed is None or elapsed < LONG_REQUEST_TIMEOUT_SEC * 1000:
            return None
        return ModelDrain(resident, evaluation.pending_key, task)

    async def update(
        self, queue: OrchestratorQueueProtocol, evaluated: set[str], candidates: list[ModelDrain]
    ) -> None:
        candidates.extend(
            drain for drain in self._residents.values() if drain.pending_key not in evaluated
        )
        selected: dict[str, ModelDrain] = {}
        owner_capacity: dict[tuple[str, str], bool] = {}
        for drain in sorted(
            candidates, key=lambda candidate: request_scheduling_key(candidate.task)
        ):
            if drain.resident in selected or not await drain.current(queue):
                continue
            task = drain.task
            owner = (task.owner_type, task.owner_id)
            if owner not in owner_capacity:
                config = queue.routing_config
                limit = config.owner_running_limits_by_owner_type.get(
                    task.owner_type, config.owner_running_limits_default
                )
                owner_capacity[owner] = (
                    limit <= 0
                    or await queue.task_registry.database_tasks.count_running_orchestrated_inference_tasks_for_owner(
                        task.owner_type, task.owner_id
                    )
                    < limit
                )
            if owner_capacity[owner]:
                selected[drain.resident] = drain
        self._residents = selected if self._enabled else {}

    def allows(self, action: SchedulerAction) -> bool:
        drain = self._residents.get(action.victim_plugin or action.plugin_name)
        return (
            drain is None
            or is_provider_backed_model(action.model_info)
            or request_scheduling_key(action.task) <= request_scheduling_key(drain.task)
        )

    async def should_defer(self, queue: OrchestratorQueueProtocol, plugin: str, task: Task) -> bool:
        drain = self._residents.get(plugin)
        return (
            drain is not None
            and request_scheduling_key(task) > request_scheduling_key(drain.task)
            and await drain.current(queue)
            and self._residents.get(plugin) is drain
        )
