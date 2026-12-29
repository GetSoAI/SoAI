"""SoAI - Qualified image native call lifetime and stop receipts [backend/orchestrator/execution/image_runtime_call.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.errors.backend_lifecycle import IpcCancellationCleanupError
from core.errors.exceptions import ModelOutputContractError, StateError, ValidationError
from core.errors.public_projection import project_public_error
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_non_execution import ImageNonExecutionProof
from core.studio.lifecycle_logging import log_studio_lifecycle
from core.studio.operation_policy import (
    IMAGE_NATIVE_CLEANUP_MESSAGE,
    IMAGE_NATIVE_CLEANUP_PHASE,
    IMAGE_TIMEOUT_CLEANUP_MESSAGE,
    IMAGE_TIMEOUT_CLEANUP_PHASE,
)
from core.studio.runtime_ownership import ImageRuntimeOwnership
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.execution_budget import ExecutionBudget
from core.tasks.execution_timeout_claim import claim_execution_timeout
from core.tasks.progress_reporting import report_progress_without_status_change
from core.tasks.task import Task
from core.timing.constants import CONTROL_TIMEOUT_SEC, RESPONSIVE_TIMEOUT_SEC, STANDARD_DELAY_SEC
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from core.types.json import JSONDict
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    ExecutionPhaseTimeoutError,
    execution_phase_timeout_error,
)
from orchestrator.execution.image_result_dependencies import ImageResultDependencies

if TYPE_CHECKING:
    from core.models.model_context import ModelContext
    from core.plugins.protocols_instance import PluginInstanceProtocol
    from core.runtime.request_context import RequestContext

__all__ = (
    "ImageRuntimeCallState",
    "await_image_runtime_call",
    "invoke_qualified_image_plugin",
    "read_native_image_response",
    "settle_image_runtime_call",
)


LOGGER_NAME = "SoAI.orchestrator.execution.image_runtime_call"


@dataclass(slots=True)
class ImageRuntimeCallState:
    ownership: ImageRuntimeOwnership
    worker: asyncio.Task[JSONDict | AsyncIterable[bytes]] | None = None
    unsettled: bool = False


def read_native_image_response(
    result: JSONDict | AsyncIterable[bytes], authority: ImageAttemptAuthority
) -> tuple[JSONDict, ImageNonExecutionProof | None]:
    if not isinstance(result, dict):
        raise ModelOutputContractError(
            "Qualified image execution requires a completed indexed result."
        )
    if result.get("type") == "not_executed":
        proof = ImageNonExecutionProof.from_dict(result)
        if proof.attempt_token != authority.attempt_token or proof.snapshot != authority.snapshot:
            raise ModelOutputContractError(
                "Image non-execution proof has different attempt authority."
            )
        return result, proof
    try:
        authority.require_completed_response(result)
    except ValidationError as exception:
        failure = ModelOutputContractError("Image completion did not prove attempt ownership.")
        failure.public_message = "The image backend returned a response that could not be verified for this attempt. Review the operation before submitting new work."
        raise failure from exception
    return result, None


async def invoke_qualified_image_plugin(
    plugin: PluginInstanceProtocol,
    payload: JSONDict,
    request_context: RequestContext,
    model_context: ModelContext,
    task: Task,
    *,
    budget: ExecutionBudget,
) -> JSONDict | AsyncIterable[bytes]:
    log_studio_lifecycle(task, "dispatched", get_logger(LOGGER_NAME), payload=payload)
    if budget.deadline.expired():
        raise execution_phase_timeout_error(
            budget,
            ExecutionPhase.DISPATCH,
            wait_started_monotonic=budget.deadline.deadline_monotonic,
            limit_seconds=0.0,
        )
    return await plugin.handle_request(payload, request_context, model_context)


async def await_image_runtime_call(
    files: ImageResultDependencies,
    state: ImageRuntimeCallState,
    operation: Coroutine[None, None, JSONDict | AsyncIterable[bytes]],
    *,
    task: Task,
    budget: ExecutionBudget,
) -> JSONDict | AsyncIterable[bytes]:
    if state.unsettled:
        operation.close()
        raise StateError("Image native work cannot replace an unsettled call.")
    state.worker = spawn_tracked_task(
        operation,
        name="qualified-image-native-call",
        cancellation_binder=files.cancellation_binder,
        cancellation_id=create_system_cancellation_id("qualified-image-native-call"),
        owner="qualified-image-native-call",
        finalizer_tracker=files.finalizers,
        owner_observes_result=True,
    )
    state.unsettled = True
    started = time.monotonic()
    remaining = budget.deadline.remaining_seconds()
    done, _pending = await asyncio.wait((state.worker,), timeout=remaining)
    if done:
        try:
            return state.worker.result()
        except ExecutionPhaseTimeoutError as exception:
            if exception.attribution.phase is ExecutionPhase.DISPATCH:
                state.unsettled = False
            raise
    failure = execution_phase_timeout_error(
        budget,
        ExecutionPhase.RESPONSE,
        wait_started_monotonic=started,
        limit_seconds=remaining,
    )
    try:
        await report_progress_without_status_change(
            files.registry,
            task.task_id,
            None,
            status_message=IMAGE_TIMEOUT_CLEANUP_MESSAGE,
            details=IMAGE_TIMEOUT_CLEANUP_PHASE,
        )
    finally:
        await settle_image_runtime_call(files, state, task, failure)
    public_error = project_public_error(failure)
    if public_error is None:
        raise StateError("Image native timeout requires safe public failure guidance.")
    if not await claim_execution_timeout(files.registry, task.task_id, public_error):
        raise asyncio.CancelledError()
    raise failure


async def settle_image_runtime_call(
    files: ImageResultDependencies,
    state: ImageRuntimeCallState | None,
    task: Task,
    cause: Exception,
) -> None:
    if state is None or not state.unsettled:
        return
    settlement = spawn_tracked_task(
        _settle_native_owner(files, state, task, cause),
        name="qualified-image-native-settlement",
        cancellation_binder=files.cancellation_binder,
        cancellation_id=create_system_cancellation_id("qualified-image-native-settlement"),
        owner="qualified-image-native-settlement",
        finalizer_tracker=files.finalizers,
        owner_observes_result=True,
    )
    await uncancel_then_cleanup(settlement, retain_resources_until_complete=True)


async def _settle_native_owner(
    files: ImageResultDependencies,
    state: ImageRuntimeCallState,
    task: Task,
    cause: Exception,
) -> None:
    worker = state.worker
    if worker is not None and not worker.done():
        worker.cancel()
    if worker is not None and await uncancel_then_cleanup(
        _joined_cooperatively(worker, state.ownership), retain_resources_until_complete=True
    ):
        state.unsettled = False
        return
    retirement = _start_retirement(files, state.ownership, cause)
    try:
        done, _pending = await asyncio.wait((retirement,), timeout=CONTROL_TIMEOUT_SEC)
        if done and not retirement.cancelled():
            try:
                retirement.result()
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                cause.add_note(f"Image runtime retirement requires reconciliation: {exception}")
    finally:
        if not state.ownership.native_stopped.is_set():
            get_logger(LOGGER_NAME).warning(
                "Image runtime cleanup remains unresolved; retaining its native owner and capacity. task_id=%s worker_generation=%s",
                task.task_id,
                state.ownership.worker_generation,
            )
            await uncancel_then_cleanup(
                _reconcile_native_owner(files, task, state.ownership, cause, retirement),
                retain_resources_until_complete=True,
            )
        state.unsettled = False
    if worker is not None:
        await asyncio.wait((worker,), timeout=RESPONSIVE_TIMEOUT_SEC)
        if worker.done() and not worker.cancelled():
            worker.exception()


def _start_retirement(
    files: ImageResultDependencies, ownership: ImageRuntimeOwnership, cause: Exception
) -> asyncio.Task[None]:
    return spawn_tracked_task(
        ownership.stop(cause),
        name="qualified-image-worker-retirement",
        cancellation_binder=files.cancellation_binder,
        cancellation_id=create_system_cancellation_id("qualified-image-worker-retirement"),
        owner="qualified-image-worker-retirement",
        finalizer_tracker=files.finalizers,
        owner_observes_result=True,
    )


async def _reconcile_native_owner(
    files: ImageResultDependencies,
    task: Task,
    ownership: ImageRuntimeOwnership,
    cause: Exception,
    retirement: asyncio.Task[None],
) -> None:
    active = await files.active_inferences.get(task.require_orchestration_context().tracking_id)
    handoff = active.get("native_cleanup_handoff") if active is not None else None
    if not isinstance(cause, ExecutionPhaseTimeoutError):
        try:
            await report_progress_without_status_change(
                files.registry,
                task.task_id,
                None,
                status_message=IMAGE_NATIVE_CLEANUP_MESSAGE,
                details=IMAGE_NATIVE_CLEANUP_PHASE,
            )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            cause.add_note(f"Image native stop progress could not be recorded: {exception}")
    if handoff is not None:
        handoff.set()
    retry = 0
    while not ownership.native_stopped.is_set():
        delay = compute_exponential_backoff_seconds(
            retry,
            base_seconds=STANDARD_DELAY_SEC,
            maximum_seconds=CONTROL_TIMEOUT_SEC,
            jitter_ratio=0.25,
        )
        try:
            await asyncio.wait_for(ownership.native_stopped.wait(), timeout=delay)
        except TimeoutError:
            if retirement.done() and not ownership.native_stopped.is_set():
                retirement = _start_retirement(files, ownership, cause)
                retry += 1


async def _joined_cooperatively(
    worker: asyncio.Task[JSONDict | AsyncIterable[bytes]], ownership: ImageRuntimeOwnership
) -> bool:
    done, _pending = await asyncio.wait(
        (worker,), timeout=CONTROL_TIMEOUT_SEC + RESPONSIVE_TIMEOUT_SEC
    )
    if not done or ownership.native_stopped.is_set():
        return False
    if not worker.cancelled():
        failure = worker.exception()
        if failure is None or isinstance(failure, IpcCancellationCleanupError):
            return False
    return await ownership.confirm_retained()
