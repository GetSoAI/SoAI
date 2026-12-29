"""SoAI - Orchestrator inference execution coordinator [backend/orchestrator/execution/inference_executor.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup, wait_for_task_completion
from core.errors.error_types import ErrorType
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.exceptions import PayloadTooLargeError, StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.orchestrator.routing_config import RoutingConfig, require_routing_config
from core.orchestrator.runtime_config import OrchestratorRuntimeConfig
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.enums import TaskStatus
from core.tasks.errors import TASK_STATE_PERSISTENCE_FAILED_MESSAGE
from core.tasks.orchestration_persistence import persist_with_logging
from core.tasks.status_transitions import update_status
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from orchestrator.execution.accepted_inference_failure import (
    terminalize_unexpected_accepted_inference,
)
from orchestrator.execution.active_inferences import ActiveInferenceInfo
from orchestrator.execution.deferred_outcome_settlement import (
    complete_inference_cleanup,
    settle_deferred_execution_outcome,
)
from orchestrator.execution.event_context import (
    extract_event_context_as_dict,
    is_streaming_request,
)
from orchestrator.execution.image_output_recovery import recover_image_outputs
from orchestrator.execution.inference_executor_dependencies import (
    OrchestratorInferenceExecutorDependencies,
)
from orchestrator.execution.inference_runtime_resolution import (
    resolve_inference_runtime_instance,
)
from orchestrator.execution.invocation_outcome import (
    DeferredExecutionFailure,
    TranslationInvocationResult,
)
from orchestrator.execution.requeue import RequeueTask
from orchestrator.execution.task_creation import create_linked_task
from orchestrator.execution.translation_settlement import settle_translation_invocation

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from orchestrator.execution.invocation_outcome import (
        DeferredInferenceOutcome,
        InferenceExecutionOutcome,
    )

__all__ = ("OrchestratorInferenceExecutor",)

LOGGER_NAME = "SoAI.orchestrator.execution.inference_executor"
OPERATION = "orchestrator.dispatch_and_stream_response"


class OrchestratorInferenceExecutor:
    def __init__(self, deps: OrchestratorInferenceExecutorDependencies) -> None:
        self._deps = deps.orchestrator
        self._routing_config: RoutingConfig | None = deps.routing_config
        self.queue = deps.queue
        self.lifecycle = deps.lifecycle
        self.task_registry = deps.task_registry
        self.health_check_config = deps.config.health_check_config
        self.conservative_billing_threshold = deps.config.conservative_billing_threshold
        self._results = deps.results
        self._engine = deps.engine
        self._image_invocation = deps.image_invocation
        self._translation = deps.translation
        self._outcomes = deps.outcomes
        self._metrics = deps.orchestrator.metrics
        self._active_inferences = deps.active_inferences
        self._cancellations = deps.cancellations
        self.last_logged_config: dict[str, tuple[str, tuple[JSONDict, int] | None]] = {}
        self._last_logged_config_lock = asyncio.Lock()

    @property
    def routing_config(self) -> RoutingConfig:
        return require_routing_config(self._routing_config)

    @routing_config.setter
    def routing_config(self, value: RoutingConfig) -> None:
        self._routing_config = value

    def update_config(self, config: OrchestratorRuntimeConfig) -> None:
        self.health_check_config = config.health_check_config
        self.conservative_billing_threshold = config.conservative_billing_threshold
        self._results.update_config(self.health_check_config, self.conservative_billing_threshold)
        self._engine.update_config(self.health_check_config)

    async def materialize_image_outputs(self, task: Task) -> None:
        await recover_image_outputs(
            self._image_invocation,
            task,
            cancellation_binder=self._deps.task_cancellation_binder,
        )

    async def reconcile_translation(self, task: Task) -> None:
        await settle_translation_invocation(
            self._translation, self._outcomes, TranslationInvocationResult(task)
        )

    async def execute_inference_on_task(
        self,
        task: Task,
        plugin_name: str,
        model_info: JSONDict,
        *,
        native_cleanup_handoff: asyncio.Event | None = None,
    ) -> bool:
        logger = get_logger(LOGGER_NAME)
        plugin_instance = None
        tracking_id: str | None = None
        deferred_outcome: DeferredInferenceOutcome | None = None
        cleanup_complete: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        registry_cleanup_complete = True
        engine_cleanup_complete = True
        execute_task: asyncio.Task[InferenceExecutionOutcome] | None = None
        try:
            context = self.queue.require_orchestration_context(task)
            tracking_id = context.tracking_id
            plugin_instance = await resolve_inference_runtime_instance(
                plugin_name=plugin_name,
                model_info=model_info,
                task=task,
                plugin_manager=self._deps.plugin_manager,
                state_aggregator=self._deps.state_aggregator,
                lifecycle=self.lifecycle,
                outcomes=self._outcomes,
                logger=logger,
            )
            if plugin_instance is None:
                return False
            image_execution = resolve_task_image_execution(task) is not None
            if not image_execution:
                processing_task = await update_status(
                    self.task_registry, task.task_id, TaskStatus.PROCESSING, expected_task=task
                )
                if processing_task is None:
                    return False
                task = processing_task
                context = self.queue.require_orchestration_context(task)
            try:
                if not image_execution:
                    success, _ = await persist_with_logging(
                        self.task_registry,
                        task.task_id,
                        logger=logger,
                        operation="orchestrator.execute_inference",
                    )
                    if not success:
                        await self._outcomes.fail_task(
                            task,
                            TASK_STATE_PERSISTENCE_FAILED_MESSAGE,
                            allow_failover=False,
                        )
                        return False
                model_uid_value = model_info.get("universal_id")
                if not isinstance(model_uid_value, str) or not model_uid_value:
                    raise StateError("Model info missing universal_id.")
                new_config_fingerprint = (
                    model_uid_value,
                    context.parameter_snapshot,
                )
                should_log_config = False
                async with self._last_logged_config_lock:
                    if self.last_logged_config.get(plugin_name) != new_config_fingerprint:
                        self.last_logged_config[plugin_name] = new_config_fingerprint
                        should_log_config = True
                if should_log_config:
                    await self.lifecycle.task_tracking.log_task_configuration(task, model_info)
                registered = asyncio.Event()

                async def execute_registered_inference() -> InferenceExecutionOutcome:
                    await registered.wait()
                    return await self._engine.execute_task(task, plugin_instance, model_info)

                execute_task = create_linked_task(
                    (
                        execute_registered_inference()
                        if image_execution or context.translation_checkpoint is not None
                        else self._engine.execute_task(task, plugin_instance, model_info)
                    ),
                    cancellation_binder=self._deps.task_cancellation_binder,
                    cancellation_id=task.cancellation_id,
                    owner="inference",
                    name=f"orchestrator-execute-{task.task_id}",
                    logger=logger,
                    finalizer_tracker=self._deps.task_finalizer_tracker,
                    metadata={"plugin": plugin_name, "model_uid": model_uid_value},
                    owner_observes_result=True,
                )
                inference_info: ActiveInferenceInfo = {
                    "tracking_id": context.tracking_id,
                    "task_id": task.task_id,
                    "cancellation_id": task.cancellation_id,
                    "context": extract_event_context_as_dict(context),
                    "plugin_name": plugin_name,
                    "model_uid": model_uid_value,
                    "start_time": time.monotonic(),
                    "last_progress_time": time.monotonic(),
                    "stream_activity_seen": False,
                    "is_streaming": is_streaming_request(context),
                    "is_persistent": plugin_instance.PERSISTENT,
                    "reply_channel": task.reply_queue,
                    "task": execute_task,
                    "expected_task": task,
                    "cleanup_complete": cleanup_complete,
                }
                if native_cleanup_handoff is not None:
                    inference_info["native_cleanup_handoff"] = native_cleanup_handoff
                registry_cleanup_complete = False
                await self._active_inferences.register(
                    context.tracking_id,
                    inference_info,
                )
                registered.set()
                result = await execute_task
                if isinstance(result, bool):
                    return result
                task, deferred_outcome = result.task, result
            except RequeueTask:
                logger.warning(
                    "Task [%s] is being re-queued due to a last-moment plugin state change for '%s'.",
                    task.task_id,
                    plugin_name,
                )
                return False
            except asyncio.CancelledError:
                logger.warning("Task [%s] was cancelled during execution.", task.task_id)
                current_task = asyncio.current_task()
                was_task_cancelled = (
                    execute_task is None
                    or not execute_task.cancelled()
                    or bool(current_task and current_task.cancelling())
                )

                async def _handle_cancellation() -> None:
                    nonlocal deferred_outcome
                    task_snapshot = await self.task_registry.get(task.task_id)
                    if task_snapshot is not None and task_snapshot.status.is_terminal():
                        return
                    if tracking_id and self._cancellations.has_cleanup_intent(tracking_id):
                        return
                    if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
                        deferred_outcome = TranslationInvocationResult(task, cancelled=True)
                        return
                    if was_task_cancelled and native_cleanup_handoff is None:
                        return
                    await self._outcomes.cancel_task(task, "Task was cancelled by system or user.")

                await uncancel_then_cleanup(_handle_cancellation())
                if was_task_cancelled or (current_task is not None and current_task.cancelling()):
                    raise
                return False
            except PayloadTooLargeError as exception:
                log_handled_exception(
                    logger,
                    exception,
                    message=f"Task execution request exceeded the IPC payload budget [{task.task_id}]",
                    operation=OPERATION,
                    level="warning",
                )
                deferred_outcome = DeferredExecutionFailure(
                    task, str(exception), False, ErrorType.INVALID_REQUEST
                )
                return False
            except RECOVERABLE_EXCEPTIONS as exception:
                coerced_exception = coerce_to_soai_error(
                    exception,
                    operation="orchestrator.dispatch_and_stream_response",
                )
                log_exception(
                    logger,
                    coerced_exception,
                    message=f"Unhandled exception during task execution [{task.task_id}]",
                    operation=OPERATION,
                )
                deferred_outcome = DeferredExecutionFailure(
                    task,
                    f"Core execution error: {coerced_exception}",
                    False,
                    ErrorType.SERVER_ERROR,
                )
                return False
            finally:
                if tracking_id is not None and execute_task is not None:
                    if not execute_task.done():
                        execute_task.cancel()
                    await wait_for_task_completion(
                        execute_task, retain_resources_until_complete=True
                    )
                    engine_cleanup_complete = (
                        execute_task.cancelled() or execute_task.exception() is None
                    )
                    await uncancel_then_cleanup(
                        self._active_inferences.pop(tracking_id, execution_task=execute_task),
                        retain_resources_until_complete=True,
                    )
                    registry_cleanup_complete = True
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            coerced = coerce_to_soai_error(exception, operation=OPERATION)
            log_exception(
                logger,
                coerced,
                message="Unexpected accepted inference dispatch failure.",
                operation=OPERATION,
                details={"task_id": task.task_id},
                level="error",
            )
            if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
                deferred_outcome = DeferredExecutionFailure(
                    task, "Internal server error.", False, ErrorType.SERVER_ERROR
                )
                return False
            return await terminalize_unexpected_accepted_inference(
                task_registry=self.task_registry,
                outcomes=self._outcomes,
                task=task,
                logger=logger,
                operation=OPERATION,
            )
        finally:
            await complete_inference_cleanup(
                self.queue,
                self._image_invocation.results,
                task,
                cleanup_complete,
                registry_clean=registry_cleanup_complete,
                engine_clean=engine_cleanup_complete,
            )
            await settle_deferred_execution_outcome(
                deferred_outcome,
                queue=self.queue,
                outcomes=self._outcomes,
                image_results=self._image_invocation.results,
                translation=self._translation,
                cleanup_complete=cleanup_complete.result(),
            )
        return False
