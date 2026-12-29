"""SoAI - Owned asynchronous image result dependencies [backend/orchestrator/execution/image_result_dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.protocols import DatabaseOperationStatusProtocol
from core.di.validation import require_dependencies
from core.errors.exceptions import SoAIError
from core.orchestrator.protocols_queue import QueueTrackingViewProtocol
from core.studio.image_artifacts import ImageProducedArtifact
from core.studio.image_execution import ImageExecutionRecord
from core.studio.protocols import (
    ImageAssetsLeaseProtocol,
    ImageInputCleanupProtocol,
    ImageOutputPublicationProtocol,
    ImageOutputStagingProtocol,
    ImagePrivateCleanupProtocol,
    ImageReceiptReadProtocol,
    RestoredImageOriginalProtocol,
)
from core.studio.protocols_execution import ImageExecutionPersistenceProtocol
from core.tasks.protocols import (
    TaskCancellationBinderProtocol,
    TaskFinalizerTrackerProtocol,
    TaskRegistryProtocol,
)
from core.tasks.task import Task
from core.types.json import JSONDict
from orchestrator.execution.internal_protocols import ActiveInferenceRegistryProtocol

__all__ = ("ImageResultDependencies", "ImageResultProgress", "ImageResultSettlement")


@dataclass(frozen=True, slots=True)
class ImageResultDependencies:
    database: ImageExecutionPersistenceProtocol
    operation_status: DatabaseOperationStatusProtocol
    tracking: QueueTrackingViewProtocol
    active_inferences: ActiveInferenceRegistryProtocol
    registry: TaskRegistryProtocol
    stage_output: ImageOutputStagingProtocol
    publish_output: ImageOutputPublicationProtocol
    read_receipt: ImageReceiptReadProtocol
    assets_lease: ImageAssetsLeaseProtocol
    cleanup_inputs: ImageInputCleanupProtocol
    cleanup_private: ImagePrivateCleanupProtocol
    verify_restored_original: RestoredImageOriginalProtocol
    user_workspace_locks: AsyncLockRegistryProtocol[int]
    pool: BoundedBlockingPool
    finalizers: TaskFinalizerTrackerProtocol
    cancellation_binder: TaskCancellationBinderProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageResultDependencies",
            database=self.database,
            operation_status=self.operation_status,
            tracking=self.tracking,
            active_inferences=self.active_inferences,
            registry=self.registry,
            stage_output=self.stage_output,
            publish_output=self.publish_output,
            read_receipt=self.read_receipt,
            assets_lease=self.assets_lease,
            cleanup_inputs=self.cleanup_inputs,
            cleanup_private=self.cleanup_private,
            verify_restored_original=self.verify_restored_original,
            pool=self.pool,
            user_workspace_locks=self.user_workspace_locks,
            finalizers=self.finalizers,
            cancellation_binder=self.cancellation_binder,
        )


@dataclass(slots=True)
class ImageResultProgress:
    task: Task
    execution: ImageExecutionRecord
    tracking_id: str
    write_outcome: DatabaseOperationStatusValue | None = None
    uncheckpointed_output: ImageProducedArtifact | None = None


@dataclass(frozen=True, slots=True)
class ImageResultSettlement:
    task: Task
    public_result: JSONDict | None = None
    failure: SoAIError | None = None
    cancelled: bool = False
    uncheckpointed_output: ImageProducedArtifact | None = None
