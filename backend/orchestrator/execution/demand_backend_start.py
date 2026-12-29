"""SoAI - On-demand backend startup before inference timing [backend/orchestrator/execution/demand_backend_start.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.errors.external_service_exception import ExternalServiceError
from core.plugins.persistent_runtime_truth import invoke_plugin_start
from core.tasks.execution_budget import ExecutionBudgetPhase, resolve_execution_limit
from core.timing.constants import CONTROL_TIMEOUT_SEC, SETUP_TIMEOUT_SEC
from core.validation.numbers import coerce_optional_float_from_json
from orchestrator.execution.execution_budget_admission import admit_inference_execution_budget
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    await_within_execution_budget,
)
from orchestrator.execution.transport_failure_diagnostics import sanitize_health_ping_detail

if TYPE_CHECKING:
    from core.plugins.protocols_instance import PluginInstanceProtocol
    from core.tasks.execution_budget import ExecutionLimit
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task
    from core.types.json import JSONDict
    from orchestrator.execution.internal_protocols import ActiveInferenceRegistryProtocol

__all__ = ("start_demand_backend_for_inference",)


async def start_demand_backend_for_inference(
    *,
    task: Task,
    plugin: PluginInstanceProtocol,
    task_registry: TaskRegistryProtocol,
    active_inferences: ActiveInferenceRegistryProtocol,
    request_limit: ExecutionLimit,
    health_check_config: JSONDict | None,
) -> tuple[Task, bool]:
    task, budget = await admit_inference_execution_budget(
        task_registry=task_registry,
        active_inferences=active_inferences,
        task=task,
        limit=resolve_execution_limit(CONTROL_TIMEOUT_SEC, request_limit.caller_seconds),
        health_check_config=health_check_config,
        phase=ExecutionBudgetPhase.BACKEND_STATUS,
    )
    if budget is None:
        return task, False
    if budget.phase == ExecutionBudgetPhase.BACKEND_STATUS:
        status = await await_within_execution_budget(
            plugin.get_status(),
            budget=budget,
            phase=ExecutionPhase.BACKEND_START,
            task_registry=task_registry,
            task=task,
        )
        ready_timeout = coerce_optional_float_from_json(status.get("backend_start_timeout_sec"))
        if ready_timeout is None or ready_timeout <= 0:
            raise StateError("The plugin did not report a valid backend startup timeout.")
        task, budget = await admit_inference_execution_budget(
            task_registry=task_registry,
            active_inferences=active_inferences,
            task=task,
            limit=resolve_execution_limit(
                ready_timeout + SETUP_TIMEOUT_SEC, request_limit.caller_seconds
            ),
            health_check_config=health_check_config,
            phase=ExecutionBudgetPhase.BACKEND_START,
        )
        if budget is None:
            return task, False
    if budget.phase == ExecutionBudgetPhase.INFERENCE:
        return task, True
    if not await await_within_execution_budget(
        invoke_plugin_start(plugin.start),
        budget=budget,
        phase=ExecutionPhase.BACKEND_START,
        task_registry=task_registry,
        task=task,
    ):
        _, detail = await await_within_execution_budget(
            plugin.health_ping(),
            budget=budget,
            phase=ExecutionPhase.BACKEND_START,
            task_registry=task_registry,
            task=task,
        )
        message = "The inference backend failed to start. Check the backend status and retry."
        if detail.strip():
            message = f"{message} {sanitize_health_ping_detail(detail)}"
        error = ExternalServiceError(message)
        error.public_message = message
        raise error
    return task, True
