"""SoAI - Shared image execution resources for application composition [backend/app/composition/image_execution_resources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from app.composition.storage_file_explorer_composition import FileExplorerFoundation
from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.database.protocols import DatabaseOperationStatusProtocol
from core.di.validation import require_dependencies
from core.media.vision_preparation_async import VisionPreparationResources
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.protocols import (
    ImageRuntimeContextProtocol,
)
from core.studio.protocols_execution import ImageExecutionPersistenceProtocol

__all__ = ("ImageExecutionResources",)


@dataclass(frozen=True, slots=True)
class ImageExecutionResources:
    database: ImageExecutionPersistenceProtocol
    operation_status: DatabaseOperationStatusProtocol
    files: FileExplorerFoundation
    user_workspace_locks: AsyncLockRegistryProtocol[int]
    pool: BoundedBlockingPool
    runtime_instance: ImageRuntimeContextProtocol
    preflight: ImageAdmissionAllowance
    vision_preparation: VisionPreparationResources

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageExecutionResources",
            database=self.database,
            operation_status=self.operation_status,
            files=self.files,
            pool=self.pool,
            user_workspace_locks=self.user_workspace_locks,
            runtime_instance=self.runtime_instance,
            preflight=self.preflight,
            vision_preparation=self.vision_preparation,
        )
