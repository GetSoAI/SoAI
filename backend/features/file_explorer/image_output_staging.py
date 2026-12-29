"""SoAI - Files-owned durable staging of inspected image outputs [backend/features/file_explorer/image_output_staging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Generator
from contextlib import AsyncExitStack, contextmanager
from dataclasses import replace
from functools import partial

from core.concurrency.cancellation import CancellationToken, check_cancellation_deadline
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import SoAIError, StateError, ValidationError
from core.files.anchored_directory import open_anchored_workspace
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.content_types import content_type_extension
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE, stage_chunks_to_temp_file
from core.hardware.protocols_storage import StorageManagerProtocol
from core.hardware.reservation_claims import claim_reserved_write
from core.logging.trace import get_logger
from core.media.image_contracts import IMAGE_CONTENT_TYPES
from core.media.image_runtime_result import ImageProducedOutput
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_storage_paths import ImageStoragePaths
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from features.file_explorer.image_capture_journal import ImageCaptureJournal
from features.file_explorer.image_capture_recovery import rollback_staged_image_capture
from features.file_explorer.image_private_storage import (
    ImagePrivateAllocation,
    adopt_image_private_content,
    allocate_image_private_capture,
    build_image_capture_failure,
)

__all__ = ("start_owned_image_output_staging",)

LOGGER_NAME = "SoAI.features.file_explorer.image_output_staging"


def _stage_output(
    output: ImageProducedOutput,
    journal: ImageCaptureJournal,
    receipts: list[FileCommitReceipt],
    storage: StorageManagerProtocol,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> FileCommitReceipt:
    allocation = journal.allocation
    extension = content_type_extension(output.content_type)
    if output.content_type not in IMAGE_CONTENT_TYPES or extension is None:
        raise ValidationError("Image output requires a validated image content type.")
    if not output.image_bytes:
        raise ValidationError("Image output requires nonempty content.")
    with (
        storage.reserve_disk_space(
            path=allocation.staging_directory,
            required_bytes=len(output.image_bytes),
            operation="file_explorer.image_output_staging",
        ) as reservation,
        open_anchored_workspace(
            allocation.staging_directory, deadline=deadline, cancellation=cancellation
        ) as authority,
    ):
        if authority.identity != allocation.directory_identity:
            raise StateError("Owned image output directory identity changed.")

        @contextmanager
        def reserve_chunk(size_bytes: int) -> Generator[None]:
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="image_output.staging"
            )
            with claim_reserved_write(reservation, size_bytes=size_bytes):
                yield

        stage_chunks_to_temp_file(
            (
                memoryview(output.image_bytes)[offset : offset + STAGED_TRANSFER_CHUNK_SIZE]
                for offset in range(0, len(output.image_bytes), STAGED_TRANSFER_CHUNK_SIZE)
            ),
            temp_dir=allocation.staging_directory,
            suffix=f".{extension}",
            max_bytes=len(output.image_bytes),
            expected_size=len(output.image_bytes),
            expected_sha256=output.sha256_hex,
            on_chunk_write_scope=reserve_chunk,
            durability="directory",
            directory_authority=authority,
            build_content_mismatch_error=FileContentChangedError,
            on_created=partial(journal.record_write, receipts, None),
            on_committed=receipts.append,
        )
    relocated = replace(receipts[0], root_path=allocation.accepted_directory)
    journal.checkpoint(receipts, relocated)
    adopt_image_private_content(allocation, tuple(receipts), deadline, cancellation)
    return relocated


def start_owned_image_output_staging(
    output: ImageProducedOutput,
    *,
    paths: ImageStoragePaths,
    locks: AsyncPathTreeLock,
    storage: StorageManagerProtocol,
    resources: ImageFileOperationResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    owner_observes_result: bool = False,
) -> asyncio.Task[FileCommitReceipt]:
    retained_failure: SoAIError | None = None

    def cancel_staging() -> None:
        cancellation.cancel("Image output staging cancelled.")

    def stage() -> FileCommitReceipt:
        nonlocal retained_failure
        allocation: ImagePrivateAllocation | None = None
        journal: ImageCaptureJournal | None = None
        receipts: list[FileCommitReceipt] = []
        try:
            allocation = allocate_image_private_capture(
                paths, (), deadline, cancellation, "output-"
            )
            journal = ImageCaptureJournal(allocation, {})
            journal.checkpoint(receipts)
            return _stage_output(output, journal, receipts, storage, deadline, cancellation)
        except (SoAIError, OSError) as exception:
            if journal is not None:
                try:
                    rollback_staged_image_capture(
                        journal,
                        receipts,
                        deadline_after(LOCAL_IO_TIMEOUT_SEC),
                        CancellationToken(
                            cancellation.cancellation_id, owner="image-output-rollback"
                        ),
                    )
                except (SoAIError, OSError) as cleanup_failure:
                    paths.defer_capture_recovery(journal.name)
                    exception.add_note(
                        f"Private output cleanup remains unresolved: {type(cleanup_failure).__name__}"
                    )
                else:
                    allocation = None
            failure = build_image_capture_failure(
                exception,
                allocation,
                phase="output",
                cleanup_verified=journal is not None and allocation is None,
            )
            retained_failure = failure
            if failure is exception:
                raise
            raise failure from exception

    async def settle() -> FileCommitReceipt:
        cancelled_receipt: FileCommitReceipt | None = None

        def retain_receipt(value: FileCommitReceipt) -> None:
            nonlocal cancelled_receipt
            cancelled_receipt = value

        async with AsyncExitStack() as authority:
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                await authority.enter_async_context(locks.lock_many(paths.protected_paths))
            try:
                return await run_joined_thread_call(
                    stage,
                    task_name="image-output-staging",
                    pool=resources.pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    on_cancel=cancel_staging,
                    cancelled_result_cleanup=retain_receipt,
                )
            except asyncio.CancelledError as cancellation_error:
                if cancelled_receipt is not None:
                    return cancelled_receipt
                if retained_failure is not None:
                    raise retained_failure from cancellation_error
                raise

    async def report_failure() -> FileCommitReceipt:
        try:
            return await settle()
        except (SoAIError, OSError) as exception:
            failure = build_image_capture_failure(exception, None, phase="output")
            if failure is exception:
                raise
            raise failure from exception

    return spawn_tracked_task(
        report_failure(),
        name="owned-image-output-staging",
        logger=get_logger(LOGGER_NAME),
        cancellation_binder=resources.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-output-staging"),
        owner="owned-image-output-staging",
        finalizer_tracker=resources.finalizers,
        owner_observes_result=owner_observes_result,
    )
