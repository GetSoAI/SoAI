"""SoAI - Task execution engine with timeout and error handling [backend/orchestrator/execution/engine.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import httpx2

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.config.numeric import coerce_positive_float
from core.errors.error_types import ErrorType
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import SoAIError
from core.errors.http_recoverable import HTTP_RECOVERABLE_EXCEPTIONS
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.licensing.admission import LicensingOperationClass
from core.licensing.enforcement import LICENSING_RESTRICTED_MESSAGE
from core.licensing.protocols import LicensingStatusProtocol
from core.logging.rate_limited_logger import RateLimitedLogger
from core.logging.trace import get_logger
from core.metrics.protocols import MetricsManagerProtocol
from core.models.model_info_fields import coerce_plugin_name
from core.models.provider_backing import get_model_provider_id, is_provider_backed_model
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.state.protocols import StateAggregatorProtocol
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.orchestration_authority import is_current_translation_invocation
from core.tasks.protocols import TaskFinalizerTrackerProtocol, TaskRegistryProtocol
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from orchestrator.capacity.slot_lease import PluginSlotLease
from orchestrator.execution.accepted_inference_failure import (
    terminalize_unexpected_accepted_inference,
)
from orchestrator.execution.dependencies import (
    ExecutorEngineDependencies,
)
from orchestrator.execution.engine_failure_handling import handle_execution_failure
from orchestrator.execution.engine_task_cleanup import cleanup_task_execution
from orchestrator.execution.internal_protocols import (
    ActiveInferenceRegistryProtocol,
    InferencePayloadPreparerProtocol,
    OutcomeManagerProtocol,
    ResultProcessorProtocol,
)
from orchestrator.execution.invocation_outcome import DeferredExecutionFailure
from orchestrator.execution.model_capacity_admission import acquire_execution_capacity
from orchestrator.execution.plugin_cancellation_notification import (
    notify_plugin_task_cancelled,
)
from orchestrator.execution.plugin_slot_dispatch import execute_task_within_plugin_slot
from orchestrator.execution.requeue import RequeueTask
from orchestrator.internal_protocols import OrchestratorCapacityProtocol
from orchestrator.lifecycle.service_interfaces.internal_protocols import (
    OrchestratorLifecycleCoordinatorProtocol,
)
from orchestrator.queueing.internal_protocols import QueueServiceView

if TYPE_CHECKING:
    from core.models.model_compatibility_choices import ModelCompatibilityChoiceCache
    from core.openai.chat_template_role_policy_resolver import (
        ChatTemplateRolePolicyResolver,
    )
    from core.openai.image_format_compatibility import ImageFormatCompatibilityResources
    from core.types.json import JSONDict
    from orchestrator.execution.invocation_outcome import InferenceExecutionOutcome

__all__ = ("ExecutorEngine",)

LOGGER_NAME = "SoAI.orchestrator.execution.engine"
OPERATION_ORCHESTRATOR_TASK_EXECUTION = "orchestrator.task_execution"
_EXECUTION_FAILURE_EXCEPTIONS: tuple[type[Exception], ...] = (
    SoAIError,
    httpx2.HTTPStatusError,
    *HTTP_RECOVERABLE_EXCEPTIONS,
)


class ExecutorEngine:
    def __init__(self, deps: ExecutorEngineDependencies) -> None:
        self._admit_invocation = deps.admit_invocation
        self._image_invocation = deps.image_invocation
        self._translation = deps.translation
        self._queue: QueueServiceView = deps.queue
        self._lifecycle: OrchestratorLifecycleCoordinatorProtocol = deps.lifecycle
        self._capacity: OrchestratorCapacityProtocol = deps.capacity
        self._task_registry: TaskRegistryProtocol = deps.task_registry
        self._state_aggregator: StateAggregatorProtocol = deps.state_aggregator
        self._active_inferences: ActiveInferenceRegistryProtocol = deps.active_inferences
        self._payload_preparer: InferencePayloadPreparerProtocol = deps.payload_preparer
        self._results: ResultProcessorProtocol = deps.results
        self._outcomes: OutcomeManagerProtocol = deps.outcomes
        self._metrics: MetricsManagerProtocol = deps.metrics
        self._finalizer_tracker: TaskFinalizerTrackerProtocol = deps.finalizer_tracker
        self._health_check_config: JSONDict = deps.health_check_config
        self._role_policy_resolver: ChatTemplateRolePolicyResolver = deps.role_policy_resolver
        self._output_token_cap_field_choices: ModelCompatibilityChoiceCache = (
            deps.output_token_cap_field_choices
        )
        self._endpoint_choices: ModelCompatibilityChoiceCache = deps.endpoint_choices
        self._image_format_compatibility: ImageFormatCompatibilityResources = (
            deps.image_format_compatibility
        )
        self._licensing_status: LicensingStatusProtocol = deps.licensing_status
        self._requeue_inside_slot_warners: dict[str, RateLimitedLogger] = {}

    def update_config(self, health_check_config: JSONDict) -> None:
        self._health_check_config = health_check_config

    async def execute_task(
        self,
        task: Task,
        plugin_instance: PluginInstanceProtocol,
        model_info: JSONDict,
    ) -> InferenceExecutionOutcome:
        logger = get_logger(LOGGER_NAME)
        admission = await self._licensing_status.admission(LicensingOperationClass.ORDINARY)
        if not admission.allowed:
            await self._outcomes.fail_task(
                task,
                LICENSING_RESTRICTED_MESSAGE,
                allow_failover=False,
            )
            return False
        plugin_name = coerce_plugin_name(model_info)
        if plugin_name is None:
            await self._outcomes.fail_task(
                task,
                "Model info missing plugin name.",
                allow_failover=False,
            )
            return False
        model_uid_value = model_info.get("universal_id")
        if not isinstance(model_uid_value, str) or not model_uid_value:
            await self._outcomes.fail_task(
                task,
                "Model info missing universal_id.",
                allow_failover=False,
            )
            return False
        health_check_config = dict(self._health_check_config)
        request_timeout = float(LONG_REQUEST_TIMEOUT_SEC)
        active_registered = False
        completed = False
        cancelled = False
        tracking_id: str | None = None
        is_persistent = bool(plugin_instance.PERSISTENT)
        stored_cancellation: asyncio.CancelledError | None = None
        slot_lease = PluginSlotLease.noop(plugin_name)
        try:
            logger.trace(
                "Task %s waiting for concurrency slot on plugin '%s'.",
                task.task_id,
                plugin_name,
            )
            context = self._queue.require_orchestration_context(task)
            if task.orchestration_context is None:
                task = task.with_orchestration_context(context)
            admitted_budget = context.execution_budget
            if (
                admitted_budget is not None
                and admitted_budget.generation == context.execution_generation
                and admitted_budget.health_check_config is not None
            ):
                health_check_config = dict(admitted_budget.health_check_config)
            request_timeout = coerce_positive_float(
                health_check_config.get(
                    "NON_STREAMING_TIMEOUT_SEC",
                    LONG_REQUEST_TIMEOUT_SEC,
                ),
                default=LONG_REQUEST_TIMEOUT_SEC,
                minimum=0.0,
                label="MODELS.ROUTING.HEALTH_CHECKS.NON_STREAMING_TIMEOUT_SEC",
                logger=logger,
            )
            tracking_id = context.tracking_id
            if not tracking_id:
                await self._outcomes.fail_task(
                    task,
                    "Missing tracking id for task",
                    allow_failover=False,
                )
                return False
            event = context.event
            if event is None:
                await self._outcomes.fail_task(
                    task,
                    "Missing inference event for task",
                    allow_failover=False,
                )
                return False
            slot_lease = await acquire_execution_capacity(
                self._capacity, self._queue, task, plugin_name, model_info
            )
            active_registered = (
                await self._lifecycle.task_tracking.try_register_compatible_task_start(
                    plugin_name,
                    tracking_id,
                    model_uid_value,
                    dict(context.startup_params),
                    provider_backed=is_provider_backed_model(model_info),
                    persistent_runtime=is_persistent,
                )
            )
            task, outcome = await execute_task_within_plugin_slot(
                self._admit_invocation,
                self._task_registry,
                self._state_aggregator,
                self._active_inferences,
                self._payload_preparer,
                self._results,
                self._outcomes,
                self._metrics,
                self._role_policy_resolver,
                self._output_token_cap_field_choices,
                endpoint_choices=self._endpoint_choices,
                image_format_compatibility=self._image_format_compatibility,
                image_invocation=self._image_invocation,
                translation=self._translation,
                lifecycle=self._lifecycle,
                finalizer_tracker=self._finalizer_tracker,
                requeue_inside_slot_warners=self._requeue_inside_slot_warners,
                admission_registered=active_registered,
                task=task,
                plugin_name=plugin_name,
                plugin_instance=plugin_instance,
                tracking_id=tracking_id,
                request_timeout=request_timeout,
                health_check_config=health_check_config,
                model_info=model_info,
                event=event,
                logger=logger,
            )
            completed = outcome if isinstance(outcome, bool) else False
            return outcome
        except RequeueTask:
            return False
        except asyncio.CancelledError as cancellation_exception:
            cancelled = True
            stored_cancellation = cancellation_exception
            current_task = await uncancel_then_cleanup(self._task_registry.get(task.task_id))
            current_context = (
                current_task.orchestration_context if current_task is not None else None
            )
            if (
                current_context is not None
                and current_context.execution_timeout_claim is not None
                and task.task_type != TASK_TYPE_TEXT_TRANSLATION
            ):
                task = current_task if current_task is not None else task
                await uncancel_then_cleanup(
                    self._outcomes.fail_task(
                        task,
                        current_context.execution_timeout_claim.public_error.message,
                        allow_failover=False,
                    )
                )
            if (
                task.orchestration_context is not None
                and resolve_task_image_execution(task) is None
            ):
                await uncancel_then_cleanup(
                    notify_plugin_task_cancelled(
                        task=task,
                        plugin_instance=plugin_instance,
                        plugin_name=plugin_name,
                        context_source=task.orchestration_context,
                        logger=logger,
                    ),
                )
            return False
        except _EXECUTION_FAILURE_EXCEPTIONS as exception:
            if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
                current = await self._task_registry.get(task.task_id, force_refresh=True)
                if current is not None and not is_current_translation_invocation(task, current):
                    return False
                task = current if current is not None else task
            return await handle_execution_failure(
                queue=self._queue,
                lifecycle=self._lifecycle,
                state_aggregator=self._state_aggregator,
                outcomes=self._outcomes,
                task=task,
                plugin_instance=plugin_instance,
                plugin_name=plugin_name,
                exception=exception,
                provider_id=get_model_provider_id(model_info),
                request_timeout=request_timeout,
            )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            coerced = coerce_to_soai_error(
                exception,
                operation=OPERATION_ORCHESTRATOR_TASK_EXECUTION,
            )
            log_exception(
                logger,
                coerced,
                message="Unexpected accepted inference execution failure.",
                operation=OPERATION_ORCHESTRATOR_TASK_EXECUTION,
                details={"task_id": task.task_id},
                level="error",
            )
            if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
                current = await self._task_registry.get(task.task_id, force_refresh=True)
                if current is not None and not is_current_translation_invocation(task, current):
                    return False
                return DeferredExecutionFailure(
                    current if current is not None else task,
                    "Translation execution failed. Review the task details before retrying.",
                    False,
                    ErrorType.SERVER_ERROR,
                    True,
                )
            return await terminalize_unexpected_accepted_inference(
                task_registry=self._task_registry,
                outcomes=self._outcomes,
                task=task,
                logger=logger,
                operation=OPERATION_ORCHESTRATOR_TASK_EXECUTION,
            )
        finally:
            await uncancel_then_cleanup(
                cleanup_task_execution(
                    lifecycle=self._lifecycle,
                    active_inferences=self._active_inferences,
                    plugin_name=plugin_name,
                    tracking_id=tracking_id,
                    task_id=task.task_id,
                    completed=completed,
                    cancelled=cancelled,
                    is_persistent=is_persistent,
                    active_registered=active_registered,
                    slot_lease=slot_lease,
                ),
                retain_resources_until_complete=True,
            )
            if stored_cancellation is not None:
                raise stored_cancellation
