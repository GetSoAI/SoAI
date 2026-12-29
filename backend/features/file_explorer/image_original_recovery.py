"""SoAI - Verify a restored private edit original for account cleanup [backend/features/file_explorer/image_original_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import replace

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import ValidationError
from core.files.anchored_directory import open_anchored_workspace
from core.files.commit_receipt import FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_content
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.filesystem.path_coercion import require_direct_entry_name
from core.studio.image_storage_paths import ImageStoragePaths

__all__ = ("verify_restored_image_original",)


def _verify_original(
    receipt: FileCommitReceipt,
    paths: ImageStoragePaths,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> FileCommitReceipt:
    if os.path.dirname(receipt.root_path) != paths.accepted:
        raise ValidationError("Edit original must belong to its protected allocation.")
    allocation = require_direct_entry_name(os.path.basename(receipt.root_path))
    entry = require_direct_entry_name(receipt.relative_path)
    with open_anchored_workspace(
        paths.accepted, deadline=deadline, cancellation=cancellation
    ) as parent:
        try:
            root = parent.open_directory(allocation)
        except FileNotFoundError:
            return receipt
        try:
            if root.identity == receipt.root_identity:
                return receipt
            if set(root.names()) != {entry}:
                raise FileContentChangedError(
                    "The restored edit allocation has unexpected entries."
                )
            descriptor = root.open_file(entry)
            try:
                if os.fstat(descriptor).st_nlink != 1:
                    raise FileContentChangedError(
                        "The restored edit original has a shared identity."
                    )
                identity = require_descriptor_content(
                    descriptor,
                    expected_size=receipt.file_identity.size,
                    expected_sha256=receipt.sha256_hex,
                    deadline=deadline,
                    cancellation=cancellation,
                )
                return replace(receipt, root_identity=root.identity, file_identity=identity)
            finally:
                close_file_descriptor_stack([descriptor])
        finally:
            root.close()


async def verify_restored_image_original(
    receipt: FileCommitReceipt,
    *,
    paths: ImageStoragePaths,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> FileCommitReceipt:
    try:
        return await run_joined_thread_call(
            _verify_original,
            receipt,
            paths,
            deadline,
            cancellation,
            task_name="verify-restored-edit-original",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
    except OSError as failure:
        raise build_filesystem_operation_error(failure) from failure
