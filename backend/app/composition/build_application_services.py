"""SoAI - Service graph composition for application assembly [backend/app/composition/build_application_services.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.application_dependencies import ApplicationUpdaterModuleDependencies
from app.composition.application_bootstrap_state import ApplicationBootstrapState
from app.composition.build_managers import build_application_managers
from app.composition.build_studio import (
    build_studio_artifact_service,
    build_studio_submission_service,
    start_studio_lifecycle,
)
from app.composition.image_runtime_context import build_image_runtime_context
from app.edition_composition import EditionComposition
from app.types_services_foundation import InfrastructureServices
from app.types_services_runtime import (
    HostManagementServices,
    ModelContextProtocolServices,
    ModelServices,
    OrchestratorServices,
    PluginServices,
    StorageServices,
)
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.licensing.protocols import LicensingStatusProtocol
from core.runtime.process_exit_deadline import ProcessExitDeadline
from core.studio.tool_services import StudioToolServices
from features.studio.artifacts import StudioArtifactService
from features.studio.creation_deletion import StudioCreationDeletion
from features.studio.submission import StudioSubmissionService

if TYPE_CHECKING:
    from core.timing.startup_timings import StartupTimingsRecorder

__all__ = (
    "ApplicationServiceComposition",
    "build_application_services",
)


@dataclass(frozen=True, slots=True)
class ApplicationServiceComposition:
    studio_submission: StudioSubmissionService
    studio_artifacts: StudioArtifactService
    studio_deletion: StudioCreationDeletion
    infrastructure_services: InfrastructureServices
    plugin_services: PluginServices
    orchestrator_services: OrchestratorServices
    storage_services: StorageServices
    model_context_protocol_services: ModelContextProtocolServices
    model_services: ModelServices
    host_management_services: HostManagementServices | None


async def build_application_services(
    *,
    bootstrap_state: ApplicationBootstrapState,
    updater_module_dependencies: ApplicationUpdaterModuleDependencies,
    lifecycle_logger: logging.Logger,
    startup_timings: StartupTimingsRecorder,
    edition_composition: EditionComposition,
    licensing_status: LicensingStatusProtocol,
    process_exit_deadline: ProcessExitDeadline,
    logs_export_pool: BoundedBlockingPool,
    file_content_pool: BoundedBlockingPool,
    user_workspace_locks: AsyncLockRegistryProtocol[int],
) -> ApplicationServiceComposition:
    image_runtime = build_image_runtime_context(
        bootstrap_state.configuration_services.config,
        edition_composition.licensing.edition,
        file_content_pool,
    )
    (
        infrastructure_services,
        plugin_services,
        orchestrator_services,
        storage_services,
        model_context_protocol_services,
        model_services,
    ) = await build_application_managers(
        bootstrap_state.configuration_foundation.config,
        bootstrap_state.configuration_foundation.files,
        bootstrap_state.configuration_services.routing_config,
        bootstrap_state.runtime_foundation.runtime_state,
        bootstrap_state.database_services,
        bootstrap_state.infrastructure_services,
        bootstrap_state.task_services,
        bootstrap_state.configuration_foundation.runtime_flags_service,
        bootstrap_state.paths.plugin_directory,
        bootstrap_state.paths.backends_directory,
        bootstrap_state.config_manager,
        bootstrap_state.runtime_foundation.lifecycle_coordinator,
        updater_module_dependencies=updater_module_dependencies,
        lifecycle_logger=lifecycle_logger,
        startup_timings=startup_timings,
        licensing_status=licensing_status,
        edition=edition_composition.licensing.edition,
        process_exit_deadline=process_exit_deadline,
        logs_export_pool=logs_export_pool,
        file_content_pool=file_content_pool,
        user_workspace_locks=user_workspace_locks,
        image_runtime=image_runtime,
    )
    host_management_builder = edition_composition.host_management.build_services
    host_management_services = None
    if host_management_builder is not None:
        host_management_services = host_management_builder(
            configuration_services=bootstrap_state.configuration_services,
            infrastructure_services=infrastructure_services,
            database_services=bootstrap_state.database_services,
            task_services=bootstrap_state.task_services,
            system_restart_requester=(
                bootstrap_state.runtime_foundation.runtime_state.system_restart_requester
            ),
        )
    infrastructure_services.communications.sync_actor.attach_mcp_server(
        model_context_protocol_services.coordinator.server,
    )
    infrastructure_services.communications.sync_actor.attach_licensing_status(
        licensing_status,
    )
    studio_submission = build_studio_submission_service(
        config=bootstrap_state.configuration_services.config,
        runtime_instance=image_runtime,
        user_workspace_locks=user_workspace_locks,
        account_reader=bootstrap_state.database_services.core.reader,
        tasks=bootstrap_state.database_services.studio_workflow,
        catalog=bootstrap_state.database_services.studio_catalog,
        admissions=bootstrap_state.database_services.studio_admissions,
        operation_status=bootstrap_state.database_services.operation_status,
        orchestration=orchestrator_services.image_submission,
        storage=storage_services,
        pool=file_content_pool,
        cancellation_binder=bootstrap_state.task_services.cancellation.binder,
        finalizers=bootstrap_state.task_services.cancellation.finalizer_tracker,
    )
    studio_artifacts = build_studio_artifact_service(
        registry=bootstrap_state.task_services.task_registry,
        database=bootstrap_state.database_services.studio_artifact_records,
        operation_status=bootstrap_state.database_services.operation_status,
        storage=storage_services,
        settle_private_resources=orchestrator_services.outcomes.settle_interrupted_image_resources,
        pool=file_content_pool,
        finalizers=bootstrap_state.task_services.cancellation.finalizer_tracker,
        cancellation_binder=bootstrap_state.task_services.cancellation.binder,
    )
    model_context_protocol_services.coordinator.server.utility_tools.attach_studio(
        StudioToolServices(
            studio_submission, studio_artifacts, bootstrap_state.database_services.studio_workflow
        )
    )
    studio_deletion = await start_studio_lifecycle(
        databases=bootstrap_state.database_services,
        tasks=bootstrap_state.task_services,
        infrastructure=infrastructure_services,
        storage=storage_services,
        settle_private_resources=orchestrator_services.outcomes.settle_interrupted_image_resources,
        pool=file_content_pool,
        studio_submission=studio_submission,
    )
    return ApplicationServiceComposition(
        studio_submission=studio_submission,
        studio_artifacts=studio_artifacts,
        studio_deletion=studio_deletion,
        infrastructure_services=infrastructure_services,
        plugin_services=plugin_services,
        orchestrator_services=orchestrator_services,
        storage_services=storage_services,
        model_context_protocol_services=model_context_protocol_services,
        model_services=model_services,
        host_management_services=host_management_services,
    )
