"""SoAI - Qualified image invocation dependencies [backend/orchestrator/execution/image_invocation_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.di.validation import require_dependencies
from core.plugins.protocols import PluginManagerProtocol
from core.state.protocols import StateAggregatorProtocol
from core.studio.protocols import ImageRuntimeContextProtocol
from orchestrator.execution.image_result_dependencies import ImageResultDependencies
from orchestrator.execution.internal_protocols import (
    ImageInvocationAdmissionCallable,
    OutcomeManagerProtocol,
    ResultProcessorProtocol,
)
from orchestrator.lifecycle.service_interfaces.internal_protocols import (
    OrchestratorLifecycleCoordinatorProtocol,
)
from orchestrator.queueing.internal_protocols import QueueServiceView

__all__ = ("ImageInvocationDependencies",)


@dataclass(frozen=True, slots=True)
class ImageInvocationDependencies:
    results: ImageResultDependencies
    runtime_instance: ImageRuntimeContextProtocol
    plugin_manager: PluginManagerProtocol
    queue: QueueServiceView
    admit_invocation: ImageInvocationAdmissionCallable
    outcomes: OutcomeManagerProtocol
    response_processor: ResultProcessorProtocol
    lifecycle: OrchestratorLifecycleCoordinatorProtocol
    state_aggregator: StateAggregatorProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageInvocationDependencies",
            results=self.results,
            runtime_instance=self.runtime_instance,
            plugin_manager=self.plugin_manager,
            queue=self.queue,
            admit_invocation=self.admit_invocation,
            outcomes=self.outcomes,
            response_processor=self.response_processor,
            lifecycle=self.lifecycle,
            state_aggregator=self.state_aggregator,
        )
