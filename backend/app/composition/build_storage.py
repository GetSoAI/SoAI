"""SoAI - Storage service composition for application assembly [backend/app/composition/build_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import ExitStack
from functools import partial

from app.backup.backup_service import ApplicationBackupService
from app.backup.service_dependencies import ApplicationBackupServiceDependencies
from app.composition.storage_file_explorer_composition import (
    FileExplorerFoundation,
    build_file_explorer_services,
)
from app.internal_protocols import LifecycleCoordinatorProtocol
from app.lifecycle.signals import require_runtime_restart
from app.media_parsing_services import MediaParsingServices
from app.types_services_runtime import StorageServices
from core.concurrency.bounded_blocking import (
    BoundedBlockingPool,
    create_bounded_thread_pool,
    shutdown_bounded_pool_executor,
)
from core.config.protocols import ConfigManagerProtocol, ConfigProtocol
from core.database.protocols import DatabaseCoreProtocol, DatabaseOperationStatusProtocol
from core.events.protocols import DurableEventDeliveryProtocol, EventBusProtocol
from core.files.protocols import DatabaseFilesProtocol
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.hardware.protocols_storage import StorageManagerProtocol
from core.licensing.types import Edition
from core.logging.trace import get_logger
from core.notifications.protocols_database import DatabaseNotificationsProtocol
from core.orchestrator.protocols_lifecycle import OrchestratorControlProtocol
from core.plugins.protocols_instance import FilesProtocol
from core.runtime.process_exit_deadline import ProcessExitDeadline
from core.runtime.protocols import RuntimeStateStoreProtocol
from core.tasks.protocols import (
    CancellationCoordinatorProtocol,
    CancellationEventBusProtocol,
    CancellationHistoryProtocol,
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
    TaskRegistryProtocol,
    TokenCollectionProtocol,
)
from features.file_explorer.image_workspace_access import prepare_image_workspace
from files.dependencies import FileManagerDependencies
from files.manager import FileManager
from files.settings import resolve_file_manager_settings

__all__ = ("build_storage_services",)

BACKUP_RESTORE_LOGGER_NAME = "SoAI.app.backup.restore"


def build_storage_services(
    *,
    edition: Edition,
    config: ConfigProtocol,
    files: FilesProtocol,
    file_explorer: FileExplorerFoundation,
    runtime_state: RuntimeStateStoreProtocol,
    event_bus: EventBusProtocol,
    domain_event_delivery: DurableEventDeliveryProtocol,
    cancellation_coordinator: CancellationCoordinatorProtocol,
    cancellation_history: CancellationHistoryProtocol,
    cancellation_event_bus: CancellationEventBusProtocol,
    token_collection: TokenCollectionProtocol,
    cancellation_binder: TaskCancellationBinderProtocol,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
    task_registry: TaskRegistryProtocol,
    database_core: DatabaseCoreProtocol,
    database_notifications: DatabaseNotificationsProtocol,
    database_files: DatabaseFilesProtocol,
    database_operation_status: DatabaseOperationStatusProtocol,
    orchestrator_control: OrchestratorControlProtocol,
    config_manager: ConfigManagerProtocol,
    storage_manager: StorageManagerProtocol,
    lifecycle_coordinator: LifecycleCoordinatorProtocol,
    media_parsing: MediaParsingServices,
    process_exit_deadline: ProcessExitDeadline,
    logs_export_pool: BoundedBlockingPool,
    file_content_pool: BoundedBlockingPool,
) -> StorageServices:
    _ = domain_event_delivery
    image_storage_paths = file_explorer.paths
    mutation_locks = file_explorer.locks
    image_input_files = file_explorer.inputs
    storage_root = resolve_managed_files_storage_root(config, files)
    perform_startup_cleanup, reconciliation_concurrency, directory_scan_timeout = (
        resolve_file_manager_settings(config)
    )
    file_manager = FileManager(
        FileManagerDependencies(
            protected_paths=file_explorer.core.protected_paths,
            config=config,
            database_files=database_files,
            database_operation_status=database_operation_status,
            storage_manager=storage_manager,
            event_bus=event_bus,
            shutdown_event=runtime_state.shutdown_event,
            storage_root=storage_root,
            perform_startup_cleanup=perform_startup_cleanup,
            reconciliation_concurrency=reconciliation_concurrency,
            file_content_pool=file_content_pool,
            directory_scan_timeout_seconds=directory_scan_timeout,
            cancellation_coordinator=cancellation_coordinator,
            cancellation_history=cancellation_history,
            cancellation_event_bus=cancellation_event_bus,
            token_collection=token_collection,
            cancellation_binder=cancellation_binder,
            task_registry=task_registry,
        ),
    )
    lifecycle_coordinator.register_actor(file_manager)
    backup_service = ApplicationBackupService(
        ApplicationBackupServiceDependencies(
            edition=edition,
            config=config,
            files=files,
            event_bus=event_bus,
            task_registry=task_registry,
            task_cancellation_binder=cancellation_binder,
            task_finalizer_tracker=finalizer_tracker,
            cancellation_coordinator=cancellation_coordinator,
            database_core=database_core,
            database_notifications=database_notifications,
            orchestrator_control=orchestrator_control,
            config_manager=config_manager,
            storage_manager=storage_manager,
            request_restart=partial(
                require_runtime_restart,
                runtime_state,
                get_logger(BACKUP_RESTORE_LOGGER_NAME),
                config=config,
                process_exit_deadline=process_exit_deadline,
            ),
            startup_ready_event=runtime_state.startup_ready_event,
            logs_export_pool=logs_export_pool,
            image_assets_lease=partial(
                mutation_locks.lock_many, file_explorer.private_storage.protected_paths
            ),
        ),
    )
    lifecycle_coordinator.register_actor(backup_service)
    file_explorer_enabled = config.get_bool("DATA.FILE_EXPLORER.ENABLED")
    file_explorer_core = None
    file_explorer_batch = None
    file_explorer_tasks = None
    file_explorer_search = None
    file_explorer_download = None
    file_explorer_listings = None
    directory_search_pool = None
    if file_explorer_enabled:
        with ExitStack() as pool_rollback:
            directory_search_pool = create_bounded_thread_pool(
                label="file-explorer-search",
                thread_name_prefix="soai-file-search",
                max_workers=2,
                max_in_flight=4,
            )
            pool_rollback.callback(shutdown_bounded_pool_executor, directory_search_pool)
            explorer = build_file_explorer_services(
                core=file_explorer.core,
                mutation_locks=mutation_locks,
                config=config,
                files=files,
                task_registry=task_registry,
                cancellation_binder=cancellation_binder,
                storage_manager=storage_manager,
                directory_search_pool=directory_search_pool,
            )
            pool_rollback.pop_all()
        file_explorer_core = explorer.core
        file_explorer_batch = explorer.batch
        file_explorer_tasks = explorer.tasks
        file_explorer_search = explorer.search
        file_explorer_download = explorer.download
        file_explorer_listings = explorer.listings

    return StorageServices(
        image_storage_paths=image_storage_paths,
        private_storage=file_explorer.private_storage,
        image_input_files=image_input_files,
        image_output_staging=file_explorer.stage_output,
        image_output_publication=file_explorer.publish_output,
        image_receipt_read=file_explorer.read_receipt,
        image_receipt_check=file_explorer.check_receipt,
        image_input_cleanup=file_explorer.cleanup_inputs,
        image_private_cleanup=file_explorer.cleanup_private,
        image_assets_lease=file_explorer.assets_lease,
        image_admission=file_explorer.admission,
        image_workspace=partial(
            prepare_image_workspace, files, image_input_files.create_workspace_scope, mutation_locks
        ),
        image_output_removal=file_explorer.remove_studio_output,
        file_manager=file_manager,
        backup_service=backup_service,
        document_reader=media_parsing.document_reader,
        parser_registry_factory=media_parsing.parser_registry_factory,
        media_parsing=media_parsing,
        file_explorer_core=file_explorer_core,
        file_explorer_batch=file_explorer_batch,
        file_explorer_tasks=file_explorer_tasks,
        file_explorer_search=file_explorer_search,
        file_explorer_download=file_explorer_download,
        file_explorer_listings=file_explorer_listings,
        directory_search_pool=directory_search_pool,
    )
