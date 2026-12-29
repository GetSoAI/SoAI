"""SoAI - Orchestrator service dependency composition [backend/app/composition/build_orchestrator.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from app.composition.build_orchestrator_control import (
    build_orchestrator_control_and_finalize,
)
from app.composition.build_orchestrator_core import build_orchestrator_core
from app.composition.build_orchestrator_execution import build_orchestrator_execution
from app.composition.image_execution_resources import ImageExecutionResources
from app.types_services_runtime import (
    OrchestratorServiceComponents,
)
from core.media.audio_conversion import AudioConversionResources
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.orchestration_dependencies import StudioImageOrchestrationDependencies
from core.tasks.protocols import (
    CancelTaskCallable,
    SpawnTrackedTaskCallable,
    TaskRegistryProtocol,
)
from core.tasks.protocols_query import TaskRegistryQueryView
from core.tasks.task_cancellation import (
    request_cancellation_scope,
    request_system_cancellation_scope,
)
from features.translation.preparation import (
    TranslationPreparationService,
    TranslationPreparationServiceDependencies,
)
from orchestrator.control.image_candidate_admission import (
    ImageCandidateAdmissionDependencies,
    prepare_image_candidates,
)
from orchestrator.control.image_submission_preparation import (
    ImageSubmissionPreparationDependencies,
)
from orchestrator.control.inference_admission import prepare_inference_request
from orchestrator.control.inference_admission_persistence import (
    build_durable_inference_request,
    notify_created_durable_admission,
)
from orchestrator.control.translation_admission import TranslationAdmissionDependencies
from orchestrator.scheduling.model_eligibility import (
    ModelEligibilityDependencies,
    ModelEligibilityEvaluator,
)
from orchestrator.types import OrchestratorDependencies

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = ("build_orchestrator_services",)


def build_orchestrator_services(
    deps: OrchestratorDependencies,
    task_registry: TaskRegistryProtocol,
    task_registry_queries: TaskRegistryQueryView,
    *,
    tool_name_extractor: Callable[[list[JSONValue]], list[str]],
    spawn_tracked_task: SpawnTrackedTaskCallable,
    cancel_task: CancelTaskCallable,
    image_resources: ImageExecutionResources,
    audio_resources: AudioConversionResources | None = None,
    temp_directory: str | None = None,
) -> OrchestratorServiceComponents:
    core = build_orchestrator_core(
        deps=deps,
        task_registry=task_registry,
        tool_name_extractor=tool_name_extractor,
    )
    eligibility = ModelEligibilityEvaluator(
        ModelEligibilityDependencies(
            model_information_service=deps.model_information_service,
            state_aggregator=deps.state_aggregator,
            circuit_breakers=core.lifecycle.circuit_breakers,
            transient_failures=core.transient_failures,
            set_deferral_reason=core.queue.tracking.set_deferral_reason,
        )
    )
    translation = TranslationPreparationService(
        TranslationPreparationServiceDependencies(
            models=deps.model_information_service, token_counter=deps.prompt_token_counter
        )
    )
    inference_executor, outcomes, active_inference_service = build_orchestrator_execution(
        deps=deps,
        eligibility=eligibility,
        config=core.config,
        queue=core.queue,
        lifecycle=core.lifecycle,
        capacity=core.capacity,
        transient_failures=core.transient_failures,
        virtual_model_health=core.virtual_model_health,
        task_registry=task_registry,
        temp_directory=temp_directory,
        image_resources=image_resources,
        audio_resources=audio_resources,
        translation=translation,
    )
    active_inferences = active_inference_service
    scheduler, handlers, control = build_orchestrator_control_and_finalize(
        deps=deps,
        eligibility=eligibility,
        config=core.config,
        queue=core.queue,
        lifecycle=core.lifecycle,
        transient_failures=core.transient_failures,
        virtual_model_health=core.virtual_model_health,
        virtual_model_rotation=core.virtual_model_rotation,
        capacity=core.capacity,
        task_registry=task_registry,
        task_registry_queries=task_registry_queries,
        shutdown_event=core.shutdown_event,
        is_quiescent=core.is_quiescent,
        inference_executor=inference_executor,
        outcomes=outcomes,
        active_inference_service=active_inferences,
        spawn_tracked_task=spawn_tracked_task,
        cancel_task=cancel_task,
        translation=TranslationAdmissionDependencies(
            preparation=translation,
            runtime=image_resources.runtime_instance,
            shutdown_event=core.shutdown_event,
            quiescent_event=core.is_quiescent,
            finalizers=deps.task_finalizer_tracker,
            cancellation_binder=deps.task_cancellation_binder,
        ),
        image_resources=image_resources,
        temporary_directory=temp_directory,
    )
    return OrchestratorServiceComponents(
        control=control,
        image_submission=StudioImageOrchestrationDependencies(
            prepare_request=partial(
                prepare_inference_request, control, image_policy=ImageExecutionPolicy.STUDIO
            ),
            prepare_execution=partial(
                prepare_image_candidates,
                ImageCandidateAdmissionDependencies(
                    ImageSubmissionPreparationDependencies(
                        core.queue,
                        scheduler.planner,
                        deps.plugin_manager,
                        core.capacity,
                        image_resources.files.read_receipt,
                    ),
                    image_resources.files.inputs,
                    image_resources.files.paths,
                    ImageFileOperationResources(
                        image_resources.pool,
                        deps.task_finalizer_tracker,
                        deps.task_cancellation_binder,
                    ),
                    image_resources.preflight,
                ),
            ),
            build_inference=build_durable_inference_request,
            notify_created=partial(notify_created_durable_admission, control),
            cancel_scope=partial(request_cancellation_scope, core.queue.task_registry),
            interrupt_scope=partial(request_system_cancellation_scope, core.queue.task_registry),
            planner=scheduler.planner,
            shutdown_event=core.shutdown_event,
            quiescent_event=core.is_quiescent,
        ),
        scheduler=scheduler,
        queue=core.queue,
        lifecycle=core.lifecycle,
        handlers=handlers,
        inference_executor=inference_executor,
        outcomes=outcomes,
        active_inferences=active_inferences,
    )
