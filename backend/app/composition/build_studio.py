"""SoAI - Studio submission application composition [backend/app/composition/build_studio.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from typing import TYPE_CHECKING

from app.types_services_runtime import StorageServices
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.lock_registry import TTLAsyncLockRegistry, TTLAsyncLockRegistryDependencies
from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.config.protocols import ConfigProtocol
from core.database.protocols import DatabaseOperationStatusProtocol, DatabaseReaderProtocol
from core.studio.orchestration_dependencies import StudioImageOrchestrationDependencies
from core.studio.protocols import (
    ImageRuntimeContextProtocol,
    StudioAccountImageSettlement,
)
from core.studio.protocols_storage import (
    StudioAdmissionPersistenceProtocol,
    StudioCatalogPersistenceProtocol,
    StudioImageArtifactPersistenceProtocol,
    StudioSubmissionTasksProtocol,
)
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.protocols import (
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
    TaskRegistryProtocol,
)
from core.types.json import JSONDict, JSONValue
from database.repositories.tasks.account_access import read_human_account_policy
from features.file_explorer.event_publishing import try_publish_filesystem_event
from features.studio.account_lifecycle import (
    StudioAccountLifecycle,
    StudioAccountLifecycleDependencies,
)
from features.studio.artifacts import StudioArtifactService
from features.studio.creation_deletion import (
    StudioCreationDeletion,
    StudioCreationDeletionDependencies,
)
from features.studio.dependencies import (
    StudioArtifactServiceDependencies,
    StudioInputDependencies,
    StudioSubmissionServiceDependencies,
)
from features.studio.follow_up_upscales import (
    StudioFollowUpUpscales,
    StudioFollowUpUpscalesDependencies,
)
from features.studio.submission import StudioSubmissionService

if TYPE_CHECKING:
    from app.types_services_database import DatabaseServices
    from app.types_services_foundation import InfrastructureServices, TaskServices
    from core.tasks.task import Task

__all__ = (
    "build_studio_submission_service",
    "build_studio_artifact_service",
    "start_studio_lifecycle",
)


def build_studio_submission_service(
    *,
    config: ConfigProtocol,
    runtime_instance: ImageRuntimeContextProtocol,
    user_workspace_locks: AsyncLockRegistryProtocol[int],
    account_reader: DatabaseReaderProtocol,
    tasks: StudioSubmissionTasksProtocol,
    catalog: StudioCatalogPersistenceProtocol,
    admissions: StudioAdmissionPersistenceProtocol,
    operation_status: DatabaseOperationStatusProtocol,
    orchestration: StudioImageOrchestrationDependencies,
    storage: StorageServices,
    pool: BoundedBlockingPool,
    cancellation_binder: TaskCancellationBinderProtocol,
    finalizers: TaskFinalizerTrackerProtocol,
) -> StudioSubmissionService:
    async def read_account_policy(user_id: int) -> tuple[JSONDict | None, JSONValue]:
        return await account_reader.execute_read(read_human_account_policy, user_id)

    return StudioSubmissionService(
        StudioSubmissionServiceDependencies(
            config=config,
            account_policy=read_account_policy,
            tasks=tasks,
            catalog=catalog,
            admissions=admissions,
            operation_status=operation_status,
            orchestration=orchestration,
            files=StudioInputDependencies(
                storage.image_input_files,
                storage.image_workspace,
                storage.image_input_cleanup,
                storage.image_assets_lease,
                storage.image_storage_paths,
                pool,
                storage.image_admission,
            ),
            runtime_instance=runtime_instance,
            user_workspace_locks=user_workspace_locks,
            cancellation_binder=cancellation_binder,
            finalizers=finalizers,
        )
    )


def build_studio_artifact_service(
    *,
    registry: TaskRegistryProtocol,
    database: StudioImageArtifactPersistenceProtocol,
    operation_status: DatabaseOperationStatusProtocol,
    storage: StorageServices,
    settle_private_resources: Callable[[Task], Awaitable[None]],
    pool: BoundedBlockingPool,
    finalizers: TaskFinalizerTrackerProtocol,
    cancellation_binder: TaskCancellationBinderProtocol,
) -> StudioArtifactService:
    return StudioArtifactService(
        StudioArtifactServiceDependencies(
            registry=registry,
            database=database,
            operation_status=operation_status,
            workspace=storage.image_workspace,
            read_receipt=storage.image_receipt_read,
            check_receipt=storage.image_receipt_check,
            settle_private_resources=settle_private_resources,
            read_locks=TTLAsyncLockRegistry(TTLAsyncLockRegistryDependencies()),
            pool=pool,
            finalizers=finalizers,
            cancellation_binder=cancellation_binder,
        )
    )


async def start_studio_lifecycle(
    *,
    databases: DatabaseServices,
    tasks: TaskServices,
    infrastructure: InfrastructureServices,
    storage: StorageServices,
    settle_private_resources: StudioAccountImageSettlement,
    pool: BoundedBlockingPool,
    studio_submission: StudioSubmissionService,
) -> StudioCreationDeletion:
    studio_deletion = StudioCreationDeletion(
        StudioCreationDeletionDependencies(
            deletions=databases.studio_deletions,
            registry=tasks.task_registry,
            durable_delivery=infrastructure.domain_event_delivery,
            settle_private_resources=settle_private_resources,
            remove_output=storage.image_output_removal,
            announce_removal=partial(try_publish_filesystem_event, infrastructure.event_bus),
            pool=pool,
        )
    )
    await studio_deletion.start()
    studio_accounts = StudioAccountLifecycle(
        StudioAccountLifecycleDependencies(
            tasks=databases.studio_workflow,
            registry=tasks.task_registry,
            durable_delivery=infrastructure.domain_event_delivery,
            settle_private_resources=settle_private_resources,
            settle_deletion_evidence=studio_deletion.settle_account_evidence,
        )
    )
    await studio_accounts.start()
    await StudioFollowUpUpscales(
        StudioFollowUpUpscalesDependencies(
            tasks=databases.studio_workflow,
            submission=studio_submission,
            durable_delivery=infrastructure.domain_event_delivery,
            admission=storage.image_admission,
            cancellation_binder=tasks.cancellation.binder,
            finalizers=tasks.cancellation.finalizer_tracker,
        )
    ).start()
    _ = spawn_tracked_task(
        databases.studio_workflow.enqueue_orphaned_studio_cleanup(),
        name="studio-account-orphan-discovery",
        owner="studio-account-orphan-discovery",
        cancellation_id=create_system_cancellation_id("studio-account-orphan-discovery"),
        cancellation_binder=tasks.cancellation.binder,
        finalizer_tracker=tasks.cancellation.finalizer_tracker,
    )
    return studio_deletion
