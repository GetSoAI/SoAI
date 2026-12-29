"""SoAI - File explorer service composition for application storage assembly [backend/app/composition/storage_file_explorer_composition.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from app.internal_protocols import LifecycleCoordinatorProtocol
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.config.protocols import ConfigProtocol
from core.di.validation import require_dependencies
from core.events.protocols import EventBusProtocol
from core.files.conversion_publication import resolve_conversion_storage_root
from core.files.private_storage import PrivateStorage, people_storage_root
from core.files.storage_root_resolution import resolve_managed_files_storage_root
from core.hardware.protocols_storage import StorageManagerProtocol
from core.logging.trace import get_logger
from core.plugins.protocols_instance import FilesProtocol
from core.studio.admission_allowance import (
    RETAINED_IMAGE_ADMISSION_CAPACITY,
    ImageAdmissionAllowance,
)
from core.studio.image_storage_paths import ImageStoragePaths, resolve_image_storage_paths
from core.studio.protocols import (
    ImageAssetsLeaseProtocol,
    ImageInputCleanupProtocol,
    ImageInputFilesProtocol,
    ImageOutputPublicationProtocol,
    ImageOutputStagingProtocol,
    ImagePrivateCleanupProtocol,
    ImageReceiptCheckProtocol,
    ImageReceiptReadProtocol,
    RestoredImageOriginalProtocol,
)
from core.studio.protocols_storage import (
    StudioWorkspaceRemovalProtocol,
)
from core.tasks.protocols import TaskCancellationBinderProtocol, TaskRegistryProtocol
from core.timing.monotonic import monotonic_ms
from features.file_explorer.batch_service import FileExplorerBatchService
from features.file_explorer.dependencies import (
    FileExplorerBatchServiceDependencies,
    FileExplorerDeleteBatchWorkerDependencies,
    FileExplorerHashWorkerDependencies,
    FileExplorerManagerDependencies,
    FileExplorerTaskLauncherDependencies,
    FileExplorerTransferBatchWorkerDependencies,
)
from features.file_explorer.directory_listing_builder import DirectoryListingBuilder
from features.file_explorer.directory_listing_dependencies import (
    DirectoryListingBuilderDependencies,
    DirectoryListingManagerDependencies,
    DirectoryListingRegistryDependencies,
)
from features.file_explorer.directory_listing_manager import DirectoryListingManager
from features.file_explorer.directory_listing_registry import DirectoryListingRegistry
from features.file_explorer.download_service import (
    FileExplorerDownloadService,
    FileExplorerDownloadServiceDependencies,
)
from features.file_explorer.image_input_files import ImageInputFiles
from features.file_explorer.image_input_release import release_image_inputs
from features.file_explorer.image_original_recovery import verify_restored_image_original
from features.file_explorer.image_output_publication import start_owned_image_publication
from features.file_explorer.image_output_staging import start_owned_image_output_staging
from features.file_explorer.image_private_release import release_private_image_content
from features.file_explorer.image_receipt_reads import (
    start_verified_image_receipt_check,
    start_verified_image_receipt_read,
)
from features.file_explorer.manager import FileExplorerManager
from features.file_explorer.search_dependencies import (
    FileExplorerSearchServiceDependencies,
)
from features.file_explorer.search_service import FileExplorerSearchService
from features.file_explorer.secure_ops.secure_file_ops import SecureFileOps
from features.file_explorer.studio_output_removal import remove_studio_output
from features.file_explorer.task_launcher import FileExplorerTaskLauncher
from features.file_explorer.task_worker.delete_batch_worker import (
    FileExplorerDeleteBatchWorker,
)
from features.file_explorer.task_worker.hash_worker import FileExplorerHashWorker
from features.file_explorer.task_worker.transfer_batch_worker import (
    FileExplorerTransferBatchWorker,
)

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool

__all__ = (
    "FileExplorerServices",
    "FileExplorerFoundation",
    "build_file_explorer_core",
    "build_file_explorer_services",
)

LOGGER_NAME = "SoAI.app.composition.storage_file_explorer_composition"


@dataclass(frozen=True, slots=True)
class FileExplorerFoundation:
    core: FileExplorerManager
    inputs: ImageInputFilesProtocol
    paths: ImageStoragePaths
    private_storage: PrivateStorage
    locks: AsyncPathTreeLock
    stage_output: ImageOutputStagingProtocol
    publish_output: ImageOutputPublicationProtocol
    read_receipt: ImageReceiptReadProtocol
    check_receipt: ImageReceiptCheckProtocol
    assets_lease: ImageAssetsLeaseProtocol
    admission: ImageAdmissionAllowance
    cleanup_inputs: ImageInputCleanupProtocol
    cleanup_private: ImagePrivateCleanupProtocol
    verify_restored_original: RestoredImageOriginalProtocol
    remove_studio_output: StudioWorkspaceRemovalProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="FileExplorerFoundation",
            core=self.core,
            inputs=self.inputs,
            paths=self.paths,
            private_storage=self.private_storage,
            locks=self.locks,
            stage_output=self.stage_output,
            publish_output=self.publish_output,
            read_receipt=self.read_receipt,
            check_receipt=self.check_receipt,
            assets_lease=self.assets_lease,
            admission=self.admission,
            cleanup_inputs=self.cleanup_inputs,
            cleanup_private=self.cleanup_private,
            verify_restored_original=self.verify_restored_original,
            remove_studio_output=self.remove_studio_output,
        )


class FileExplorerServices:
    def __init__(
        self,
        *,
        core: FileExplorerManager,
        batch: FileExplorerBatchService,
        tasks: FileExplorerTaskLauncher,
        search: FileExplorerSearchService,
        download: FileExplorerDownloadService,
        listings: DirectoryListingManager,
    ) -> None:
        self.core = core
        self.batch = batch
        self.tasks = tasks
        self.search = search
        self.download = download
        self.listings = listings


def build_file_explorer_core(
    *,
    config: ConfigProtocol,
    files: FilesProtocol,
    event_bus: EventBusProtocol,
    storage_manager: StorageManagerProtocol,
    lifecycle_coordinator: LifecycleCoordinatorProtocol,
    file_content_pool: BoundedBlockingPool,
) -> FileExplorerFoundation:
    image_storage_paths = resolve_image_storage_paths(files)
    mutation_locks = AsyncPathTreeLock()
    allow_symlinks = config.get_bool("DATA.FILE_EXPLORER.ALLOW_SYMLINKS")
    people_root = people_storage_root(resolve_managed_files_storage_root(config, files))
    protected_paths = (
        *image_storage_paths.protected_paths,
        resolve_conversion_storage_root(files),
        people_root,
    )
    secure_ops = SecureFileOps(allow_symlinks=allow_symlinks)
    core = FileExplorerManager(
        FileExplorerManagerDependencies(
            protected_paths=protected_paths,
            allow_symlinks=allow_symlinks,
            config=config,
            files=files,
            event_bus=event_bus,
            storage_manager=storage_manager,
            secure_ops=secure_ops,
            mutation_locks=mutation_locks,
            file_content_pool=file_content_pool,
        ),
    )
    lifecycle_coordinator.register_actor(core)
    return FileExplorerFoundation(
        core,
        ImageInputFiles(
            core, image_storage_paths, mutation_locks, storage_manager, ImageAdmissionAllowance(1)
        ),
        image_storage_paths,
        PrivateStorage(people_root, protected_paths, mutation_locks, file_content_pool),
        mutation_locks,
        stage_output=partial(
            start_owned_image_output_staging,
            paths=image_storage_paths,
            locks=mutation_locks,
            storage=storage_manager,
        ),
        publish_output=partial(start_owned_image_publication, files=core),
        read_receipt=partial(start_verified_image_receipt_read, locks=mutation_locks),
        check_receipt=partial(start_verified_image_receipt_check, locks=mutation_locks),
        assets_lease=partial(mutation_locks.lock_many, image_storage_paths.protected_paths),
        admission=ImageAdmissionAllowance(RETAINED_IMAGE_ADMISSION_CAPACITY),
        cleanup_inputs=partial(
            release_image_inputs, paths=image_storage_paths, locks=mutation_locks
        ),
        verify_restored_original=partial(verify_restored_image_original, paths=image_storage_paths),
        cleanup_private=partial(
            release_private_image_content, paths=image_storage_paths, locks=mutation_locks
        ),
        remove_studio_output=partial(
            remove_studio_output, paths=image_storage_paths, locks=mutation_locks
        ),
    )


def build_file_explorer_services(
    *,
    core: FileExplorerManager,
    mutation_locks: AsyncPathTreeLock,
    config: ConfigProtocol,
    files: FilesProtocol,
    task_registry: TaskRegistryProtocol,
    cancellation_binder: TaskCancellationBinderProtocol,
    storage_manager: StorageManagerProtocol,
    directory_search_pool: BoundedBlockingPool,
) -> FileExplorerServices:
    logger = get_logger(LOGGER_NAME)
    core.initialize(directory_search_pool=directory_search_pool)
    hash_worker = FileExplorerHashWorker(
        FileExplorerHashWorkerDependencies(
            pool=directory_search_pool,
            task_registry=task_registry,
            core=core,
        ),
    )
    delete_batch_worker = FileExplorerDeleteBatchWorker(
        FileExplorerDeleteBatchWorkerDependencies(
            task_registry=task_registry,
            core=core,
        ),
    )
    transfer_batch_worker = FileExplorerTransferBatchWorker(
        FileExplorerTransferBatchWorkerDependencies(
            pool=directory_search_pool,
            task_registry=task_registry,
            core=core,
        ),
    )
    batch = FileExplorerBatchService(
        FileExplorerBatchServiceDependencies(
            pool=directory_search_pool,
            core=core,
        ),
    )
    tasks = FileExplorerTaskLauncher(
        FileExplorerTaskLauncherDependencies(
            cancellation_binder=cancellation_binder,
            task_registry=task_registry,
            hash_worker=hash_worker,
            delete_batch_worker=delete_batch_worker,
            transfer_batch_worker=transfer_batch_worker,
        ),
    )
    listing_registry = DirectoryListingRegistry(
        DirectoryListingRegistryDependencies(monotonic_clock=monotonic_ms),
    )
    listing_builder = DirectoryListingBuilder(
        DirectoryListingBuilderDependencies(
            pool=directory_search_pool,
            protected_paths=core.protected_paths,
            config=config,
            files=files,
            mutation_locks=mutation_locks,
            registry=listing_registry,
            task_registry=task_registry,
        ),
    )
    listing_builder.initialize()
    listings = DirectoryListingManager(
        DirectoryListingManagerDependencies(
            builder=listing_builder,
            cancellation_binder=cancellation_binder,
            registry=listing_registry,
            task_registry=task_registry,
        ),
    )
    search = FileExplorerSearchService(
        FileExplorerSearchServiceDependencies(
            config=config,
            search_pool=directory_search_pool,
        ),
    )
    search.initialize()
    download = FileExplorerDownloadService(
        FileExplorerDownloadServiceDependencies(
            pool=directory_search_pool,
            config=config,
            files=files,
            storage_manager=storage_manager,
            mutation_locks=mutation_locks,
        ),
    )
    download.initialize()
    logger.debug(
        "FileExplorerManager, BatchService, TaskLauncher, SearchService, DownloadService initialized.",
    )
    return FileExplorerServices(
        core=core,
        batch=batch,
        tasks=tasks,
        search=search,
        download=download,
        listings=listings,
    )
