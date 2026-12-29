"""SoAI - Private image input capture and preparation authority [backend/features/file_explorer/image_input_files.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import ValidationError
from core.files.protocols_explorer import FileSystemRootScopeProtocol
from core.hardware.protocols_storage import StorageManagerProtocol
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.image_capture import (
    ImageCaptureOutcome,
    ImageInputCaptureRequest,
    ImageInputPreparationResult,
)
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.input_assets import ImageTaskAssets
from core.studio.resource_budget import ImageCapturePolicy
from features.file_explorer.image_capture_journal import image_capture_record_name
from features.file_explorer.image_capture_recovery import retire_settled_capture
from features.file_explorer.image_input_operations import start_owned_image_capture
from features.file_explorer.image_input_preparation_operations import (
    start_owned_image_preparation,
)
from features.file_explorer.manager import FileExplorerManager

__all__ = ("ImageInputFiles",)


class ImageInputFiles:
    __slots__ = ("_decode_allowance", "_locks", "_manager", "_paths", "_storage")

    def __init__(
        self,
        manager: FileExplorerManager,
        paths: ImageStoragePaths,
        locks: AsyncPathTreeLock,
        storage: StorageManagerProtocol,
        decode_allowance: ImageAdmissionAllowance,
    ) -> None:
        if not set(paths.protected_paths).issubset(manager.protected_paths):
            raise ValidationError("Image inputs require the manager's private storage authority.")
        self._manager = manager
        self._paths = paths
        self._locks = locks
        self._storage = storage
        self._decode_allowance = decode_allowance

    def create_workspace_scope(self, workspace_path: str) -> FileSystemRootScopeProtocol:
        return self._manager.create_workspace_scope(workspace_path)

    async def acknowledge_image_capture(
        self, assets: ImageTaskAssets, *, pool: BoundedBlockingPool, deadline: MonotonicDeadline
    ) -> None:
        await retire_settled_capture(
            self._paths, assets, pool=pool, deadline=deadline, locks=self._locks
        )

    def defer_image_capture_recovery(self, assets: ImageTaskAssets) -> None:
        for receipt in assets.owned_receipts:
            if os.path.dirname(receipt.root_path) == self._paths.accepted:
                self._paths.defer_capture_recovery(image_capture_record_name(receipt.root_path))

    def start_image_input_capture(
        self,
        request: ImageInputCaptureRequest,
        *,
        paths: ImageStoragePaths,
        resources: ImageFileOperationResources,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        owner_observes_result: bool = False,
    ) -> asyncio.Task[ImageCaptureOutcome]:
        self._require_private_storage(paths)
        return start_owned_image_capture(
            request,
            paths=self._paths,
            locks=self._locks,
            storage=self._storage,
            resources=resources,
            decode_allowance=self._decode_allowance,
            deadline=deadline,
            cancellation=cancellation,
            owner_observes_result=owner_observes_result,
        )

    def start_image_input_preparation(
        self,
        assets: ImageTaskAssets,
        policy: ImageCapturePolicy,
        *,
        paths: ImageStoragePaths,
        resources: ImageFileOperationResources,
        deadline: MonotonicDeadline,
        cancellation: CancellationTokenProtocol,
        owner_observes_result: bool = False,
    ) -> asyncio.Task[ImageInputPreparationResult]:
        self._require_private_storage(paths)
        return start_owned_image_preparation(
            assets,
            policy,
            paths=self._paths,
            locks=self._locks,
            storage=self._storage,
            resources=resources,
            decode_allowance=self._decode_allowance,
            deadline=deadline,
            cancellation=cancellation,
            owner_observes_result=owner_observes_result,
        )

    def _require_private_storage(self, paths: ImageStoragePaths) -> None:
        if paths != self._paths:
            raise ValidationError("Image inputs require the configured private storage authority.")
