"""SoAI - Retained asynchronous ownership of private image capture [backend/features/file_explorer/image_input_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial

from core.concurrency.cancellation import CancellationToken, TaskCancelledError
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import PayloadTooLargeError, SoAIError, StateError, ValidationError
from core.files.commit_receipt import FileCommitReceipt
from core.files.file_identity import FileIdentity
from core.hardware.protocols_storage import StorageManagerProtocol
from core.logging.trace import get_logger
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.image_capture import ImageCaptureOutcome, ImageInputCaptureRequest
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.input_assets import ImageTaskAssets
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from features.file_explorer.image_capture_journal import (
    ImageCaptureJournal,
    image_capture_record_name,
)
from features.file_explorer.image_capture_recovery import rollback_staged_image_capture
from features.file_explorer.image_input_preparation_operations import (
    prepare_private_image_inputs,
)
from features.file_explorer.image_input_release import discard_prepared_image_copies
from features.file_explorer.image_input_storage import stage_owned_image_originals
from features.file_explorer.image_private_storage import (
    ImagePrivateAllocation,
    adopt_captured_image_inputs,
    allocate_image_private_capture,
    build_image_capture_failure,
)

__all__ = ("start_owned_image_capture",)

LOGGER_NAME = "SoAI.features.file_explorer.image_input_operations"


def start_owned_image_capture(
    request: ImageInputCaptureRequest,
    *,
    paths: ImageStoragePaths,
    locks: AsyncPathTreeLock,
    storage: StorageManagerProtocol,
    resources: ImageFileOperationResources,
    decode_allowance: ImageAdmissionAllowance,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    owner_observes_result: bool = False,
) -> asyncio.Task[ImageCaptureOutcome]:
    retained_allocation: ImagePrivateAllocation | None = None
    owned_receipts: list[FileCommitReceipt] = []
    writes: dict[str, FileIdentity] = {}

    def cancel_capture() -> None:
        cancellation.cancel("Image capture cancelled.")

    async def capture() -> ImageCaptureOutcome:
        nonlocal retained_allocation
        cancellation.raise_if_cancelled()
        if deadline.expired():
            raise TimeoutError("Image capture exceeded its deadline before allocation.")
        if not request.sources:
            return ImageCaptureOutcome(ImageTaskAssets(()), 0)

        def retain_allocation(value: ImagePrivateAllocation) -> None:
            nonlocal retained_allocation
            retained_allocation = value

        async with locks.lock_many_before(paths.protected_paths, deadline):
            allocation = await run_joined_thread_call(
                allocate_image_private_capture,
                paths,
                request.sources,
                deadline,
                cancellation,
                "input-",
                task_name="image-input-allocation",
                pool=resources.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                on_cancel=cancel_capture,
                cancelled_result_cleanup=retain_allocation,
            )
            retained_allocation = allocation
        private = (allocation.staging_directory, allocation.accepted_directory)
        recovery = ImageCaptureJournal(allocation, writes)
        checkpoint = partial(recovery.checkpoint, owned_receipts)
        record_write = partial(recovery.record_write, owned_receipts, None)
        async with locks.lock_many_before([*allocation.source_paths, *private], deadline):
            await run_joined_thread_call(
                checkpoint,
                task_name="image-input-checkpoint",
                pool=resources.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
            staged = await run_joined_thread_call(
                stage_owned_image_originals,
                request,
                allocation,
                deadline,
                cancellation,
                storage,
                owned_receipts,
                record_write,
                checkpoint,
                task_name="image-input-staging",
                pool=resources.pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                on_cancel=cancel_capture,
            )
        rejection: ValidationError | PayloadTooLargeError | None = None
        for index, policy in enumerate(request.policies):
            attempt_start = len(owned_receipts)
            try:
                snapshots = await prepare_private_image_inputs(
                    policy,
                    staged,
                    owned_receipts,
                    locks=locks,
                    locations=tuple(private),
                    storage=storage,
                    resources=resources,
                    decode_allowance=decode_allowance,
                    deadline=deadline,
                    cancellation=cancellation,
                    on_cancel=cancel_capture,
                    on_created=record_write,
                    checkpoint=checkpoint,
                )
            except (ValidationError, PayloadTooLargeError) as failure:
                rejection = rejection or failure
                await discard_prepared_image_copies(
                    tuple(owned_receipts[attempt_start:]),
                    directory=allocation.staging_directory,
                    directory_identity=allocation.directory_identity,
                    pending=recovery.pending_writes(owned_receipts),
                    locks=locks,
                    locations=tuple(private),
                    pool=resources.pool,
                    cancellation_id=cancellation.cancellation_id,
                )
                del owned_receipts[attempt_start:]
                writes.clear()
                continue
            adopted: ImageTaskAssets | None = None

            def retain_adoption(value: ImageTaskAssets) -> None:
                nonlocal adopted
                adopted = value

            try:
                async with locks.lock_many_before(private, deadline):
                    adopted = await run_joined_thread_call(
                        adopt_captured_image_inputs,
                        allocation,
                        snapshots,
                        tuple(owned_receipts),
                        deadline,
                        cancellation,
                        checkpoint,
                        task_name="image-input-adoption",
                        pool=resources.pool,
                        admission_deadline=deadline,
                        retain_resources_until_complete=True,
                        on_cancel=cancel_capture,
                        cancelled_result_cleanup=retain_adoption,
                    )
            except asyncio.CancelledError:
                if adopted is None:
                    raise
            return ImageCaptureOutcome(adopted, index)
        if rejection is None:
            raise StateError("Image capture rejected every policy without a cause.")
        raise rejection

    async def rollback(allocation: ImagePrivateAllocation) -> None:
        cleanup_deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
        recovery = ImageCaptureJournal(allocation, writes)
        async with locks.lock_many_before(
            (allocation.staging_directory, allocation.accepted_directory), cleanup_deadline
        ):
            await run_joined_thread_call(
                rollback_staged_image_capture,
                recovery,
                owned_receipts,
                cleanup_deadline,
                CancellationToken(cancellation.cancellation_id, owner="image-capture-rollback"),
                task_name="image-capture-rollback",
                pool=resources.pool,
                admission_deadline=cleanup_deadline,
                retain_resources_until_complete=True,
            )

    async def settle() -> ImageCaptureOutcome:
        try:
            return await capture()
        except (asyncio.CancelledError, SoAIError, OSError) as exception:
            primary = (
                TaskCancelledError(cancellation.cancellation_id, cancellation.cancellation_reason)
                if isinstance(exception, asyncio.CancelledError) and retained_allocation is not None
                else exception
            )
            if isinstance(primary, asyncio.CancelledError):
                raise
            unresolved = retained_allocation
            if unresolved is not None:
                try:
                    await uncancel_then_cleanup(
                        rollback(unresolved), retain_resources_until_complete=True
                    )
                except (SoAIError, OSError) as cleanup_error:
                    paths.defer_capture_recovery(
                        image_capture_record_name(unresolved.staging_directory)
                    )
                    primary.add_note(
                        f"Private capture cleanup remains unresolved: {type(cleanup_error).__name__}"
                    )
                else:
                    unresolved = None
            failure = build_image_capture_failure(
                primary,
                unresolved,
                cleanup_verified=retained_allocation is not None and unresolved is None,
            )
            if failure is exception:
                raise
            raise failure from exception

    return spawn_tracked_task(
        settle(),
        name="owned-image-input-capture",
        logger=get_logger(LOGGER_NAME),
        cancellation_binder=resources.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-input-capture"),
        owner="owned-image-input-capture",
        finalizer_tracker=resources.finalizers,
        owner_observes_result=owner_observes_result,
    )
