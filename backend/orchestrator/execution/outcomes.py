"""SoAI - Task outcome finalization for success, failure, and cancellation [backend/orchestrator/execution/outcomes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.error_types import ErrorType
from core.errors.http_status_classification import (
    resolve_execution_error_type_for_http_status,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.status_mapping import error_type_to_status_code
from core.events.protocols import EventBusProtocol
from core.metrics.protocols import MetricsManagerProtocol
from core.models.protocols_database import DatabaseModelsProtocol
from core.openai.audio_upload_responses import (
    is_audio_upload_error_response,
    read_audio_upload_error_response,
)
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.image_execution import ImageExecutionPolicy
from core.tasks.enums import TaskStatus
from core.tasks.errors import TASK_STATE_PERSISTENCE_FAILED_MESSAGE
from core.tasks.orchestration_authority import (
    is_current_execution_attempt,
    is_current_image_timeout_owner,
    is_current_routing_binding,
)
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.validation.strings import coerce_required_non_empty_str
from orchestrator.execution.dependencies import OutcomeManagerDependencies
from orchestrator.execution.image_terminal_cleanup import settle_interrupted_image_task_resources
from orchestrator.execution.internal_protocols import DeliveryManagerProtocol
from orchestrator.execution.outcome_api_key_quotas import finalize_openai_api_key_quota
from orchestrator.execution.outcome_failover import (
    requeue_failover_task,
    try_failover_task,
)
from orchestrator.execution.outcome_finalization import OutcomeFinalizationDependencies
from orchestrator.execution.outcome_resource_release import release_terminal_resources
from orchestrator.execution.outcome_success import handle_successful_task_outcome
from orchestrator.execution.outcome_terminal_failure import (
    can_claim_failure,
    execute_terminal_failure_outcome,
)
from orchestrator.execution.streaming_completion import StreamingCompletion
from orchestrator.execution.waiter_failures import (
    cancel_waiters_for_routing_key,
    fail_waiters_for_routing_key,
)
from orchestrator.internal_protocols import (
    TransientFailureCooldownsProtocol,
    VirtualModelHealthProtocol,
)
from orchestrator.lifecycle.service_interfaces.internal_protocols import (
    OrchestratorLifecycleCoordinatorProtocol,
)
from orchestrator.queueing.internal_protocols import QueueServiceView

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("OutcomeManager",)


class OutcomeManager:
    def __init__(self, deps: OutcomeManagerDependencies) -> None:
        self._eligibility = deps.eligibility
        self._queue: QueueServiceView = deps.queue
        self._lifecycle: OrchestratorLifecycleCoordinatorProtocol = deps.lifecycle
        self._transient_failures: TransientFailureCooldownsProtocol = deps.transient_failures
        self._virtual_model_health: VirtualModelHealthProtocol = deps.virtual_model_health
        self._task_registry: TaskRegistryProtocol = deps.task_registry
        self._delivery: DeliveryManagerProtocol = deps.delivery
        self._metrics: MetricsManagerProtocol = deps.metrics
        self._model_information_service = deps.model_information_service
        self._database_models: DatabaseModelsProtocol = deps.database_models
        self._database_api_keys = deps.database_api_keys
        self._event_bus: EventBusProtocol = deps.event_bus
        self._temp_directory: str | None = deps.temp_directory
        self._finalization_dependencies = OutcomeFinalizationDependencies(
            queue=self._queue,
            virtual_model_health=self._virtual_model_health,
            task_registry=self._task_registry,
            outcomes=self,
            metrics=self._metrics,
            temp_directory=self._temp_directory,
            image_results=deps.image_results,
        )

    async def settle_interrupted_image_resources(
        self, task: Task, *, reclaim_deleted_original: bool = False
    ) -> None:
        await settle_interrupted_image_task_resources(
            self._finalization_dependencies.image_results,
            task,
            reclaim_deleted_original=reclaim_deleted_original,
        )

    async def settle_expired_image_task(self, task: Task) -> None:
        await release_terminal_resources(self._queue, task)
        await self.settle_interrupted_image_resources(task)
        await finalize_openai_api_key_quota(self._database_api_keys, task, actual_units=0)

    async def succeed_task(
        self,
        task: Task,
        *,
        result: JSONDict | None = None,
        is_streaming: bool = False,
        streaming_completion: StreamingCompletion | JSONDict | None = None,
    ) -> None:
        current_task = await self._task_registry.get(task.task_id)
        if current_task is not None and not is_current_execution_attempt(
            task, current_task, allow_availability_updates=True
        ):
            return
        if is_audio_upload_error_response(result):
            status_code, error_payload = read_audio_upload_error_response(result)
            public_error = ErrorPublicPayload(
                code=coerce_required_non_empty_str(
                    error_payload["type"], label="Audio upload error type"
                ),
                message=coerce_required_non_empty_str(
                    error_payload["message"], label="Audio upload error message"
                ),
                http_status=status_code,
            )
            await execute_terminal_failure_outcome(
                queue=self._queue,
                delivery=self._delivery,
                task_registry=self._task_registry,
                finalization_dependencies=self._finalization_dependencies,
                metrics=self._metrics,
                database_api_keys=self._database_api_keys,
                task=task,
                reason=public_error.message,
                status=TaskStatus.FAILED,
                error_type=resolve_execution_error_type_for_http_status(status_code),
                public_error=public_error,
                audio_upload_error_response=result,
            )
            return
        await handle_successful_task_outcome(
            queue=self._queue,
            lifecycle=self._lifecycle,
            delivery=self._delivery,
            task_registry=self._task_registry,
            finalization_dependencies=self._finalization_dependencies,
            metrics=self._metrics,
            model_information_service=self._model_information_service,
            database_models=self._database_models,
            database_api_keys=self._database_api_keys,
            event_bus=self._event_bus,
            task=task,
            result=result,
            is_streaming=is_streaming,
            streaming_completion=streaming_completion,
        )
        await self._settle_translation_cancellation(task)

    async def cancel_task(
        self,
        task: Task,
        reason: str,
        *,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
    ) -> None:
        current_task = await self._task_registry.get(task.task_id)
        if (
            current_task is not None
            and current_task.status.is_terminal()
            and not current_task.execution_timeout_pending
        ):
            return
        if (
            current_task is not None
            and (
                resolve_task_image_execution(task) is not None
                or resolve_task_image_execution(current_task) is not None
            )
            and not is_current_routing_binding(task, current_task)
            and not is_current_image_timeout_owner(task, current_task)
        ):
            return
        task = current_task if current_task is not None else task
        if task.status.is_terminal() and not task.execution_timeout_pending:
            return
        context = task.orchestration_context
        if context is not None and context.execution_timeout_claim is not None:
            await self.fail_task(task, reason, allow_failover=False)
            return
        execution = context.image_execution if context is not None else None
        if (
            execution is not None
            and execution.policy is ImageExecutionPolicy.STUDIO
            and task.cancellation_requested_at_ms is None
            and self._queue.shutdown_event.is_set()
        ):
            return
        await execute_terminal_failure_outcome(
            queue=self._queue,
            delivery=self._delivery,
            task_registry=self._task_registry,
            finalization_dependencies=self._finalization_dependencies,
            metrics=self._metrics,
            database_api_keys=self._database_api_keys,
            task=task,
            reason=reason,
            status=TaskStatus.CANCELLED,
            error_type=error_type,
        )

    async def fail_task(
        self,
        task: Task,
        reason: str,
        *,
        allow_failover: bool = True,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
        reason_is_public: bool = False,
        public_error: ErrorPublicPayload | None = None,
    ) -> None:
        cached_task = await self._task_registry.get(task.task_id)
        if cached_task is not None and not can_claim_failure(task, cached_task, error_type):
            return
        task = cached_task if cached_task is not None else task
        if task.status.is_terminal() and not task.execution_timeout_pending:
            return
        context = task.orchestration_context
        timeout_claim = context.execution_timeout_claim if context is not None else None
        if timeout_claim is not None:
            public_error = timeout_claim.public_error
            reason = public_error.message
            error_type = ErrorType.TIMEOUT_ERROR
            allow_failover = False
        task, did_failover = (
            await try_failover_task(
                self._queue,
                self._lifecycle,
                self._transient_failures,
                task,
                billing_failure=error_type is ErrorType.PAYMENT_REQUIRED,
                eligibility=self._eligibility,
            )
            if allow_failover
            else (task, False)
        )
        current_task = await self._task_registry.get(task.task_id)
        owns_image_timeout = is_current_image_timeout_owner(task, current_task)
        if current_task is not None and not (
            is_current_routing_binding(task, current_task) or owns_image_timeout
        ):
            return
        if owns_image_timeout and current_task is not None:
            task = current_task
        if did_failover:
            requeue_result = await requeue_failover_task(self._queue, self._task_registry, task)
            task = requeue_result.task
            if requeue_result.requeued or requeue_result.superseded:
                return
            if not requeue_result.blocked_by_delivery:
                reason = TASK_STATE_PERSISTENCE_FAILED_MESSAGE
                public_error = None
        if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
            message = (
                public_error.message
                if public_error is not None
                else (
                    reason
                    if reason_is_public
                    else "Translation failed. Open the task diagnostics and try again."
                )
            )
            if error_type is ErrorType.TIMEOUT_ERROR:
                message += " Check the backend connection and the request or streaming inactivity timeout before retrying."
            public_error = ErrorPublicPayload(
                code="translation_failed",
                message=message,
                http_status=(
                    public_error.http_status
                    if public_error is not None and public_error.http_status is not None
                    else error_type_to_status_code(error_type)
                ),
                trace_id=public_error.trace_id if public_error is not None else None,
            )
        await execute_terminal_failure_outcome(
            queue=self._queue,
            delivery=self._delivery,
            task_registry=self._task_registry,
            finalization_dependencies=self._finalization_dependencies,
            metrics=self._metrics,
            database_api_keys=self._database_api_keys,
            task=task,
            reason=reason,
            status=TaskStatus.FAILED,
            error_type=error_type,
            reason_is_public=reason_is_public,
            public_error=public_error,
        )
        await self._settle_translation_cancellation(task)

    async def _settle_translation_cancellation(self, task: Task) -> None:
        if task.task_type != TASK_TYPE_TEXT_TRANSLATION:
            return
        current = await self._task_registry.get(task.task_id, force_refresh=True)
        if (
            current is not None
            and not current.status.is_terminal()
            and current.cancellation_requested_at_ms is not None
        ):
            await self.cancel_task(current, "Translation cancelled before finalization.")

    async def fail_waiters(
        self,
        routing_key: str,
        reason: str,
        *,
        allow_failover: bool = True,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
        public_error: ErrorPublicPayload | None = None,
    ) -> None:
        await fail_waiters_for_routing_key(
            routing_key=routing_key,
            reason=reason,
            allow_failover=allow_failover,
            error_type=error_type,
            public_error=public_error,
            unregister_pending_queue=self._queue.tracking.unregister_pending_queue,
            fail_task=self.fail_task,
        )

    async def cancel_waiters(
        self,
        routing_key: str,
        reason: str,
        *,
        error_type: ErrorType = ErrorType.SERVER_ERROR,
    ) -> None:
        await cancel_waiters_for_routing_key(
            routing_key=routing_key,
            reason=reason,
            error_type=error_type,
            unregister_pending_queue=self._queue.tracking.unregister_pending_queue,
            cancel_task=self.cancel_task,
        )
