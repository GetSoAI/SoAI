"""SoAI - Verified removal of saved Studio outputs from accepted workspaces [backend/features/file_explorer/studio_output_removal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.path_tree_lock import AsyncPathTreeLock
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import StateError
from core.files.anchored_directory import (
    AnchoredEntryNotFoundError,
    ensure_anchored_directory,
    open_anchored_workspace,
    open_anchored_workspace_parent,
)
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_content
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.posix_anchored_directory import PosixAnchoredDirectory
from core.files.protected_subtrees import require_unprotected_file_path
from core.files.protocols_anchored import AnchoredDirectoryProtocol
from core.files.windows_anchored_directory import WindowsAnchoredDirectory
from core.files.windows_entry_deletion import mark_windows_entry_handle_for_deletion
from core.files.windows_handle_operations import windows_handle_from_descriptor
from core.filesystem.exclusive_rename import rename_file_without_replacement
from core.studio.deletion_journal import (
    StudioRemovalEntry,
    StudioRemovalRetention,
    StudioRemovalState,
)
from core.studio.image_storage_paths import ImageStoragePaths

__all__ = ("advance_studio_output_removal", "remove_studio_output")

_UNSUPPORTED_ERRNOS = frozenset({errno.EXDEV, errno.ENOTSUP, errno.ENOSYS, errno.EOPNOTSUPP})


def _retain(entry: StudioRemovalEntry, reason: StudioRemovalRetention) -> StudioRemovalEntry:
    return entry.transition(StudioRemovalState.RETAINED, retention=reason)


def _retain_changed_capture(entry: StudioRemovalEntry) -> StudioRemovalEntry:
    return entry.transition(
        StudioRemovalState.RETAINED,
        capture_name=entry.capture_name,
        retention=StudioRemovalRetention.CHANGED,
    )


def _verified(
    entry: StudioRemovalEntry,
    descriptor: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> bool:
    receipt = entry.receipt
    if not receipt.file_identity.matches_file_object(FileIdentity.from_stat(os.fstat(descriptor))):
        return False
    try:
        require_descriptor_content(
            descriptor,
            expected_size=receipt.file_identity.size,
            expected_sha256=receipt.sha256_hex,
            cancellation=cancellation,
            deadline=deadline,
        )
    except FileContentChangedError:
        return False
    return True


def _classify_removal(
    entry: StudioRemovalEntry,
    descriptor: int,
    authorize: bool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> StudioRemovalEntry | None:
    if not _verified(entry, descriptor, deadline, cancellation):
        current = FileIdentity.from_stat(os.fstat(descriptor))
        replaced = not entry.receipt.file_identity.matches_file_object(current)
        return _retain(
            entry,
            StudioRemovalRetention.REPLACED if replaced else StudioRemovalRetention.CHANGED,
        )
    if not authorize:
        return entry.transition(StudioRemovalState.PENDING)
    return None


def _capture_posix(
    entry: StudioRemovalEntry,
    removals: PosixAnchoredDirectory,
    parent: PosixAnchoredDirectory,
    name: str,
    authorize: bool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> StudioRemovalEntry:
    capture = entry.capture_name
    if capture is None:
        raise StateError("Studio file capture requires its protected entry name.")
    try:
        source = parent.open_file(name)
    except FileNotFoundError:
        return entry.transition(StudioRemovalState.ABSENT)
    try:
        if (
            refusal := _classify_removal(entry, source, authorize, deadline, cancellation)
        ) is not None:
            return refusal
        if os.fstat(parent.descriptor).st_dev != os.fstat(removals.descriptor).st_dev:
            return _retain(entry, StudioRemovalRetention.UNSUPPORTED)
        try:
            rename_file_without_replacement(
                name,
                capture,
                source_dir_fd=parent.descriptor,
                destination_dir_fd=removals.descriptor,
            )
        except OSError as exception:
            if exception.errno in _UNSUPPORTED_ERRNOS:
                return _retain(entry, StudioRemovalRetention.UNSUPPORTED)
            raise
        parent.flush()
        removals.flush()
        moved = FileIdentity.from_stat(
            os.stat(capture, dir_fd=removals.descriptor, follow_symlinks=False)
        )
        if not entry.receipt.file_identity.matches_file_object(moved) or not _verified(
            entry, source, deadline, cancellation
        ):
            return _retain_changed_capture(entry)
        return entry.transition(StudioRemovalState.CAPTURED, capture_name=capture)
    finally:
        close_file_descriptor_stack([source])


def _delete_windows(
    entry: StudioRemovalEntry,
    parent: WindowsAnchoredDirectory,
    name: str,
    authorize: bool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> StudioRemovalEntry:
    try:
        descriptor = parent.open_file(name, delete=True)
    except FileNotFoundError:
        return entry.transition(StudioRemovalState.ABSENT)
    try:
        if (
            refusal := _classify_removal(entry, descriptor, authorize, deadline, cancellation)
        ) is not None:
            return refusal
        mark_windows_entry_handle_for_deletion(windows_handle_from_descriptor(descriptor))
    finally:
        close_file_descriptor_stack([descriptor])
    try:
        remaining = parent.open_file(name)
    except FileNotFoundError:
        parent.flush()
        return entry.transition(StudioRemovalState.REMOVED)
    close_file_descriptor_stack([remaining])
    return _retain(entry, StudioRemovalRetention.UNAVAILABLE)


def _unlink_capture(
    entry: StudioRemovalEntry, removals: AnchoredDirectoryProtocol
) -> StudioRemovalEntry:
    capture = entry.capture_name
    if capture is None or not isinstance(removals, PosixAnchoredDirectory):
        raise StateError("Studio capture removal requires its POSIX protected entry.")
    removals.remove_file(capture, expected_identity=entry.receipt.file_identity)
    removals.flush()
    return entry.transition(StudioRemovalState.REMOVED)


def _captured_matches(
    entry: StudioRemovalEntry,
    removals: AnchoredDirectoryProtocol,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> bool | None:
    if entry.capture_name is None:
        raise StateError("Studio file recovery requires its protected entry name.")
    if not isinstance(removals, PosixAnchoredDirectory):
        if entry.state is StudioRemovalState.CAPTURED:
            raise StateError("Studio capture recovery requires its POSIX protected entry.")
        return None
    try:
        captured = removals.open_file(entry.capture_name)
    except FileNotFoundError:
        return None
    try:
        return _verified(entry, captured, deadline, cancellation)
    finally:
        close_file_descriptor_stack([captured])


def advance_studio_output_removal(
    entry: StudioRemovalEntry,
    paths: ImageStoragePaths,
    protected_paths: tuple[str, ...],
    authorize: bool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> StudioRemovalEntry:
    receipt = entry.receipt
    retained = entry.state is StudioRemovalState.RETAINED
    if retained and (authorize or entry.capture_name is None):
        raise StateError("Studio account recovery requires retained capture evidence.")
    if not retained and entry.state not in {StudioRemovalState.MOVING, StudioRemovalState.CAPTURED}:
        raise StateError("Studio file removal advances only journaled intents.")
    require_unprotected_file_path(
        receipt.destination_path, protected_paths, operation="studio.creation_deletion"
    )
    anchor = os.path.dirname(os.path.dirname(paths.removals))
    if not retained:
        ensure_anchored_directory(
            anchor, paths.removals, deadline=deadline, cancellation=cancellation
        )
    with open_anchored_workspace(
        paths.removals, deadline=deadline, cancellation=cancellation
    ) as removals:
        if retained:
            capture = entry.capture_name
            if capture is None or not isinstance(removals, PosixAnchoredDirectory):
                raise StateError("Studio account recovery requires a POSIX protected capture.")
            if removals.has_entry(capture):
                return entry
            removals.flush()
            return entry.transition(StudioRemovalState.ABSENT)
        captured = _captured_matches(entry, removals, deadline, cancellation)
        if captured is False:
            return _retain_changed_capture(entry)
        if captured:
            if entry.state is StudioRemovalState.CAPTURED:
                return _unlink_capture(entry, removals)
            return entry.transition(StudioRemovalState.CAPTURED, capture_name=entry.capture_name)
        name = os.path.basename(receipt.destination_path)
        capture_absent = entry.state is StudioRemovalState.CAPTURED
        if capture_absent:
            removals.flush()
        absent_state = StudioRemovalState.REMOVED if capture_absent else StudioRemovalState.ABSENT
        try:
            with open_anchored_workspace_parent(
                receipt.root_path,
                receipt.destination_path,
                deadline=deadline,
                cancellation=cancellation,
                expected_root_identity=receipt.root_identity,
            ) as (_, parent):
                if capture_absent:
                    if not isinstance(parent, PosixAnchoredDirectory):
                        raise StateError("Studio capture recovery requires a POSIX workspace.")
                    if parent.has_entry(name):
                        return _retain(entry, StudioRemovalRetention.CHANGED)
                    return entry.transition(absent_state)
                if isinstance(parent, WindowsAnchoredDirectory):
                    return _delete_windows(entry, parent, name, authorize, deadline, cancellation)
                if not isinstance(parent, PosixAnchoredDirectory) or not isinstance(
                    removals, PosixAnchoredDirectory
                ):
                    return _retain(entry, StudioRemovalRetention.UNSUPPORTED)
                return _capture_posix(
                    entry, removals, parent, name, authorize, deadline, cancellation
                )
        except AnchoredEntryNotFoundError:
            return entry.transition(absent_state)
        except FileContentChangedError:
            return _retain(entry, StudioRemovalRetention.ROOT_CHANGED)
        except (FileNotFoundError, PermissionError, NotADirectoryError):
            return _retain(entry, StudioRemovalRetention.UNAVAILABLE)


async def remove_studio_output(
    entry: StudioRemovalEntry,
    *,
    authorize_new_mutation: bool,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    paths: ImageStoragePaths,
    locks: AsyncPathTreeLock,
    pool: BoundedBlockingPool,
) -> StudioRemovalEntry:
    def cancel_removal() -> None:
        cancellation.cancel("Studio file removal cancelled.")

    async with locks.lock_many_before(
        (entry.receipt.destination_path, *paths.protected_paths), deadline
    ):
        return await run_joined_thread_call(
            advance_studio_output_removal,
            entry,
            paths,
            paths.protected_paths,
            authorize_new_mutation,
            deadline,
            cancellation,
            task_name="studio-output-removal",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            on_cancel=cancel_removal,
        )
