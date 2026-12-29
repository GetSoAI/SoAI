"""SoAI - Owned private image allocation and capture failure evidence [backend/features/file_explorer/image_private_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import PayloadTooLargeError, SoAIError, SoAITimeoutError, StateError
from core.files.anchored_directory import (
    ensure_anchored_directory,
    open_anchored_workspace,
    relocate_anchored_directory,
    require_anchored_directory_identity,
)
from core.files.commit_receipt import FileCleanupIncompleteError, FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_content
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.temp_files import create_secure_temp_directory
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.media.image_input_snapshot import ImageInputSnapshot
from core.studio.image_capture import ImageInputCaptureSource
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.input_assets import ImageTaskAssets

__all__ = (
    "ImagePrivateAllocation",
    "allocate_image_private_capture",
    "adopt_captured_image_inputs",
    "adopt_image_private_content",
    "build_image_capture_failure",
    "remove_private_image_directory",
)


@dataclass(frozen=True, slots=True)
class ImagePrivateAllocation:
    staging_directory: str
    accepted_directory: str
    directory_identity: tuple[int, int]
    staging_parent_identity: tuple[int, int]
    accepted_parent_identity: tuple[int, int]
    source_paths: tuple[str, ...]


def adopt_image_private_content(
    allocation: ImagePrivateAllocation,
    receipts: tuple[FileCommitReceipt, ...],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> None:
    with open_anchored_workspace(
        allocation.staging_directory, deadline=deadline, cancellation=cancellation
    ) as staged:
        if staged.identity != allocation.directory_identity:
            raise StateError("Owned image capture directory identity changed.")
        for receipt in receipts:
            if receipt.root_identity != allocation.directory_identity:
                raise StateError("Image capture receipt has a different directory owner.")
            descriptor = staged.open_file(receipt.relative_path)
            try:
                identity = require_descriptor_content(
                    descriptor,
                    expected_size=receipt.file_identity.size,
                    expected_sha256=receipt.sha256_hex,
                    cancellation=cancellation,
                    deadline=deadline,
                )
                if not receipt.file_identity.matches_descriptor_snapshot(identity):
                    raise FileContentChangedError(
                        "The private image capture was replaced before adoption."
                    )
            finally:
                close_file_descriptor_stack([descriptor])
    relocate_anchored_directory(
        allocation.staging_directory,
        allocation.accepted_directory,
        expected_identity=allocation.directory_identity,
        expected_source_parent=allocation.staging_parent_identity,
        expected_destination_parent=allocation.accepted_parent_identity,
        deadline=deadline,
        cancellation=cancellation,
    )


def adopt_captured_image_inputs(
    allocation: ImagePrivateAllocation,
    snapshots: tuple[ImageInputSnapshot, ...],
    receipts: tuple[FileCommitReceipt, ...],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    checkpoint: Callable[[ImageTaskAssets], None],
) -> ImageTaskAssets:
    assets = ImageTaskAssets(
        tuple(
            replace(
                snapshot,
                original=replace(snapshot.original, root_path=allocation.accepted_directory),
                execution_copy=(
                    replace(snapshot.execution_copy, root_path=allocation.accepted_directory)
                    if snapshot.execution_copy is not None
                    else None
                ),
            )
            for snapshot in snapshots
        )
    )
    checkpoint(assets)
    adopt_image_private_content(allocation, receipts, deadline, cancellation)
    return assets


def allocate_image_private_capture(
    paths: ImageStoragePaths,
    sources: tuple[ImageInputCaptureSource, ...],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    prefix: Literal["input-", "output-"],
) -> ImagePrivateAllocation:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_capture.allocate"
    )
    source_paths = tuple(source.scope.resolve(source.virtual_path) for source in sources)
    storage_parent = os.path.dirname(paths.accepted)
    existing_anchor = os.path.dirname(storage_parent)
    for path in paths.protected_paths:
        ensure_anchored_directory(
            existing_anchor, path, deadline=deadline, cancellation=cancellation, flush_existing=True
        )
    with (
        open_anchored_workspace(
            paths.staging, deadline=deadline, cancellation=cancellation
        ) as staging,
        open_anchored_workspace(
            paths.accepted, deadline=deadline, cancellation=cancellation
        ) as accepted,
    ):
        directory = create_secure_temp_directory(
            directory=paths.staging,
            prefix=f"{prefix}{paths.capture_session}-",
            directory_authority=staging,
        )
        try:
            with open_anchored_workspace(
                directory, deadline=deadline, cancellation=cancellation
            ) as allocated:
                require_anchored_directory_identity(paths.staging, staging.identity)
                require_anchored_directory_identity(paths.accepted, accepted.identity)
                return ImagePrivateAllocation(
                    directory,
                    os.path.join(paths.accepted, os.path.basename(directory)),
                    allocated.identity,
                    staging.identity,
                    accepted.identity,
                    source_paths,
                )
        except (SoAIError, OSError) as exception:
            failure = build_image_capture_failure(
                exception, None, phase="input" if prefix == "input-" else "output"
            )
            failure.details = {
                **(failure.details or {}),
                "retained_paths": [directory],
                "cleanup_incomplete": True,
            }
            if failure is exception:
                raise
            raise failure from exception


def build_image_capture_failure(
    exception: SoAIError | OSError,
    allocation: ImagePrivateAllocation | None,
    *,
    phase: Literal["input", "output"] = "input",
    cleanup_verified: bool = False,
) -> SoAIError:
    failure: SoAIError
    if isinstance(exception, TimeoutError):
        operation = "Image input capture" if phase == "input" else "Image output staging"
        failure = SoAITimeoutError(f"{operation} exceeded its deadline.", cause=exception)
        failure.public_message = (
            f"{operation} exceeded its deadline. Reduce the image size or count and retry."
        )
    else:
        failure = (
            exception
            if isinstance(exception, SoAIError)
            else build_filesystem_operation_error(exception)
        )
    if allocation is not None:
        failure.details = {
            **(failure.details or {}),
            "retained_paths": [allocation.staging_directory, allocation.accepted_directory],
            "capture_directory_identity": list(allocation.directory_identity),
            "cleanup_incomplete": True,
        }
        failure.public_details = {**(failure.public_details or {}), "cleanup_incomplete": True}
    elif cleanup_verified:
        if failure.details is not None:
            failure.details = {
                key: value
                for key, value in failure.details.items()
                if key
                not in {
                    "cleanup_incomplete",
                    "staging_cleanup",
                    "retained_paths",
                    "directory_identity",
                }
            } or None
        if failure.public_details is not None:
            failure.public_details = {
                key: value
                for key, value in failure.public_details.items()
                if key != "cleanup_incomplete"
            } or None
    if isinstance(failure, FileCleanupIncompleteError):
        failure.public_message = (
            "Private image capture could not finish and requires reconciliation. "
            "Contact an administrator before retrying."
        )
    elif isinstance(failure, PayloadTooLargeError) and failure.public_message is None:
        subject = "inputs" if phase == "input" else "outputs"
        failure.public_message = f"The image {subject} exceed the permitted size or pixel limit. Reduce their size or count and retry."
        failure.public_param = "image"
        failure.public_details = {
            **(failure.public_details or {}),
            "reason": "image_request_invalid",
        }
    return failure


def remove_private_image_directory(
    parent_path: str,
    root_path: str,
    identity: tuple[int, int],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> None:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_private.release_directory"
    )
    with open_anchored_workspace(
        parent_path, deadline=deadline, cancellation=cancellation
    ) as parent:
        try:
            directory = parent.open_directory(os.path.basename(root_path))
        except FileNotFoundError:
            parent.flush()
            return
        try:
            if directory.identity != identity:
                raise FileContentChangedError(
                    "Private allocation directory was replaced before cleanup."
                )
            if directory.names():
                unowned = FileCleanupIncompleteError(
                    "Private allocation contains unowned entries and was retained."
                )
                unowned.public_message = "The private image content folder contains unrecognized files. An administrator must inspect it before cleanup can continue."
                raise unowned
            require_anchored_directory_identity(root_path, identity)
        finally:
            directory.close()
        parent.remove_directory(os.path.basename(root_path), expected_identity=identity)
        parent.flush()
