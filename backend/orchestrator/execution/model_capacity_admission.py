"""SoAI - Authoritative model capacity admission [backend/orchestrator/execution/model_capacity_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import StateError, ValidationError
from core.models.provider_backing import get_model_provider_id
from core.studio.execution_policy import resolve_task_image_budget, resolve_task_image_execution
from core.studio.operation_policy import image_initial_capacity_seconds
from core.studio.task_metadata import has_image_task_metadata
from core.tasks.execution_budget import ExecutionBudget, ExecutionBudgetSource
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from core.validation.record_fields import require_int
from orchestrator.capacity.slot_lease import PluginSlotLease
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    execution_phase_timeout_error,
)
from orchestrator.internal_protocols import OrchestratorCapacityProtocol
from orchestrator.queueing.internal_protocols import QueueServiceView

__all__ = ("acquire_execution_capacity",)


def _require_current_declaration(record: JSONDict | None, accepted: JSONDict) -> None:
    if record is None or get_model_provider_id(record) != get_model_provider_id(accepted):
        raise StateError("The model execution capacity declaration is no longer available.")
    if "execution_concurrency_limit" in record:
        require_int(
            record["execution_concurrency_limit"],
            label="execution_concurrency_limit",
            minimum=1,
            build_error=ValidationError,
        )
    for field in (
        "source_model_id",
        "path",
        "execution_concurrency_limit",
        "local_image_execution",
        "image_descriptor",
    ):
        if record.get(field) != accepted.get(field):
            raise StateError("The model execution declaration changed while waiting for capacity.")


async def acquire_execution_capacity(
    capacity: OrchestratorCapacityProtocol,
    queue: QueueServiceView,
    task: Task,
    plugin_name: str,
    model_info: JSONDict,
) -> PluginSlotLease:
    execution = (
        resolve_task_image_execution(task) if has_image_task_metadata(task.metadata) else None
    )
    if "execution_concurrency_limit" not in model_info and execution is None:
        return await capacity.acquire_plugin_slot(plugin_name, model_info=model_info)
    identifier = model_info.get("universal_id")
    if not isinstance(identifier, str) or not identifier:
        raise StateError("Model execution capacity requires a model identity.")
    information = queue.orchestrator_deps.model_information_service
    deadline: float | None = None
    budget: ExecutionBudget | None = None
    if execution is not None:
        budget = resolve_task_image_budget(task, now_ms=epoch_ms())
        if budget is None:
            duration = image_initial_capacity_seconds(execution.execution_duration_ms)
            capacity_deadline = deadline_after(duration)
            budget = ExecutionBudget(
                started_monotonic=capacity_deadline.deadline_monotonic - duration,
                deadline=capacity_deadline,
                source=ExecutionBudgetSource.CALLER_REQUEST,
            )
        deadline = budget.deadline.deadline_monotonic
    lease = PluginSlotLease.noop(plugin_name)
    wait_started = time.monotonic()
    limit_seconds = budget.deadline.remaining_seconds() if budget is not None else 0.0
    admitted = False
    timeout = asyncio.timeout_at(deadline)
    try:
        async with timeout:
            if budget is not None and budget.deadline.expired():
                raise TimeoutError
            async with information.model_record_read_scope(identifier) as record:
                _require_current_declaration(record, model_info)
            if budget is not None and budget.deadline.expired():
                raise TimeoutError
            lease = await capacity.acquire_plugin_slot(plugin_name, model_info=model_info)
            async with information.model_record_read_scope(identifier) as record:
                _require_current_declaration(record, model_info)
            if budget is not None and budget.deadline.expired():
                raise TimeoutError
        admitted = True
        return lease
    except TimeoutError as exception:
        if budget is None or not (timeout.expired() or budget.deadline.expired()):
            raise
        raise execution_phase_timeout_error(
            budget,
            ExecutionPhase.CAPACITY,
            wait_started_monotonic=wait_started,
            limit_seconds=limit_seconds,
        ) from exception
    finally:
        if not admitted:
            lease.release()
