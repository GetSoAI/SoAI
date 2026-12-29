"""SoAI - Scheduler action generation dependency types [backend/orchestrator/scheduling/action_generation_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.models.protocols import ModelInformationServiceProtocol
from core.orchestrator.execution_plan import ExecutionPlan
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.plugins.protocols import PluginManagerProtocol
from core.state.protocols import StateAggregatorProtocol
from core.tasks.protocols import TaskRegistryProtocol
from orchestrator.internal_protocols import OrchestratorCapacityProtocol
from orchestrator.lifecycle.service_interfaces.internal_protocols import (
    OrchestratorLifecycleCoordinatorProtocol,
)
from orchestrator.lifecycle.start_task_tracking import SchedulerStartTaskTracker

if TYPE_CHECKING:
    from core.tasks.orchestration_context import OrchestrationContext
    from core.tasks.task import Task

    type ResolvePlanCallable = Callable[
        [Task, OrchestrationContext, set[str] | None],
        Awaitable[ExecutionPlan],
    ]
    type LifecycleLocksSnapshotCallable = Callable[[set[str]], dict[str, bool]]

__all__ = ("SchedulerActionGenerationDependencies",)


@dataclass(frozen=True, slots=True)
class SchedulerActionGenerationDependencies:
    queue: OrchestratorQueueProtocol
    lifecycle: OrchestratorLifecycleCoordinatorProtocol
    capacity: OrchestratorCapacityProtocol
    state_aggregator: StateAggregatorProtocol
    plugin_manager: PluginManagerProtocol
    model_information_service: ModelInformationServiceProtocol
    task_registry: TaskRegistryProtocol
    max_concurrent_plugins: int
    resolve_execution_plan: ResolvePlanCallable
    get_lifecycle_locks_snapshot: LifecycleLocksSnapshotCallable
    scheduler_start_task_tracker: SchedulerStartTaskTracker

    def __post_init__(self) -> None:
        require_dependencies(
            owner="SchedulerActionGenerationDependencies",
            capacity=self.capacity,
            get_lifecycle_locks_snapshot=self.get_lifecycle_locks_snapshot,
            lifecycle=self.lifecycle,
            max_concurrent_plugins=self.max_concurrent_plugins,
            model_information_service=self.model_information_service,
            plugin_manager=self.plugin_manager,
            queue=self.queue,
            resolve_execution_plan=self.resolve_execution_plan,
            scheduler_start_task_tracker=self.scheduler_start_task_tracker,
            state_aggregator=self.state_aggregator,
            task_registry=self.task_registry,
        )
