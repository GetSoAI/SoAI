"""SoAI - Receipt-owned private image release and partial cleanup evidence [backend/features/file_explorer/image_private_release.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Callable
from contextlib import ExitStack
from functools import partial

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.cancellation import TaskCancelledError, check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import SoAIError, SoAITimeoutError, ValidationError
from core.files.anchored_directory import (
    open_anchored_workspace,
    require_anchored_directory_identity,
)
from core.files.commit_preconditions import file_copy_proof_name
from core.files.commit_receipt import FileCleanupIncompleteError, FileCommitReceipt
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.managed_storage_errors import FileDeletionSecurityError
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.path_policy import ensure_path_within_base_lexical
from core.files.windows_handle_operations import mark_windows_file_descriptor_for_deletion
from core.filesystem.operation_errors import build_filesystem_operation_error
from core.filesystem.path_coercion import require_direct_entry_name
from core.studio.image_cleanup import ImagePrivateReleaseResult
from core.studio.image_storage_paths import ImageStoragePaths
from core.validation.strict_numbers import require_non_negative_int_strict
from features.file_explorer.image_capture_journal import retire_relocated_capture
from features.file_explorer.image_private_storage import remove_private_image_directory

__all__ = (
    "discard_pending_image_writes",
    "discard_private_image_files",
    "release_private_image_content",
)


def _release_failure(exception: SoAIError | OSError) -> SoAIError:
    failure: SoAIError
    if isinstance(exception, TimeoutError):
        failure = SoAITimeoutError("Private image cleanup exceeded its deadline.", cause=exception)
        failure.public_message = "Private image cleanup is still pending. Retry cleanup after checking storage availability."
    elif isinstance(exception, FileDeletionSecurityError):
        failure = FileCleanupIncompleteError(
            "Private image native resource closure was not verified.", cause=exception
        )
        failure.public_message = "Private image cleanup could not close its resources. Contact an administrator before retrying cleanup."
    else:
        failure = (
            exception
            if isinstance(exception, SoAIError)
            else build_filesystem_operation_error(exception)
        )
    failure.public_details = {**(failure.public_details or {}), "cleanup_incomplete": True}
    if isinstance(failure, FileContentChangedError):
        failure.public_message = "Private image content ownership or content changed. Contact an administrator to reconcile the retained files."
    elif failure.public_message is None:
        failure.public_message = "Private image cleanup could not verify its ownership records. Contact an administrator to reconcile this operation."
    return failure


def _validate_private_receipts(
    receipts: tuple[FileCommitReceipt, ...], released: frozenset[int], paths: ImageStoragePaths
) -> dict[str, tuple[int, int]]:
    roots: dict[str, tuple[int, int]] = {}
    seen_paths: set[tuple[str, str]] = set()
    seen_files: list[FileIdentity] = []
    for index in released:
        require_non_negative_int_strict(
            index, error_message="Released image content index is invalid."
        )
    if any(index >= len(receipts) for index in released):
        raise ValidationError("Released private image content has no recorded receipt.")
    for receipt in receipts:
        ensure_path_within_base_lexical(
            paths.accepted,
            receipt.root_path,
            description="Private image content",
            error_cls=ValidationError,
        )
        if os.path.dirname(receipt.root_path) != paths.accepted:
            raise ValidationError("Private image cleanup requires its owned allocation directory.")
        require_direct_entry_name(receipt.relative_path)
        if receipt.root_path in roots and roots[receipt.root_path] != receipt.root_identity:
            raise ValidationError("Private image receipts disagree on directory ownership.")
        location = receipt.root_path, receipt.relative_path
        if location in seen_paths or any(
            identity.matches_file_object(receipt.file_identity) for identity in seen_files
        ):
            raise ValidationError("Private image cleanup requires independent owned content.")
        seen_paths.add(location)
        seen_files.append(receipt.file_identity)
        roots[receipt.root_path] = receipt.root_identity
    return roots


def _remove_private_file(
    receipt: FileCommitReceipt,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    record_removed: Callable[[], None],
) -> None:
    def verify(descriptor: int) -> FileIdentity:
        identity = require_descriptor_content(
            descriptor,
            expected_size=receipt.file_identity.size,
            expected_sha256=receipt.sha256_hex,
            deadline=deadline,
            cancellation=cancellation,
        )
        if not receipt.file_identity.matches_descriptor_snapshot(identity):
            raise FileContentChangedError("Private image identity changed before cleanup.")
        return identity

    _remove_private_entry(
        receipt.root_path,
        receipt.root_identity,
        receipt.relative_path,
        deadline,
        cancellation,
        verify,
        record_removed,
    )


def _remove_private_entry(
    root_path: str,
    root_identity: tuple[int, int],
    name: str,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    verify: Callable[[int], FileIdentity],
    record_removed: Callable[[], None],
) -> None:
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image_private.release"
    )
    with ExitStack() as authority:
        parent = authority.enter_context(
            open_anchored_workspace(
                os.path.dirname(root_path), deadline=deadline, cancellation=cancellation
            )
        )
        try:
            root = parent.open_directory(os.path.basename(root_path))
        except FileNotFoundError as exception:
            if os.path.lexists(root_path):
                raise FileContentChangedError(
                    "Private image allocation changed during cleanup."
                ) from exception
            record_removed()
            parent.flush()
            return
        authority.callback(root.close)
        if root.identity != root_identity:
            raise FileContentChangedError(
                "Private image allocation directory changed before cleanup."
            )
        try:
            descriptor = root.open_file(name, delete=True)
        except FileNotFoundError:
            require_anchored_directory_identity(root_path, root_identity)
            record_removed()
            root.flush()
            return
        try:
            identity = verify(descriptor)
            require_anchored_directory_identity(root_path, root_identity)
            check_cancellation_deadline(
                cancellation.thread_event, deadline, operation="image_private.release"
            )
            if os.name == "nt":
                mark_windows_file_descriptor_for_deletion(descriptor)
            else:
                current = root.open_file(name)
                try:
                    if not identity.matches_descriptor_snapshot(
                        FileIdentity.from_stat(os.fstat(current))
                    ):
                        raise FileContentChangedError(
                            "Private image pathname changed before cleanup."
                        )
                    root.remove_file(name)
                    record_removed()
                finally:
                    close_file_descriptor_stack([current], primary_exception=sys.exception())
        finally:
            close_file_descriptor_stack([descriptor], primary_exception=sys.exception())
        if os.name == "nt":
            record_removed()
        root.flush()


def discard_private_image_files(
    receipts: tuple[FileCommitReceipt, ...],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    directory: str,
    directory_identity: tuple[int, int],
    pending: dict[str, FileIdentity],
) -> None:
    for receipt in receipts:
        _remove_private_file(receipt, deadline, cancellation, lambda: None)
    discard_pending_image_writes(directory, directory_identity, pending, deadline, cancellation)


def discard_pending_image_writes(
    directory: str,
    directory_identity: tuple[int, int],
    pending: dict[str, FileIdentity],
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> None:
    for name, expected in pending.items():
        _remove_private_entry(
            directory,
            directory_identity,
            name,
            deadline,
            cancellation,
            partial(_verify_owned_private_entry, expected=expected),
            lambda: None,
        )


def _verify_owned_private_entry(
    descriptor: int, *, expected: FileIdentity | None = None
) -> FileIdentity:
    status = os.fstat(descriptor)
    identity = FileIdentity.from_stat(status)
    if status.st_nlink != 1 or (
        expected is not None and not expected.matches_file_object(identity)
    ):
        raise FileContentChangedError("The private image entry changed its file owner.")
    return identity


def _release_owned_private_content(
    receipts: tuple[FileCommitReceipt, ...],
    released: frozenset[int],
    paths: ImageStoragePaths,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    retain_directories: bool,
    retained_roots: frozenset[str],
) -> ImagePrivateReleaseResult:
    try:
        roots = _validate_private_receipts(receipts, released, paths)
        for index, receipt in enumerate(receipts):

            def mark_removed(content_index: int = index) -> None:
                nonlocal released
                released = released | {content_index}

            if index not in released:
                _remove_private_file(receipt, deadline, cancellation, mark_removed)
            if os.path.basename(receipt.root_path).startswith("output-"):
                _remove_private_entry(
                    receipt.root_path,
                    receipt.root_identity,
                    file_copy_proof_name(receipt),
                    deadline,
                    cancellation,
                    _verify_owned_private_entry,
                    lambda: None,
                )
        for root_path, identity in () if retain_directories else roots.items():
            if root_path in retained_roots:
                continue
            remove_private_image_directory(
                paths.accepted, root_path, identity, deadline, cancellation
            )
            retire_relocated_capture(paths, root_path, identity)
        return ImagePrivateReleaseResult(released, True)
    except (SoAIError, OSError) as exception:
        return ImagePrivateReleaseResult(released, False, _release_failure(exception))


async def release_private_image_content(
    receipts: tuple[FileCommitReceipt, ...],
    released: frozenset[int],
    *,
    paths: ImageStoragePaths,
    locks: AsyncPathTreeLock,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    retain_directories: bool = False,
    retained_roots: frozenset[str] = frozenset(),
) -> ImagePrivateReleaseResult:
    retained: ImagePrivateReleaseResult | None = None

    def retain_result(value: ImagePrivateReleaseResult) -> None:
        nonlocal retained
        retained = value

    def cancel_release() -> None:
        cancellation.cancel("Private image cleanup cancelled.")

    locations = [*paths.protected_paths]
    locations.extend(receipt.destination_path for receipt in receipts)
    try:
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            async with locks.lock_many(locations):
                return await run_joined_thread_call(
                    partial(
                        _release_owned_private_content,
                        receipts,
                        released,
                        paths,
                        deadline,
                        cancellation,
                        retain_directories,
                        retained_roots,
                    ),
                    task_name="image-private-release",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    on_cancel=cancel_release,
                    cancelled_result_cleanup=retain_result,
                )
    except asyncio.CancelledError as cancellation_error:
        if retained is not None:
            return retained
        raise TaskCancelledError(
            cancellation.cancellation_id, cancellation.cancellation_reason
        ) from cancellation_error
    except (SoAIError, OSError) as exception:
        if retained is not None:
            if retained.complete:
                return retained
            return ImagePrivateReleaseResult(retained.released, False, _release_failure(exception))
        return ImagePrivateReleaseResult(released, False, _release_failure(exception))
