"""SoAI - Managed file deletion [backend/core/files/managed_file_deletion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import shutil
import stat
from collections.abc import Collection
from contextlib import ExitStack

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import uncancel_and_wait
from core.concurrency.deadlines import MonotonicDeadline
from core.files.anchored_directory import (
    AnchoredEntryNotFoundError,
    open_anchored_workspace_parent,
)
from core.files.file_identity import FileIdentity
from core.files.managed_storage_errors import FileDeletionSecurityError
from core.files.managed_storage_traversal import (
    close_file_descriptor_stack,
    normalize_storage_relative_path,
    open_storage_directory_stack,
    supports_storage_directory_descriptors,
)
from core.files.windows_readonly_deletion import (
    remove_file_with_readonly_support,
    remove_tree_with_readonly_support,
)
from core.files.windows_reparse_points import is_windows_reparse_point

__all__ = (
    "clear_managed_directory_descriptor",
    "delete_managed_file",
    "delete_managed_path",
    "sync_managed_file_removals",
    "unlink_via_dir_fd",
    "unlink_via_path",
)


def sync_managed_file_removals(
    root: str,
    paths: Collection[str],
    *,
    expected_root_identity: tuple[int, int],
    deadline: MonotonicDeadline,
    cancellation: CancellationToken,
) -> None:
    members_by_parent: dict[str, list[str]] = {}
    for path in paths:
        directory = os.path.dirname(path)
        if directory not in members_by_parent:
            members_by_parent[directory] = []
        members_by_parent[directory].append(path)
    for members in members_by_parent.values():
        with ExitStack() as scope:
            try:
                _root, parent = scope.enter_context(
                    open_anchored_workspace_parent(
                        root,
                        members[0],
                        expected_root_identity=expected_root_identity,
                        deadline=deadline,
                        cancellation=cancellation,
                    )
                )
            except AnchoredEntryNotFoundError:
                continue
            for path in members:
                try:
                    descriptor = parent.open_file(os.path.basename(path))
                except FileNotFoundError:
                    continue
                os.close(descriptor)
                raise FileDeletionSecurityError("A selected file still exists after removal.")
            parent.flush()


def unlink_via_dir_fd(
    dir_fd: int, leaf: str, *, expected_identity: FileIdentity | None = None
) -> bool:
    try:
        stat_info = os.stat(leaf, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    _verify_removal_identity(stat_info, leaf, expected_identity)
    os.unlink(leaf, dir_fd=dir_fd)
    return True


def _resolve_managed_target_via_path(
    storage_root: str,
    parts: list[str],
) -> str | None:
    current_path = storage_root
    for segment in parts[:-1]:
        current_path = os.path.join(current_path, segment)
        if not os.path.lexists(current_path):
            return None
        stat_info = os.lstat(current_path)
        if stat.S_ISLNK(stat_info.st_mode):
            raise FileDeletionSecurityError(
                f"Storage segment '{segment}' is a symbolic link. Aborting delete.",
            )
        if is_windows_reparse_point(stat_info):
            raise FileDeletionSecurityError(
                f"Storage segment '{segment}' is a reparse point. Aborting delete.",
            )
        if not stat.S_ISDIR(stat_info.st_mode):
            raise FileDeletionSecurityError(f"Storage segment '{segment}' is not a directory.")
    return os.path.join(current_path, parts[-1])


def unlink_via_path(
    storage_root: str, parts: list[str], *, expected_identity: FileIdentity | None = None
) -> bool:
    target_path = _resolve_managed_target_via_path(storage_root, parts)
    if target_path is None:
        return False
    if not os.path.lexists(target_path):
        return False
    stat_info = os.lstat(target_path)
    _verify_removal_identity(stat_info, target_path, expected_identity)
    os.unlink(target_path)
    return True


def _verify_removal_identity(
    stat_info: os.stat_result, target: str, expected: FileIdentity | None
) -> None:
    if stat.S_ISDIR(stat_info.st_mode):
        raise FileDeletionSecurityError(f"Refusing to delete directory '{target}'.")
    if stat.S_ISLNK(stat_info.st_mode):
        if expected is None or not expected.is_symlink:
            raise FileDeletionSecurityError(f"Refusing to delete symbolic link '{target}'.")
    elif is_windows_reparse_point(stat_info):
        raise FileDeletionSecurityError(f"Refusing to delete reparse point '{target}'.")
    if expected is not None and not expected.matches_descriptor_snapshot(
        FileIdentity.from_stat(stat_info)
    ):
        raise FileDeletionSecurityError("The selected file changed after deletion was accepted.")


def _delete_path_via_dir_fd(dir_fd: int, leaf: str) -> bool:
    try:
        stat_info = os.stat(leaf, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if stat.S_ISDIR(stat_info.st_mode) and not stat.S_ISLNK(stat_info.st_mode):
        if not bool(shutil.rmtree.avoids_symlink_attacks):
            raise FileDeletionSecurityError(
                "Secure recursive directory deletion is unavailable on this platform.",
            )
        shutil.rmtree(leaf, dir_fd=dir_fd)
        return True
    os.unlink(leaf, dir_fd=dir_fd)
    return True


def clear_managed_directory_descriptor(descriptor: int) -> None:
    with os.scandir(descriptor) as entries:
        for entry in entries:
            _delete_path_via_dir_fd(descriptor, entry.name)


def _delete_path_via_path(storage_root: str, parts: list[str]) -> bool:
    target_path = _resolve_managed_target_via_path(storage_root, parts)
    if target_path is None:
        return False
    try:
        stat_info = os.lstat(target_path)
    except FileNotFoundError:
        return False
    if is_windows_reparse_point(stat_info):
        if stat.S_ISDIR(stat_info.st_mode) and not stat.S_ISLNK(stat_info.st_mode):
            os.rmdir(target_path)
        else:
            os.unlink(target_path)
        return True
    if stat.S_ISDIR(stat_info.st_mode) and not stat.S_ISLNK(stat_info.st_mode):
        remove_tree_with_readonly_support(target_path)
        return True
    remove_file_with_readonly_support(target_path)
    return True


def _delete_normalized_managed_entry(
    storage_root: str,
    parts: list[str],
    *,
    allow_directory: bool,
    expected_identity: FileIdentity | None = None,
) -> bool:
    if supports_storage_directory_descriptors():
        descriptor_stack = open_storage_directory_stack(
            storage_root,
            parts[:-1],
            missing_segment_returns_none=True,
        )
        if descriptor_stack is None:
            return False
        try:
            if allow_directory:
                return _delete_path_via_dir_fd(descriptor_stack[-1], parts[-1])
            return unlink_via_dir_fd(
                descriptor_stack[-1], parts[-1], expected_identity=expected_identity
            )
        finally:
            close_file_descriptor_stack(descriptor_stack)
    if allow_directory:
        return _delete_path_via_path(storage_root, parts)
    return unlink_via_path(storage_root, parts, expected_identity=expected_identity)


async def delete_managed_path(storage_root: str, path: str) -> bool:
    parts = normalize_storage_relative_path(storage_root, path)
    try:
        return await uncancel_and_wait(
            asyncio.to_thread(
                _delete_normalized_managed_entry,
                storage_root,
                parts,
                allow_directory=True,
            ),
        )
    except FileNotFoundError:
        return False
    except OSError as exception:
        raise FileDeletionSecurityError(
            f"Failed to remove managed path '{path}'.",
        ) from exception


async def delete_managed_file(
    storage_root: str, file_path: str, *, expected_identity: FileIdentity | None = None
) -> bool:
    parts = normalize_storage_relative_path(storage_root, file_path)
    try:
        return await uncancel_and_wait(
            asyncio.to_thread(
                _delete_normalized_managed_entry,
                storage_root,
                parts,
                allow_directory=False,
                expected_identity=expected_identity,
            ),
        )
    except FileNotFoundError:
        return False
    except OSError as exception:
        raise FileDeletionSecurityError(
            f"Failed to remove '{file_path}': {exception}",
        ) from exception
