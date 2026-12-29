"""SoAI - Validated Studio submission dependencies [backend/features/studio/dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.config.protocols import ConfigProtocol
from core.database.protocols import DatabaseOperationStatusProtocol
from core.di.validation import require_dependencies
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.orchestration_dependencies import StudioImageOrchestrationDependencies
from core.studio.protocols import (
    ImageAssetsLeaseProtocol,
    ImageInputCleanupProtocol,
    ImageInputFilesProtocol,
    ImageReceiptCheckProtocol,
    ImageReceiptReadProtocol,
    ImageRuntimeContextProtocol,
    ImageWorkspacePreparationProtocol,
)
from core.studio.protocols_storage import (
    StudioAdmissionPersistenceProtocol,
    StudioCatalogPersistenceProtocol,
    StudioImageArtifactPersistenceProtocol,
    StudioSubmissionAccountPolicyProtocol,
    StudioSubmissionTasksProtocol,
)
from core.tasks.protocols import (
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
    TaskRegistryProtocol,
)

if TYPE_CHECKING:
    from core.tasks.task import Task

__all__ = (
    "StudioInputDependencies",
    "StudioSubmissionServiceDependencies",
    "StudioArtifactServiceDependencies",
)


@dataclass(frozen=True, slots=True)
class StudioInputDependencies:
    inputs: ImageInputFilesProtocol
    workspace: ImageWorkspacePreparationProtocol
    cleanup: ImageInputCleanupProtocol
    lease: ImageAssetsLeaseProtocol
    paths: ImageStoragePaths
    pool: BoundedBlockingPool
    admission: ImageAdmissionAllowance

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioInputDependencies",
            admission=self.admission,
            inputs=self.inputs,
            workspace=self.workspace,
            cleanup=self.cleanup,
            lease=self.lease,
            paths=self.paths,
            pool=self.pool,
        )


@dataclass(frozen=True, slots=True)
class StudioSubmissionServiceDependencies:
    config: ConfigProtocol
    account_policy: StudioSubmissionAccountPolicyProtocol
    tasks: StudioSubmissionTasksProtocol
    catalog: StudioCatalogPersistenceProtocol
    admissions: StudioAdmissionPersistenceProtocol
    operation_status: DatabaseOperationStatusProtocol
    orchestration: StudioImageOrchestrationDependencies
    files: StudioInputDependencies
    user_workspace_locks: AsyncLockRegistryProtocol[int]
    runtime_instance: ImageRuntimeContextProtocol
    cancellation_binder: TaskCancellationBinderProtocol
    finalizers: TaskFinalizerTrackerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioSubmissionServiceDependencies",
            config=self.config,
            account_policy=self.account_policy,
            tasks=self.tasks,
            catalog=self.catalog,
            admissions=self.admissions,
            operation_status=self.operation_status,
            orchestration=self.orchestration,
            files=self.files,
            runtime_instance=self.runtime_instance,
            user_workspace_locks=self.user_workspace_locks,
            cancellation_binder=self.cancellation_binder,
            finalizers=self.finalizers,
        )


@dataclass(frozen=True, slots=True)
class StudioArtifactServiceDependencies:
    registry: TaskRegistryProtocol
    database: StudioImageArtifactPersistenceProtocol
    operation_status: DatabaseOperationStatusProtocol
    workspace: ImageWorkspacePreparationProtocol
    read_receipt: ImageReceiptReadProtocol
    check_receipt: ImageReceiptCheckProtocol
    settle_private_resources: Callable[[Task], Awaitable[None]]
    pool: BoundedBlockingPool
    finalizers: TaskFinalizerTrackerProtocol
    cancellation_binder: TaskCancellationBinderProtocol
    read_locks: AsyncLockRegistryProtocol[tuple[str, int]]

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioArtifactServiceDependencies",
            read_locks=self.read_locks,
            registry=self.registry,
            database=self.database,
            operation_status=self.operation_status,
            workspace=self.workspace,
            read_receipt=self.read_receipt,
            check_receipt=self.check_receipt,
            settle_private_resources=self.settle_private_resources,
            pool=self.pool,
            finalizers=self.finalizers,
            cancellation_binder=self.cancellation_binder,
        )

    @property
    def file_resources(self) -> ImageFileOperationResources:
        return ImageFileOperationResources(self.pool, self.finalizers, self.cancellation_binder)
