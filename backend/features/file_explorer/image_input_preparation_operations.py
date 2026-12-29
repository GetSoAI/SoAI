"""SoAI - Owned execution-copy replacement from verified private originals [backend/features/file_explorer/image_input_preparation_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable
from functools import partial

from core.concurrency.cancellation import CancellationToken, TaskCancelledError
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import SoAIError, StateError
from core.files.commit_receipt import FileCommitReceipt
from core.files.file_identity import FileIdentity
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.hardware.protocols_storage import StorageManagerProtocol
from core.logging.trace import get_logger
from core.media.image_input_snapshot import ImageInputSnapshot
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.image_capture import ImageInputPreparationResult
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.input_assets import ImageTaskAssets
from core.studio.resource_budget import ImageCapturePolicy
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from features.file_explorer.image_capture_journal import (
    ImageCaptureJournal,
    open_relocated_capture,
)
from features.file_explorer.image_capture_recovery import discard_relocated_writes
from features.file_explorer.image_input_capture import ImageStagedOriginal
from features.file_explorer.image_input_release import (
    discard_prepared_image_copies,
    release_image_execution_copies,
)
from features.file_explorer.image_input_storage import prepare_owned_image_inputs

__all__ = ("prepare_private_image_inputs", "start_owned_image_preparation")

LOGGER_NAME = "SoAI.features.file_explorer.image_input_preparation_operations"


async def prepare_private_image_inputs(
    policy: ImageCapturePolicy,
    staged: tuple[ImageStagedOriginal, ...],
    attempt: list[FileCommitReceipt],
    *,
    locks: AsyncPathTreeLock,
    locations: tuple[str, ...],
    storage: StorageManagerProtocol,
    resources: ImageFileOperationResources,
    decode_allowance: ImageAdmissionAllowance,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    on_cancel: Callable[[], None],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None = None,
) -> tuple[ImageInputSnapshot, ...]:
    async with locks.lock_many_before(locations, deadline):
        return await prepare_owned_image_inputs(
            policy,
            staged,
            deadline,
            cancellation,
            storage,
            attempt,
            on_created,
            checkpoint,
            resources=resources,
            decode_allowance=decode_allowance,
            on_cancel=on_cancel,
        )


def start_owned_image_preparation(
    assets: ImageTaskAssets,
    policy: ImageCapturePolicy,
    *,
    paths: ImageStoragePaths,
    locks: AsyncPathTreeLock,
    storage: StorageManagerProtocol,
    resources: ImageFileOperationResources,
    decode_allowance: ImageAdmissionAllowance,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    owner_observes_result: bool = False,
) -> asyncio.Task[ImageInputPreparationResult]:
    def cancel_preparation() -> None:
        cancellation.cancel("Image input preparation cancelled.")

    async def prepare() -> ImageInputPreparationResult:
        if not assets.inputs:
            return ImageInputPreparationResult(assets)
        directories = {snapshot.original.root_path for snapshot in assets.inputs}
        if assets.released_originals or len(directories) != 1:
            raise StateError("Input preparation requires one complete set of private originals.")
        directory = directories.pop()
        staged = tuple(
            ImageStagedOriginal(
                snapshot.role, snapshot.index, snapshot.source_identity, snapshot.original
            )
            for snapshot in assets.inputs
        )
        attempt: list[FileCommitReceipt] = []
        recovery: ImageCaptureJournal | None = None
        released_assets = assets

        def require_replacement_recovery() -> ImageCaptureJournal:
            current_recovery = open_relocated_capture(
                paths, directory, staged[0].original.root_identity
            )
            if current_recovery is None:
                raise StateError("Replacement image inputs require their capture recovery record.")
            discard_relocated_writes(current_recovery, deadline, cancellation)
            return current_recovery

        try:
            cancellation.raise_if_cancelled()
            async with locks.lock_many_before((directory,), deadline):
                recovery = await run_joined_thread_call(
                    require_replacement_recovery,
                    task_name="verify-image-replacement-recovery",
                    pool=resources.pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    on_cancel=cancel_preparation,
                )
            released = await release_image_execution_copies(
                assets,
                paths=paths,
                locks=locks,
                pool=resources.pool,
                deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                cancellation=CancellationToken(
                    cancellation.cancellation_id, owner="image-copy-replacement"
                ),
            )
            released_assets = released.assets
            if released.failure is not None:
                return ImageInputPreparationResult(released_assets, released.failure)
            async with locks.lock_many_before((directory,), deadline):
                prepared = ImageTaskAssets(
                    await prepare_owned_image_inputs(
                        policy,
                        staged,
                        deadline,
                        cancellation,
                        storage,
                        attempt,
                        partial(recovery.record_write, [], assets),
                        resources=resources,
                        decode_allowance=decode_allowance,
                        on_cancel=cancel_preparation,
                    )
                )
                await run_joined_thread_call(
                    recovery.checkpoint_relocation,
                    prepared,
                    task_name="checkpoint-image-replacement",
                    pool=resources.pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    on_cancel=cancel_preparation,
                )
        except (SoAIError, OSError, asyncio.CancelledError) as exception:
            failure = (
                exception
                if isinstance(exception, SoAIError)
                else (
                    TaskCancelledError(
                        cancellation.cancellation_id, cancellation.cancellation_reason
                    )
                    if isinstance(exception, asyncio.CancelledError)
                    else build_filesystem_operation_error(exception)
                )
            )
            try:
                await discard_prepared_image_copies(
                    tuple(attempt),
                    directory=directory,
                    directory_identity=staged[0].original.root_identity,
                    pending=recovery.pending_writes(attempt) if recovery is not None else {},
                    locks=locks,
                    locations=(directory,),
                    pool=resources.pool,
                    cancellation_id=cancellation.cancellation_id,
                )
            except SoAIError as cleanup_failure:
                return ImageInputPreparationResult(released_assets, cleanup_failure)
            return ImageInputPreparationResult(released_assets, failure)
        return ImageInputPreparationResult(prepared)

    return spawn_tracked_task(
        prepare(),
        name="owned-image-input-preparation",
        logger=get_logger(LOGGER_NAME),
        cancellation_binder=resources.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-input-preparation"),
        owner="owned-image-input-preparation",
        finalizer_tracker=resources.finalizers,
        owner_observes_result=owner_observes_result,
    )
