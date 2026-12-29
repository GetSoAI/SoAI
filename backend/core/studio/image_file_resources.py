"""SoAI - Studio image file resources and prepared workspace [backend/core/studio/image_file_resources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.files.protocols_explorer import FileSystemRootScopeProtocol
    from core.studio.workspace_binding import ImageWorkspaceBinding
    from core.tasks.protocols import TaskCancellationBinderProtocol, TaskFinalizerTrackerProtocol

__all__ = (
    "ImageFileOperationResources",
    "ImagePreparedWorkspace",
)


@dataclass(frozen=True, slots=True)
class ImageFileOperationResources:
    pool: BoundedBlockingPool
    finalizers: TaskFinalizerTrackerProtocol
    cancellation_binder: TaskCancellationBinderProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageFileOperationResources",
            pool=self.pool,
            finalizers=self.finalizers,
            cancellation_binder=self.cancellation_binder,
        )


@dataclass(frozen=True, slots=True)
class ImagePreparedWorkspace:
    scope: FileSystemRootScopeProtocol
    binding: ImageWorkspaceBinding
