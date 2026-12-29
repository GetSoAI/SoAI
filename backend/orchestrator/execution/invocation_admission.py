"""SoAI - Final plugin invocation admission [backend/orchestrator/execution/invocation_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import overload

from core.errors.exceptions import ConflictError, ValidationError
from core.logging.trace import get_logger
from core.media.image_request_errors import build_image_request_validation_error
from core.models.model_info_fields import coerce_plugin_name
from core.models.provider_backing import get_model_provider_id, is_provider_backed_model
from core.models.source_identifier import require_source_model_id
from core.plugins.persistent_runtime_truth import get_plugin_status_payload
from core.plugins.protocols import PluginManagerProtocol
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.studio.execution_policy import (
    resolve_task_image_assets,
    resolve_task_image_budget,
    resolve_task_image_execution,
)
from core.studio.image_recipe import ImageRecipeRecord
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task import Task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from core.translation.admission import TRANSLATION_MANIFEST_KEY
from core.translation.binding import build_translation_binding
from core.translation.manifest import TranslationManifest
from core.translation.request_errors import build_translation_request_error
from core.types.json import JSONDict
from orchestrator.execution.image_result_checkpoints import authorize_image_attempt_under_lock
from orchestrator.execution.invocation_outcome import (
    DeferredExecutionFailure,
    ImageAttemptAuthorization,
    RoutingRejection,
)
from orchestrator.image_execution_qualification import (
    require_local_image_execution_declaration,
    validate_local_image_runtime_status,
    validate_local_image_worker,
)
from orchestrator.image_request_resolution import resolve_candidate_image_request
from orchestrator.internal_protocols import VirtualModelHealthProtocol
from orchestrator.lifecycle.service_interfaces.internal_protocols import (
    OrchestratorLifecycleCoordinatorProtocol,
)
from orchestrator.lifecycle.task_tracking.model_context import build_model_context
from orchestrator.queueing.internal_protocols import QueueServiceView
from orchestrator.scheduling.model_eligibility import (
    ModelEligibilityEvaluator,
)
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult

__all__ = ("admit_plugin_invocation",)


LOGGER_NAME = "SoAI.orchestrator.execution.invocation_admission"
OPERATION_ORCHESTRATOR_IMAGE_INVOCATION_ADMISSION = "orchestrator.image_invocation_admission"


@overload
async def admit_plugin_invocation(
    task: Task,
    plugin_instance: PluginInstanceProtocol,
    model_info: JSONDict,
    *,
    queue: QueueServiceView,
    lifecycle: OrchestratorLifecycleCoordinatorProtocol,
    eligibility: ModelEligibilityEvaluator,
    plugin_manager: PluginManagerProtocol,
    image_attempt: ImageAttemptAuthorization,
    pool_observer: VirtualModelHealthProtocol | None = None,
) -> RoutingRejection | Task | DeferredExecutionFailure: ...


@overload
async def admit_plugin_invocation(
    task: Task,
    plugin_instance: PluginInstanceProtocol,
    model_info: JSONDict,
    *,
    queue: QueueServiceView,
    lifecycle: OrchestratorLifecycleCoordinatorProtocol,
    eligibility: ModelEligibilityEvaluator,
    plugin_manager: PluginManagerProtocol,
    pool_observer: VirtualModelHealthProtocol | None = None,
) -> RoutingRejection | None: ...


async def admit_plugin_invocation(
    task: Task,
    plugin_instance: PluginInstanceProtocol,
    model_info: JSONDict,
    *,
    queue: QueueServiceView,
    lifecycle: OrchestratorLifecycleCoordinatorProtocol,
    eligibility: ModelEligibilityEvaluator,
    plugin_manager: PluginManagerProtocol,
    image_attempt: ImageAttemptAuthorization | None = None,
    pool_observer: VirtualModelHealthProtocol | None = None,
) -> RoutingRejection | Task | DeferredExecutionFailure | None:
    if pool_observer is not None:
        await pool_observer.prepare_pool_notifications()
    context = task.require_orchestration_context()
    assets = resolve_task_image_assets(task)
    execution = resolve_task_image_execution(task)
    runtime_execution = execution
    if image_attempt is not None:
        if (
            execution is None
            or not execution.can_authorize_attempt
            or image_attempt.snapshot.lifecycle_epoch is None
            or not execution.snapshot.matches_artifact_binding(image_attempt.snapshot)
        ):
            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
        runtime_execution = replace(execution, snapshot=image_attempt.snapshot)
    plugin_name = coerce_plugin_name(model_info)
    if plugin_name is None or not context.execution_universal_ids:
        return RoutingRejection(task, ModelEligibilityResult("unavailable"))
    universal_id = context.execution_universal_ids[0]
    if model_info.get("universal_id") != universal_id:
        return RoutingRejection(task, ModelEligibilityResult("unavailable"))
    timeout_seconds = float(LOCAL_IO_TIMEOUT_SEC)
    image_budget = resolve_task_image_budget(task, now_ms=epoch_ms())
    if image_budget is not None:
        timeout_seconds = min(timeout_seconds, image_budget.deadline.remaining_seconds())
    if context.execution_budget is not None:
        timeout_seconds = min(
            timeout_seconds, context.execution_budget.deadline.remaining_seconds()
        )
    try:
        if timeout_seconds <= 0:
            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
        async with asyncio.timeout(timeout_seconds) as admission_timeout:
            if execution is not None:
                require_local_image_execution_declaration(model_info, execution.snapshot)
                validate_local_image_worker(
                    plugin_manager, plugin_name, runtime_execution or execution
                )
                status = await get_plugin_status_payload(
                    plugin_instance,
                    operation=OPERATION_ORCHESTRATOR_IMAGE_INVOCATION_ADMISSION,
                    logger=get_logger(LOGGER_NAME),
                    raise_on_error=True,
                )
                validate_local_image_runtime_status(
                    model_info, runtime_execution or execution, status
                )
            async with plugin_manager.lifecycle.invocation_lock_scope(
                plugin_name, timeout_seconds=timeout_seconds
            ) as plugin_lock:
                if not plugin_lock.acquired:
                    return RoutingRejection(task, ModelEligibilityResult("on_cooldown"))
                async with (
                    queue.orchestrator_deps.model_information_service.model_record_read_scope(
                        universal_id
                    ) as record
                ):
                    result = await eligibility.evaluate_record(
                        universal_id,
                        record,
                        set(context.excluded_universal_ids),
                        context.request_requirements,
                    )
                    if result.status != "eligible":
                        return RoutingRejection(task, result)
                    if coerce_plugin_name(record) != plugin_name:
                        return RoutingRejection(task, result)
                    if execution is not None:
                        require_local_image_execution_declaration(record or {}, execution.snapshot)
                    if record is not None and (
                        get_model_provider_id(record) != get_model_provider_id(model_info)
                        or require_source_model_id(record) != require_source_model_id(model_info)
                        or record.get("path") != model_info.get("path")
                        or any(
                            record.get(field_name) != model_info.get(field_name)
                            for field_name in (
                                "provider_revision",
                                "image_descriptor",
                                "openai_capabilities",
                                "openai_capability_evidence",
                                "openai_capabilities_overrides",
                                "openai_transport_capabilities",
                                "local_image_execution",
                                "image_request_support",
                                "instruction_text_execution",
                            )
                        )
                    ):
                        if execution is not None:
                            raise build_image_request_validation_error(
                                "The accepted image model changed before invocation. Submit a new request using the current model.",
                                reason="image_contract_changed",
                            )
                        return RoutingRejection(task, result)
                    if context.translation_checkpoint is not None:
                        manifest = TranslationManifest.from_dict(
                            task.metadata.get(TRANSLATION_MANIFEST_KEY)
                        )
                        current_binding = build_translation_binding(
                            build_model_context(task, record or {}), record or {}
                        )
                        if (
                            replace(
                                current_binding,
                                virtual_model_name=manifest.binding.virtual_model_name,
                            )
                            != manifest.binding
                        ):
                            get_logger(LOGGER_NAME).debug(
                                "Translation binding changed before invocation. task_id=%s accepted=%s current=%s",
                                task.task_id,
                                manifest.binding,
                                current_binding,
                            )
                            raise build_translation_request_error(
                                ValidationError(
                                    "The accepted translator model or provider changed. Submit a new translation using the current model."
                                )
                            )
                        if (
                            manifest.binding.virtual_model_name is not None
                            and not await lifecycle.startup.is_current_virtual_model_member(
                                manifest.binding.virtual_model_name, universal_id
                            )
                        ):
                            raise build_translation_request_error(
                                ValidationError(
                                    "The accepted translator is no longer a member of the selected virtual model. Submit a new translation."
                                )
                            )
                        await queue.orchestrator_deps.model_parameter_service.model_validate_parameters(
                            universal_id,
                            (
                                dict(context.parameter_snapshot[0])
                                if context.parameter_snapshot is not None
                                else {}
                            ),
                        )
                    if context.image_binding is not None:
                        try:
                            resolved_image = await resolve_candidate_image_request(
                                queue,
                                universal_id,
                                record or {},
                                context,
                                context.parameter_overrides.get(universal_id, {}),
                                captured_inputs=assets.inputs if assets is not None else None,
                                image_recipe=(
                                    ImageRecipeRecord.from_dict(task.metadata["image_recipe"])
                                    if execution is not None
                                    else None
                                ),
                            )
                        except (ConflictError, ValidationError):
                            if execution is not None:
                                raise
                            return RoutingRejection(task, ModelEligibilityResult("unsupported"))
                        if (
                            resolved_image is None
                            or resolved_image.binding != context.image_binding
                        ):
                            return RoutingRejection(task, ModelEligibilityResult("unsupported"))
                    if await plugin_manager.get_plugin_instance(plugin_name) is not plugin_instance:
                        return RoutingRejection(task, ModelEligibilityResult("on_cooldown"))
                    if execution is not None:
                        validate_local_image_worker(
                            plugin_manager, plugin_name, runtime_execution or execution
                        )
                    async with task_lock_control(queue.task_registry, task.task_id) as task_lock:
                        current = await load_task_with_drop_control(
                            queue.task_registry, task_lock, task.task_id
                        )
                        if (
                            current is None
                            or current.status.is_terminal()
                            or current.status != task.status
                            or not is_current_routing_binding(task, current)
                        ):
                            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
                        if (
                            await queue.is_task_cancelled(current)
                            or current.execution_timeout_pending
                        ):
                            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
                        if not await lifecycle.task_tracking.register_compatible_task_start_under_lifecycle_lock(
                            plugin_name,
                            context.tracking_id,
                            universal_id,
                            dict(context.startup_params),
                            provider_backed=is_provider_backed_model(record or {}),
                            persistent_runtime=bool(plugin_instance.PERSISTENT),
                        ):
                            return RoutingRejection(task, ModelEligibilityResult("on_cooldown"))
                        if (
                            context.virtual_model_name
                            and not await lifecycle.startup.is_current_virtual_model_member(
                                context.virtual_model_name, universal_id
                            )
                        ):
                            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
                        binding = context.image_binding
                        if (
                            binding is not None
                            and not queue.orchestrator_deps.param_manager.is_current_image_parameter_profile(
                                plugin_name,
                                binding.parameter_profile_id,
                                binding.parameter_fingerprint,
                            )
                        ):
                            return RoutingRejection(task, ModelEligibilityResult("on_cooldown"))
                        if image_attempt is not None:
                            admission = await authorize_image_attempt_under_lock(
                                queue, current, image_attempt
                            )
                            if isinstance(admission, DeferredExecutionFailure):
                                task = admission.task
                            if isinstance(admission, Task):
                                task = admission
                                if admission_timeout.expired():
                                    return RoutingRejection(
                                        task, ModelEligibilityResult("on_cooldown")
                                    )
                                if pool_observer is not None:
                                    pool_observer.record_pool_execution_started(admission)
                            return admission
                        if pool_observer is not None:
                            pool_observer.record_pool_execution_started(current)
                        return None
    except TimeoutError:
        return RoutingRejection(task, ModelEligibilityResult("on_cooldown"))
