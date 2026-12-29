"""SoAI - Descriptor-owned image input capture and inspection [backend/features/file_explorer/image_input_capture.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Literal

from core.concurrency.cancellation import TaskCancelledError, check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import PayloadTooLargeError, StateError
from core.files.anchored_directory import (
    open_anchored_workspace,
    require_anchored_directory_identity,
)
from core.files.commit_receipt import FileCleanupIncompleteError, FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.content_snapshot import capture_file_snapshot
from core.files.content_verification import (
    read_verified_descriptor_bytes,
    require_descriptor_snapshot_identity,
)
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.protocols_anchored import AnchoredDirectoryProtocol
from core.files.staged_transfer import stage_chunks_to_temp_file
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.media.image_contracts import IMAGE_CONTENT_TYPES
from core.media.image_input_preparation import (
    ImageMaskTarget,
    ImagePreparationLimits,
    PreparedImageInput,
    prepare_image_input,
)
from core.media.image_input_snapshot import ImageInputSnapshot
from core.types.json import JSONDict

__all__ = (
    "ImageStagedOriginal",
    "open_staged_image_descriptor",
    "prepare_staged_image_input",
    "stage_image_execution_copy",
    "stage_image_original",
)


@dataclass(frozen=True, slots=True)
class ImageStagedOriginal:
    role: Literal["reference", "mask"]
    index: int
    source_identity: FileIdentity
    original: FileCommitReceipt


@contextmanager
def _capture_failures(
    role: Literal["reference", "mask"], directory: str, *, source_byte_limit: int | None = None
) -> Generator[None]:
    try:
        yield
    except PayloadTooLargeError as exception:
        if exception.public_message is None:
            exception.public_message = f"{exception.message} Select a smaller image."
            exception.public_param = "mask" if role == "mask" else "image"
            exception.public_details = {
                **(exception.public_details or {}),
                "reason": "image_input_too_large",
            }
            if source_byte_limit is not None:
                exception.public_details = {
                    **exception.public_details,
                    "limit_type": "source_bytes",
                    "maximum_bytes": source_byte_limit,
                }
        raise
    except TaskCancelledError:
        raise
    except FileCleanupIncompleteError as exception:
        exception.public_message = (
            "Image input capture could not finish, and its private files require reconciliation. "
            "Contact an administrator before retrying."
        )
        raise
    except StateError as exception:
        content_failure = FileContentChangedError(
            "The image staging authority changed during capture.",
            cause=exception,
            details={"staging_directory": directory, "cleanup_incomplete": True},
        )
        content_failure.public_message = (
            "The image input capture changed before it could be verified. "
            "Retry the submission. Contact an administrator if the problem continues."
        )
        content_failure.public_details = {"cleanup_incomplete": True}
        raise content_failure from exception
    except TimeoutError:
        raise
    except OSError as exception:
        filesystem_failure = build_filesystem_operation_error(exception)
        details: JSONDict = {"staging_directory": directory, "cleanup_incomplete": True}
        filesystem_failure.details = details
        filesystem_failure.operation = "file_explorer.image_capture"
        filesystem_failure.public_details = {"cleanup_incomplete": True}
        raise filesystem_failure from exception


def _record_receipt(
    receipts: list[FileCommitReceipt],
    checkpoint: Callable[[], None] | None,
    receipt: FileCommitReceipt,
) -> None:
    receipts.append(receipt)
    if checkpoint is not None:
        checkpoint()


def stage_image_original(
    *,
    source_descriptor: int,
    staging_directory: str,
    role: Literal["reference", "mask"],
    index: int,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    on_chunk_write_scope: Callable[[int], AbstractContextManager[None]],
    owned_receipts: list[FileCommitReceipt],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None = None,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
) -> ImageStagedOriginal:
    directory = os.path.abspath(staging_directory)
    with (
        _capture_failures(role, directory, source_byte_limit=maximum_bytes),
        open_anchored_workspace(
            directory, deadline=deadline, cancellation=cancellation
        ) as authority,
    ):
        captured = capture_file_snapshot(
            descriptor=source_descriptor,
            directory=directory,
            suffix=".input",
            maximum_bytes=maximum_bytes,
            expected_size=expected_size,
            expected_sha256=expected_sha256,
            cancellation=cancellation,
            deadline=deadline,
            on_chunk_write_scope=on_chunk_write_scope,
            durability="directory",
            build_content_mismatch_error=FileContentChangedError,
            directory_authority=authority,
            on_created=on_created,
            on_committed=partial(_record_receipt, owned_receipts, checkpoint),
        )
        require_anchored_directory_identity(directory, authority.identity)
        return ImageStagedOriginal(role, index, captured.source_identity, owned_receipts[-1])


def prepare_staged_image_input(
    staged: ImageStagedOriginal,
    *,
    limits: ImagePreparationLimits,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    on_chunk_write_scope: Callable[[int], AbstractContextManager[None]],
    owned_receipts: list[FileCommitReceipt],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None = None,
    mask_target: ImageMaskTarget | None = None,
    allowed_content_types: frozenset[str] = IMAGE_CONTENT_TYPES,
    maximum_inline_source_pixels: int | None = None,
) -> ImageInputSnapshot:
    directory = staged.original.root_path
    with (
        _capture_failures(staged.role, directory, source_byte_limit=limits.maximum_source_bytes),
        open_anchored_workspace(
            directory, deadline=deadline, cancellation=cancellation
        ) as authority,
    ):
        if staged.original.file_identity.size > limits.maximum_source_bytes:
            raise PayloadTooLargeError("The image exceeds the permitted source byte limit.")
        descriptor = _open_original(authority, staged)
        try:
            image_bytes = read_verified_descriptor_bytes(
                descriptor,
                expected_size=staged.original.file_identity.size,
                expected_sha256=staged.original.sha256_hex,
                maximum_bytes=limits.maximum_source_bytes,
                cancellation=cancellation,
                deadline=deadline,
            )
        finally:
            close_file_descriptor_stack([descriptor])
        prepared = prepare_image_input(
            image_bytes,
            role=staged.role,
            limits=limits,
            cancellation=cancellation,
            deadline=deadline,
            mask_target=mask_target,
            allowed_content_types=allowed_content_types,
            maximum_inline_source_pixels=maximum_inline_source_pixels,
        )
        check_cancellation_deadline(
            cancellation.thread_event, deadline, operation="image_input.stage"
        )
        require_anchored_directory_identity(directory, authority.identity)
        return _stage_execution_copy(
            staged,
            prepared,
            authority=authority,
            maximum_bytes=limits.maximum_execution_bytes,
            on_chunk_write_scope=on_chunk_write_scope,
            owned_receipts=owned_receipts,
            on_created=on_created,
            checkpoint=checkpoint,
        )


def open_staged_image_descriptor(
    staged: ImageStagedOriginal,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> int:
    directory = staged.original.root_path
    with (
        _capture_failures(staged.role, directory),
        open_anchored_workspace(
            directory, deadline=deadline, cancellation=cancellation
        ) as authority,
    ):
        return _open_original(authority, staged)


def _open_original(authority: AnchoredDirectoryProtocol, staged: ImageStagedOriginal) -> int:
    if authority.identity != staged.original.root_identity:
        raise StateError("The private image original changed its directory owner.")
    descriptor = authority.open_file(staged.original.relative_path)
    try:
        require_descriptor_snapshot_identity(descriptor, staged.original.file_identity)
        return descriptor
    except (FileContentChangedError, OSError):
        close_file_descriptor_stack([descriptor])
        raise


def stage_image_execution_copy(
    staged: ImageStagedOriginal,
    prepared: PreparedImageInput,
    *,
    maximum_bytes: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    on_chunk_write_scope: Callable[[int], AbstractContextManager[None]],
    owned_receipts: list[FileCommitReceipt],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None,
) -> ImageInputSnapshot:
    directory = staged.original.root_path
    with (
        _capture_failures(staged.role, directory),
        open_anchored_workspace(
            directory, deadline=deadline, cancellation=cancellation
        ) as authority,
    ):
        descriptor = _open_original(authority, staged)
        close_file_descriptor_stack([descriptor])
        check_cancellation_deadline(
            cancellation.thread_event, deadline, operation="image_input.stage"
        )
        require_anchored_directory_identity(directory, authority.identity)
        return _stage_execution_copy(
            staged,
            prepared,
            authority=authority,
            maximum_bytes=maximum_bytes,
            on_chunk_write_scope=on_chunk_write_scope,
            owned_receipts=owned_receipts,
            on_created=on_created,
            checkpoint=checkpoint,
        )


def _stage_execution_copy(
    staged: ImageStagedOriginal,
    prepared: PreparedImageInput,
    *,
    authority: AnchoredDirectoryProtocol,
    maximum_bytes: int,
    on_chunk_write_scope: Callable[[int], AbstractContextManager[None]],
    owned_receipts: list[FileCommitReceipt],
    on_created: Callable[[str, FileIdentity], None],
    checkpoint: Callable[[], None] | None,
) -> ImageInputSnapshot:
    execution_copy: FileCommitReceipt | None = None
    if prepared.execution_bytes is not None:
        stage_chunks_to_temp_file(
            (prepared.execution_bytes,),
            temp_dir=staged.original.root_path,
            suffix=".png",
            max_bytes=maximum_bytes,
            expected_size=len(prepared.execution_bytes),
            expected_sha256=prepared.execution_sha256,
            build_content_mismatch_error=StateError,
            on_chunk_write_scope=on_chunk_write_scope,
            durability="directory",
            directory_authority=authority,
            on_created=on_created,
            on_committed=partial(_record_receipt, owned_receipts, checkpoint),
        )
        execution_copy = owned_receipts[-1]
    return ImageInputSnapshot(
        role=staged.role,
        index=staged.index,
        source_identity=staged.source_identity,
        original=staged.original,
        content_type=prepared.content_type,
        source_geometry=prepared.source_geometry,
        execution_geometry=prepared.execution_geometry,
        orientation=prepared.orientation,
        has_alpha=prepared.has_alpha,
        execution_copy=execution_copy,
        execution_content_type="image/png" if execution_copy is not None else None,
    )
