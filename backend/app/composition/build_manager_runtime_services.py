"""SoAI - Manager runtime services assembly [backend/app/composition/build_manager_runtime_services.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from app.composition.build_inactivity_monitor import build_inactivity_monitor
from app.composition.build_mcp import build_mcp_services_coordinator
from app.composition.build_media_parsing import build_media_parsing_services
from app.composition.build_storage import build_storage_services
from app.composition.manager_preconditions import ManagerPreconditions
from app.composition.storage_file_explorer_composition import FileExplorerFoundation
from app.internal_protocols import LifecycleCoordinatorProtocol
from app.types_services_foundation import InfrastructureServices
from app.types_services_runtime import (
    ModelContextProtocolServices,
    OrchestratorServiceComponents,
    OrchestratorServices,
    StorageServices,
)
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.config.protocols import ConfigManagerProtocol, ConfigProtocol
from core.files.conversion_publication import resolve_conversion_storage_root
from core.files.conversion_staging import ConversionResources
from core.files.upload_policy import resolve_temp_directory_runtime
from core.licensing.protocols import LicensingStatusProtocol
from core.licensing.types import Edition
from core.media.speech_child_tasks import SpeechChildTaskOwner, SpeechChildTaskOwnerDependencies
from core.media.speech_transcription_gateway import SpeechTranscriptionGatewayDependencies
from core.media.vision_preparation_async import VisionPreparationResources
from core.models.protocols import (
    ModelInformationServiceProtocol,
    ModelResolutionServiceProtocol,
    VirtualModelServiceProtocol,
)
from core.orchestrator.protocols_lifecycle import OrchestratorControlProtocol
from core.plugins.protocols import PluginManagerProtocol
from core.plugins.protocols_instance import FilesProtocol
from core.runtime.process_exit_deadline import ProcessExitDeadline
from core.runtime.protocols import RuntimeFlagsViewProtocol, RuntimeStateStoreProtocol
from core.tool_calls.protocols import ToolCallExecutorProtocol
from files.conversion_dispatch import CONVERSION_INPUT_BYTES
from files.conversion_input import ConversionInputCatalog
from files.conversion_service import FileConversionService
from files.dependencies import FileConversionServiceDependencies
from files.parsers.document_conversion import DocumentConversionResources
from models.information.speech_catalog import (
    SpeechCatalogService,
    SpeechCatalogServiceDependencies,
)
from orchestrator.tool_calls.dependencies import ToolCallProcessorDependencies
from orchestrator.tool_calls.service import ToolCallProcessor

if TYPE_CHECKING:
    import httpx2

    from core.concurrency.protocols import AsyncLockRegistryProtocol
    from core.events.protocols import EventBusProtocol
    from core.tasks.protocols import (
        TaskCancellationBinderProtocol,
        TaskFinalizerTrackerProtocol,
    )
    from core.timing.startup_timings import StartupTimingsRecorder
    from core.tool_calls.protocols import DatabaseToolCallsProtocol

__all__ = ("build_manager_runtime_services",)


def _build_tool_call_processor(
    *,
    database_tool_calls: DatabaseToolCallsProtocol,
    tool_executor: ToolCallExecutorProtocol,
    event_bus: EventBusProtocol,
    cancellation_binder: TaskCancellationBinderProtocol,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
) -> ToolCallProcessor:
    return ToolCallProcessor(
        ToolCallProcessorDependencies(
            database_tool_calls=database_tool_calls,
            tool_executor=tool_executor,
            event_bus=event_bus,
            cancellation_binder=cancellation_binder,
            finalizer_tracker=finalizer_tracker,
        ),
    )


def build_manager_runtime_services(
    *,
    file_explorer: FileExplorerFoundation,
    config: ConfigProtocol,
    files: FilesProtocol,
    runtime_flags: RuntimeFlagsViewProtocol,
    http_client: httpx2.AsyncClient,
    runtime_state: RuntimeStateStoreProtocol,
    preconditions: ManagerPreconditions,
    infrastructure_services: InfrastructureServices,
    config_manager: ConfigManagerProtocol,
    lifecycle_coordinator: LifecycleCoordinatorProtocol,
    model_resolution_service: ModelResolutionServiceProtocol,
    model_information_service: ModelInformationServiceProtocol,
    model_virtual_model_service: VirtualModelServiceProtocol,
    plugin_manager: PluginManagerProtocol,
    orchestrator_control_instance: OrchestratorControlProtocol,
    lifecycle_logger: logging.Logger,
    startup_timings: StartupTimingsRecorder,
    orchestrator_components: OrchestratorServiceComponents,
    licensing_status: LicensingStatusProtocol,
    edition: Edition,
    process_exit_deadline: ProcessExitDeadline,
    logs_export_pool: BoundedBlockingPool,
    file_content_pool: BoundedBlockingPool,
    vision_preparation: VisionPreparationResources,
    user_workspace_locks: AsyncLockRegistryProtocol[int],
) -> tuple[
    OrchestratorServices,
    StorageServices,
    ModelContextProtocolServices,
]:
    media_parsing = build_media_parsing_services(
        vision_preparation=vision_preparation,
        config=config,
        file_content_pool=file_content_pool,
        storage_manager=infrastructure_services.hardware.storage,
        speech_transcription=SpeechTranscriptionGatewayDependencies(
            children=SpeechChildTaskOwner(
                SpeechChildTaskOwnerDependencies(
                    event_bus=preconditions.event_bus,
                    task_registry=preconditions.task_registry,
                    task_type_routing=preconditions.task_type_routing_service,
                    temp_root=resolve_temp_directory_runtime(config),
                    finalizer_tracker=preconditions.finalizer_tracker,
                ),
            ),
            speech_catalog=SpeechCatalogService(
                SpeechCatalogServiceDependencies(
                    database_plugins=preconditions.database_plugins,
                    database_models=preconditions.database_models,
                    model_information_service=model_information_service,
                ),
            ),
            model_resolution_service=model_resolution_service,
            model_information_service=model_information_service,
            virtual_model_service=model_virtual_model_service,
        ),
    )
    mcp_coordinator_instance = build_mcp_services_coordinator(
        file_content_pool=file_content_pool,
        database_path=preconditions.database_core.writer.db_path,
        mutation_locks=file_explorer.locks,
        protected_paths=file_explorer.core.protected_paths,
        playwright_sessions=infrastructure_services.playwright_sessions,
        config=config,
        runtime_flags=runtime_flags,
        http_client=http_client,
        storage_manager=infrastructure_services.hardware.storage,
        hardware_manager=infrastructure_services.hardware.manager,
        hardware_control=infrastructure_services.hardware.control,
        hardware_soaibench=infrastructure_services.hardware.soaibench,
        terminal=infrastructure_services.hardware.terminal,
        database_files=preconditions.database_files,
        database_conversation_knowledge_attachments=(
            preconditions.database_conversation_knowledge_attachments
        ),
        database_knowledge_prompt_state=preconditions.database_knowledge_prompt_state,
        database_memory=preconditions.database_memory,
        database_users=preconditions.database_users,
        database_conversations=preconditions.database_conversations,
        database_messages=preconditions.database_messages,
        database_agent_event_sequences=preconditions.database_agent_event_sequences,
        database_agent_todo_state=preconditions.database_agent_todo_state,
        database_agent_plan=preconditions.database_agent_plan,
        database_prompts=preconditions.database_prompts,
        database_notifications=preconditions.database_notifications,
        conversation_attention=infrastructure_services.conversation_attention,
        database_password_vault=preconditions.database_password_vault,
        database_automations=preconditions.database_automations,
        database_chat_identity_defaults=preconditions.database_chat_identity_defaults,
        database_chat_model_defaults=preconditions.database_chat_model_defaults,
        database_automation_runs=preconditions.database_automation_runs,
        database_tool_calls=preconditions.database_tool_calls,
        database_read_video=preconditions.database_read_video,
        database_skills=preconditions.database_skills,
        database_plugins=preconditions.database_plugins,
        database_tasks=preconditions.database_tasks,
        database_mcp=preconditions.database_mcp,
        event_bus=preconditions.event_bus,
        task_registry=preconditions.task_registry,
        task_registry_queries=preconditions.task_registry_queries,
        cancellation_history=preconditions.cancellation_history,
        cancellation_event_bus=preconditions.cancellation_event_bus,
        token_collection=preconditions.token_collection,
        cancellation_binder=preconditions.cancellation_binder,
        finalizer_tracker=preconditions.finalizer_tracker,
        model_resolution_service=model_resolution_service,
        model_information_service=model_information_service,
        model_virtual_model_service=model_virtual_model_service,
        plugin_manager=plugin_manager,
        metrics_manager=preconditions.metrics_manager,
        lifecycle_coordinator=lifecycle_coordinator,
        secret_handle_store=infrastructure_services.secret_handle_store,
        external_accounts=infrastructure_services.communications.external_accounts,
        mail_accounts=infrastructure_services.communications.mail_accounts,
        calendar_accounts=infrastructure_services.communications.calendar_accounts,
        mail=infrastructure_services.communications.mail,
        calendar=infrastructure_services.communications.calendar,
        prompt_token_counter=infrastructure_services.prompt_token_counter,
        startup_timings=startup_timings,
        media_parsing=media_parsing,
        licensing_status=licensing_status,
    )
    mcp_coordinator_instance.server.utility_tools.attach_file_conversion(
        FileConversionService(
            FileConversionServiceDependencies(
                explorer=file_explorer.core,
                database_operation_status=preconditions.database_operation_status,
                inputs=ConversionInputCatalog(
                    preconditions.database_files,
                    config,
                    files,
                    file_content_pool,
                    CONVERSION_INPUT_BYTES,
                    preconditions.database_users,
                ),
                documents=DocumentConversionResources(
                    staging=ConversionResources(
                        pool=file_content_pool,
                        storage=infrastructure_services.hardware.storage,
                        capacity=asyncio.BoundedSemaphore(1),
                        scratch_directory=resolve_conversion_storage_root(files),
                    ),
                    document_reader=media_parsing.document_reader,
                    parser_registry=media_parsing.parser_registry,
                    playwright_sessions=infrastructure_services.playwright_sessions,
                ),
                registry=preconditions.task_registry,
                binder=preconditions.cancellation_binder,
                database_tool_calls=preconditions.database_tool_calls,
                workspace_locks=user_workspace_locks,
            )
        )
    )
    tool_executor: ToolCallExecutorProtocol = mcp_coordinator_instance.server
    tool_call_processor_instance = _build_tool_call_processor(
        database_tool_calls=preconditions.database_tool_calls,
        tool_executor=tool_executor,
        event_bus=preconditions.event_bus,
        cancellation_binder=preconditions.cancellation_binder,
        finalizer_tracker=preconditions.finalizer_tracker,
    )
    storage_services = build_storage_services(
        file_explorer=file_explorer,
        edition=edition,
        config=config,
        files=files,
        runtime_state=runtime_state,
        event_bus=preconditions.event_bus,
        domain_event_delivery=infrastructure_services.domain_event_delivery,
        cancellation_coordinator=preconditions.cancellation_coordinator,
        cancellation_history=preconditions.cancellation_history,
        cancellation_event_bus=preconditions.cancellation_event_bus,
        token_collection=preconditions.token_collection,
        cancellation_binder=preconditions.cancellation_binder,
        finalizer_tracker=preconditions.finalizer_tracker,
        task_registry=preconditions.task_registry,
        database_core=preconditions.database_core,
        database_notifications=preconditions.database_notifications,
        database_files=preconditions.database_files,
        database_operation_status=preconditions.database_operation_status,
        orchestrator_control=orchestrator_control_instance,
        config_manager=config_manager,
        storage_manager=infrastructure_services.hardware.storage,
        lifecycle_coordinator=lifecycle_coordinator,
        media_parsing=media_parsing,
        process_exit_deadline=process_exit_deadline,
        logs_export_pool=logs_export_pool,
        file_content_pool=file_content_pool,
    )
    inactivity_monitor_instance = build_inactivity_monitor(
        config=config,
        event_bus=preconditions.event_bus,
        runtime_state=runtime_state,
        cancellation_binder=preconditions.cancellation_binder,
        finalizer_tracker=preconditions.finalizer_tracker,
        metrics_manager=preconditions.metrics_manager,
        lifecycle_logger=lifecycle_logger,
        lifecycle_coordinator=lifecycle_coordinator,
        process_exit_deadline=process_exit_deadline,
    )
    orchestrator_services = OrchestratorServices(
        image_submission=orchestrator_components.image_submission,
        queue=orchestrator_components.queue,
        scheduler=orchestrator_components.scheduler,
        inference_executor=orchestrator_components.inference_executor,
        outcomes=orchestrator_components.outcomes,
        active_inferences=orchestrator_components.active_inferences,
        handlers=orchestrator_components.handlers,
        lifecycle=orchestrator_components.lifecycle,
        control=orchestrator_components.control,
        tool_call_processor=tool_call_processor_instance,
        inactivity_monitor=inactivity_monitor_instance,
    )
    model_context_protocol_services = ModelContextProtocolServices(
        coordinator=mcp_coordinator_instance,
    )
    return (
        orchestrator_services,
        storage_services,
        model_context_protocol_services,
    )
