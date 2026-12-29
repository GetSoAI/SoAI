"""SoAI - Orchestrator execution assembly helpers [backend/app/composition/build_orchestrator_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial

from app.composition.image_execution_resources import ImageExecutionResources
from core.concurrency.lock_registry import TTLAsyncLockRegistry, TTLAsyncLockRegistryDependencies
from core.media.audio_conversion import AudioConversionResources
from core.models.model_compatibility_choices import ModelCompatibilityChoiceCache
from core.openai.image_format_compatibility import ImageFormatCompatibilityResources
from core.orchestrator.runtime_config import OrchestratorRuntimeConfig
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task import Task
from core.translation.protocols import TranslationPreparationProtocol
from core.types.json import JSONDict
from orchestrator.capacity.capacity_service import OrchestratorCapacity
from orchestrator.execution.active_inference_service import (
    ActiveInferenceService,
    ActiveInferenceServiceDependencies,
)
from orchestrator.execution.active_inferences import (
    ActiveInferenceRegistry,
    ActiveInferenceRegistryDependencies,
)
from orchestrator.execution.cancellation import InflightCancellationManager
from orchestrator.execution.delivery import DeliveryManager
from orchestrator.execution.dependencies import (
    DeliveryManagerDependencies,
    ExecutorEngineDependencies,
    InferencePayloadPreparerDependencies,
    InflightCancellationManagerDependencies,
    OutcomeManagerDependencies,
    ResultProcessorDependencies,
)
from orchestrator.execution.engine import ExecutorEngine
from orchestrator.execution.image_invocation_dependencies import ImageInvocationDependencies
from orchestrator.execution.image_result_dependencies import ImageResultDependencies
from orchestrator.execution.inference_executor import OrchestratorInferenceExecutor
from orchestrator.execution.inference_executor_dependencies import (
    OrchestratorInferenceExecutorDependencies,
)
from orchestrator.execution.invocation_admission import admit_plugin_invocation
from orchestrator.execution.invocation_outcome import RoutingRejection
from orchestrator.execution.outcomes import OutcomeManager
from orchestrator.execution.payload import InferencePayloadPreparer
from orchestrator.execution.results import ResultProcessor
from orchestrator.execution.translation_dependencies import TranslationExecutionDependencies
from orchestrator.failover_cooldowns import TransientFailureCooldowns
from orchestrator.lifecycle.service import OrchestratorLifecycle
from orchestrator.queueing.service import OrchestratorQueue
from orchestrator.scheduling.model_eligibility import ModelEligibilityEvaluator
from orchestrator.types import OrchestratorDependencies
from orchestrator.virtual_model_health import VirtualModelHealth

__all__ = ("build_orchestrator_execution",)


def build_orchestrator_execution(
    *,
    deps: OrchestratorDependencies,
    eligibility: ModelEligibilityEvaluator,
    config: OrchestratorRuntimeConfig,
    queue: OrchestratorQueue,
    lifecycle: OrchestratorLifecycle,
    capacity: OrchestratorCapacity,
    transient_failures: TransientFailureCooldowns,
    virtual_model_health: VirtualModelHealth,
    task_registry: TaskRegistryProtocol,
    image_resources: ImageExecutionResources,
    audio_resources: AudioConversionResources | None = None,
    translation: TranslationPreparationProtocol,
    temp_directory: str | None,
) -> tuple[OrchestratorInferenceExecutor, OutcomeManager, ActiveInferenceService]:
    active_inferences = ActiveInferenceRegistry(ActiveInferenceRegistryDependencies())
    delivery = DeliveryManager(
        DeliveryManagerDependencies(
            queue=queue,
            task_registry=task_registry,
        ),
    )
    payload_preparer = InferencePayloadPreparer(
        InferencePayloadPreparerDependencies(
            queue=queue,
            model_information_service=deps.model_information_service,
        ),
    )
    results = ResultProcessor(
        ResultProcessorDependencies(
            queue=queue,
            active_inferences=active_inferences,
            health_check_config=config.health_check_config,
            metrics=deps.metrics,
            conservative_billing_threshold=config.conservative_billing_threshold,
            prompt_token_counter=deps.prompt_token_counter,
            temp_directory=temp_directory,
            audio_resources=audio_resources,
        ),
    )
    image_results = ImageResultDependencies(
        database=image_resources.database,
        operation_status=image_resources.operation_status,
        tracking=queue.tracking,
        active_inferences=active_inferences,
        registry=task_registry,
        stage_output=image_resources.files.stage_output,
        publish_output=image_resources.files.publish_output,
        read_receipt=image_resources.files.read_receipt,
        assets_lease=image_resources.files.assets_lease,
        cleanup_inputs=image_resources.files.cleanup_inputs,
        cleanup_private=image_resources.files.cleanup_private,
        verify_restored_original=image_resources.files.verify_restored_original,
        pool=image_resources.pool,
        user_workspace_locks=image_resources.user_workspace_locks,
        finalizers=deps.task_finalizer_tracker,
        cancellation_binder=deps.task_cancellation_binder,
    )
    outcomes = OutcomeManager(
        OutcomeManagerDependencies(
            eligibility=eligibility,
            queue=queue,
            lifecycle=lifecycle,
            transient_failures=transient_failures,
            virtual_model_health=virtual_model_health,
            task_registry=task_registry,
            delivery=delivery,
            metrics=deps.metrics,
            model_information_service=deps.model_information_service,
            database_models=deps.database_models,
            database_api_keys=deps.database_api_keys,
            event_bus=deps.bus,
            image_results=image_results,
            temp_directory=temp_directory,
        ),
    )
    admit_image_invocation = partial(
        admit_plugin_invocation,
        queue=queue,
        lifecycle=lifecycle,
        eligibility=eligibility,
        plugin_manager=deps.plugin_manager,
        pool_observer=virtual_model_health,
    )

    async def admit_invocation(
        task: Task, plugin_instance: PluginInstanceProtocol, model_info: JSONDict
    ) -> RoutingRejection | None:
        return await admit_plugin_invocation(
            task,
            plugin_instance,
            model_info,
            queue=queue,
            lifecycle=lifecycle,
            eligibility=eligibility,
            plugin_manager=deps.plugin_manager,
            pool_observer=virtual_model_health,
        )

    image_invocation = ImageInvocationDependencies(
        results=image_results,
        runtime_instance=image_resources.runtime_instance,
        plugin_manager=deps.plugin_manager,
        queue=queue,
        admit_invocation=admit_image_invocation,
        outcomes=outcomes,
        response_processor=results,
        lifecycle=lifecycle,
        state_aggregator=deps.state_aggregator,
    )
    translation_execution = TranslationExecutionDependencies(
        translation,
        task_registry,
        active_inferences,
        queue,
        deps.task_finalizer_tracker,
        deps.task_cancellation_binder,
    )
    engine = ExecutorEngine(
        ExecutorEngineDependencies(
            admit_invocation=admit_invocation,
            image_invocation=image_invocation,
            translation=translation_execution,
            finalizer_tracker=deps.task_finalizer_tracker,
            queue=queue,
            lifecycle=lifecycle,
            capacity=capacity,
            task_registry=task_registry,
            state_aggregator=deps.state_aggregator,
            active_inferences=active_inferences,
            payload_preparer=payload_preparer,
            results=results,
            outcomes=outcomes,
            metrics=deps.metrics,
            health_check_config=config.health_check_config,
            role_policy_resolver=deps.chat_template_role_policy_resolver,
            output_token_cap_field_choices=ModelCompatibilityChoiceCache(),
            endpoint_choices=ModelCompatibilityChoiceCache(),
            image_format_compatibility=ImageFormatCompatibilityResources(
                choices=ModelCompatibilityChoiceCache(),
                locks=TTLAsyncLockRegistry[tuple[str, ...]](
                    TTLAsyncLockRegistryDependencies(ttl_seconds=1800, max_size=4096)
                ),
                plugins=deps.plugin_manager,
                preparation=image_resources.vision_preparation,
            ),
            licensing_status=deps.licensing_status,
        ),
    )
    cancellations = InflightCancellationManager(
        InflightCancellationManagerDependencies(
            active_inferences=active_inferences,
            task_registry=task_registry,
            cancellation_binder=deps.task_cancellation_binder,
            finalizer_tracker=deps.task_finalizer_tracker,
            cancel_task=outcomes.cancel_task,
            fail_task=outcomes.fail_task,
        ),
    )
    inference_executor = OrchestratorInferenceExecutor(
        OrchestratorInferenceExecutorDependencies(
            orchestrator=deps,
            config=config,
            routing_config=deps.routing_config,
            queue=queue,
            lifecycle=lifecycle,
            task_registry=task_registry,
            active_inferences=active_inferences,
            cancellations=cancellations,
            results=results,
            engine=engine,
            outcomes=outcomes,
            image_invocation=image_invocation,
            translation=translation_execution,
        ),
    )
    active_inference_service = ActiveInferenceService(
        ActiveInferenceServiceDependencies(
            active_inferences=active_inferences,
            cancellations=cancellations,
        ),
    )
    return (inference_executor, outcomes, active_inference_service)
