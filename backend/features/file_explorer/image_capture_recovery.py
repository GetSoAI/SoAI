"""SoAI - Recovery of journaled private image inputs and outputs [backend/features/file_explorer/image_capture_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import SoAIError, ValidationError
from core.files.anchored_directory import (
    open_anchored_workspace,
    require_anchored_directory_identity,
)
from core.logging.trace import get_logger
from features.file_explorer.image_capture_journal import (
    ImageCaptureJournal,
    image_capture_record_name,
    is_image_capture_record_name,
    read_image_capture_record,
    retire_relocated_capture,
)
from features.file_explorer.image_private_release import (
    discard_pending_image_writes,
    discard_private_image_files,
)
from features.file_explorer.image_private_storage import remove_private_image_directory

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.path_tree_lock import AsyncPathTreeLock
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.commit_receipt import FileCommitReceipt
    from core.studio.image_storage_paths import ImageStoragePaths
    from core.studio.input_assets import ImageTaskAssets

__all__ = (
    "discard_relocated_writes",
    "list_interrupted_image_captures",
    "recover_staged_image_capture",
    "retire_settled_capture",
    "rollback_staged_image_capture",
)

_LOGGER_NAME = "SoAI.features.file_explorer.image_capture_recovery"
OPERATION_ACKNOWLEDGE_IMAGE_CAPTURE = "file_explorer.acknowledge_image_capture"


def rollback_staged_image_capture(
    journal: ImageCaptureJournal,
    receipts: list[FileCommitReceipt],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> None:
    allocation = journal.allocation
    directory = allocation.staging_directory
    parent = os.path.dirname(directory)
    require_anchored_directory_identity(parent, allocation.staging_parent_identity)
    require_anchored_directory_identity(directory, allocation.directory_identity)
    if any(
        receipt.root_path != directory or receipt.root_identity != allocation.directory_identity
        for receipt in receipts
    ):
        raise ValidationError("Private capture receipt lost its staging owner.")
    discard_private_image_files(
        tuple(receipts),
        deadline,
        cancellation,
        directory,
        allocation.directory_identity,
        journal.pending_writes(receipts),
    )
    require_anchored_directory_identity(parent, allocation.staging_parent_identity)
    remove_private_image_directory(
        parent, directory, allocation.directory_identity, deadline, cancellation
    )
    journal.complete()


def discard_relocated_writes(
    journal: ImageCaptureJournal,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> None:
    if not journal.writes:
        return
    allocation = journal.allocation
    require_anchored_directory_identity(
        os.path.dirname(allocation.accepted_directory), allocation.accepted_parent_identity
    )
    discard_pending_image_writes(
        allocation.accepted_directory,
        allocation.directory_identity,
        journal.writes,
        deadline,
        cancellation,
    )
    journal.writes.clear()


async def retire_settled_capture(
    paths: ImageStoragePaths,
    assets: ImageTaskAssets,
    *,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    locks: AsyncPathTreeLock,
) -> None:
    if not assets.inputs:
        return
    original = assets.inputs[0].original

    try:
        async with locks.lock_many_before(paths.protected_paths, deadline):
            await run_joined_thread_call(
                retire_relocated_capture,
                paths,
                original.root_path,
                original.root_identity,
                task_name="retire-image-capture-record",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
            )
    except asyncio.CancelledError:
        paths.defer_capture_recovery(image_capture_record_name(original.root_path))
        raise
    except (SoAIError, OSError) as exception:
        paths.defer_capture_recovery(image_capture_record_name(original.root_path))
        log_handled_exception(
            get_logger(_LOGGER_NAME),
            exception,
            message="The settled image capture record could not be retired.",
            operation=OPERATION_ACKNOWLEDGE_IMAGE_CAPTURE,
            level="warning",
        )


def list_interrupted_image_captures(
    paths: ImageStoragePaths,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> tuple[str, ...]:
    try:
        os.lstat(paths.staging)
    except FileNotFoundError:
        return ()
    with open_anchored_workspace(
        paths.staging, deadline=deadline, cancellation=cancellation
    ) as root:
        interrupted = {
            name
            for name in root.names()
            if is_image_capture_record_name(name) and paths.capture_can_recover(name)
        }
        return tuple(sorted(interrupted | paths.deferred_capture_names()))


def recover_staged_image_capture(
    paths: ImageStoragePaths,
    name: str,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> tuple[ImageCaptureJournal, tuple[FileCommitReceipt, ...]] | None:
    if not paths.capture_can_recover(name):
        raise ValidationError("Private image capture belongs to the active session.")
    with open_anchored_workspace(
        paths.staging, deadline=deadline, cancellation=cancellation
    ) as root:
        record = read_image_capture_record(root, paths, name)
    if record is None:
        return None
    journal = record.journal
    allocation = journal.allocation
    try:
        os.lstat(allocation.staging_directory)
    except FileNotFoundError:
        staged = False
    else:
        staged = True
    try:
        os.lstat(allocation.accepted_directory)
    except FileNotFoundError:
        if staged:
            rollback_staged_image_capture(journal, record.staged, deadline, cancellation)
        else:
            require_anchored_directory_identity(
                paths.accepted,
                allocation.accepted_parent_identity,
                deadline=deadline,
                cancellation=cancellation,
            )
            journal.complete()
        return None
    if staged or not record.relocated:
        raise ValidationError("Private image relocation requires ownership reconciliation.")
    require_anchored_directory_identity(
        allocation.accepted_directory,
        allocation.directory_identity,
        deadline=deadline,
        cancellation=cancellation,
    )
    return journal, record.relocated
