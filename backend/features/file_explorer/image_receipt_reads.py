"""SoAI - Verified immutable image receipt delivery snapshots [backend/features/file_explorer/image_receipt_reads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import (
    NotFoundError,
    ServiceUnavailableError,
    SoAIError,
    SoAITimeoutError,
)
from core.files.anchored_directory import open_anchored_workspace_parent
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import (
    read_verified_descriptor_bytes,
    require_descriptor_content,
)
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.logging.trace import get_logger
from core.studio.image_file_resources import ImageFileOperationResources
from core.tasks.asyncio_task_spawner import spawn_tracked_task

__all__ = ("start_verified_image_receipt_check", "start_verified_image_receipt_read")

LOGGER_NAME = "SoAI.features.file_explorer.image_receipt_reads"


class _ReceiptFileMissingError(FileNotFoundError):
    __slots__ = ()


def _open_verified_receipt[T](
    receipt: FileCommitReceipt,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    allow_matching_content: bool,
    verify: Callable[[int], T],
) -> T:
    with open_anchored_workspace_parent(
        receipt.root_path,
        receipt.destination_path,
        deadline=deadline,
        cancellation=cancellation,
        writable=False,
    ) as (root, parent):
        if not allow_matching_content and root.identity != receipt.root_identity:
            raise FileContentChangedError("The private image directory was replaced.")
        try:
            descriptor = parent.open_file(os.path.basename(receipt.destination_path))
        except FileNotFoundError as exception:
            raise _ReceiptFileMissingError(*exception.args) from exception
        try:
            if (
                not allow_matching_content
                and not receipt.file_identity.matches_descriptor_snapshot(
                    FileIdentity.from_stat(os.fstat(descriptor))
                )
            ):
                raise FileContentChangedError("The private image file was replaced.")
            return verify(descriptor)
        finally:
            close_file_descriptor_stack([descriptor])


def _start_receipt_operation[T](
    receipt: FileCommitReceipt,
    verify: Callable[[int], T],
    *,
    locks: AsyncPathTreeLock,
    resources: ImageFileOperationResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    allow_matching_content: bool,
    owner_observes_result: bool,
    operation_name: str,
) -> asyncio.Task[T]:
    retained_failure: SoAIError | OSError | None = None

    def cancel_operation() -> None:
        cancellation.cancel("Image receipt verification cancelled.")

    def perform_operation() -> T:
        nonlocal retained_failure
        try:
            return _open_verified_receipt(
                receipt, deadline, cancellation, allow_matching_content, verify
            )
        except (SoAIError, OSError) as exception:
            if not isinstance(exception, TaskCancelledError):
                retained_failure = exception
            raise

    async def run() -> T:
        async with locks.lock_many_before((receipt.destination_path,), deadline):
            try:
                return await run_joined_thread_call(
                    perform_operation,
                    task_name=operation_name,
                    pool=resources.pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    on_cancel=cancel_operation,
                )
            except asyncio.CancelledError as cancellation_error:
                if retained_failure is not None:
                    raise retained_failure from cancellation_error
                raise

    async def settle() -> T:
        try:
            return await run()
        except _ReceiptFileMissingError as exception:
            missing_failure = NotFoundError(
                "Recorded image content is no longer available.", cause=exception
            )
            missing_failure.public_message = "The recorded image file is missing. Restore its original bytes or submit a new image operation."
            raise missing_failure from exception
        except FileNotFoundError as exception:
            location_failure = ServiceUnavailableError(
                "The recorded image workspace directory is unavailable.", cause=exception
            )
            location_failure.public_message = "The folder that holds this saved image is unavailable, so the image could not be checked. Restore the folder or its storage, then retry."
            location_failure.public_details = {"reason": "image_location_unavailable"}
            raise location_failure from exception
        except FileContentChangedError as exception:
            exception.public_message = "The saved image no longer matches its recorded bytes. Restore the original file or submit a new image operation."
            raise
        except TimeoutError as exception:
            timeout_failure = SoAITimeoutError(
                "Image verification exceeded its deadline.", cause=exception
            )
            timeout_failure.public_message = "Image verification exceeded its deadline. Retry the read or contact an administrator if storage is unresponsive."
            raise timeout_failure from exception
        except OSError as exception:
            raise build_filesystem_operation_error(exception) from exception

    return spawn_tracked_task(
        settle(),
        name=f"owned-{operation_name}",
        logger=get_logger(LOGGER_NAME),
        cancellation_binder=resources.cancellation_binder,
        cancellation_id=create_system_cancellation_id(f"owned-{operation_name}"),
        owner=f"owned-{operation_name}",
        finalizer_tracker=resources.finalizers,
        owner_observes_result=owner_observes_result,
    )


def start_verified_image_receipt_read(
    receipt: FileCommitReceipt,
    *,
    locks: AsyncPathTreeLock,
    resources: ImageFileOperationResources,
    maximum_bytes: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    allow_matching_content: bool = False,
    owner_observes_result: bool = False,
) -> asyncio.Task[bytes]:
    return _start_receipt_operation(
        receipt,
        lambda descriptor: read_verified_descriptor_bytes(
            descriptor,
            expected_size=receipt.file_identity.size,
            expected_sha256=receipt.sha256_hex,
            maximum_bytes=maximum_bytes,
            cancellation=cancellation,
            deadline=deadline,
        ),
        locks=locks,
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
        allow_matching_content=allow_matching_content,
        owner_observes_result=owner_observes_result,
        operation_name="image-receipt-read",
    )


def start_verified_image_receipt_check(
    receipt: FileCommitReceipt,
    *,
    locks: AsyncPathTreeLock,
    resources: ImageFileOperationResources,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> asyncio.Task[FileIdentity]:
    return _start_receipt_operation(
        receipt,
        lambda descriptor: require_descriptor_content(
            descriptor,
            expected_size=receipt.file_identity.size,
            expected_sha256=receipt.sha256_hex,
            cancellation=cancellation,
            deadline=deadline,
        ),
        locks=locks,
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
        allow_matching_content=True,
        owner_observes_result=True,
        operation_name="image-receipt-check",
    )
