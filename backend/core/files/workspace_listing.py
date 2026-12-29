"""SoAI - Strict workspace directory listing helpers [backend/core/files/workspace_listing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.files.file_identity import FileIdentity
from core.files.managed_storage_errors import FileStorageSecurityError
from core.files.windows_managed_path_handles import open_windows_managed_path_handles
from core.files.workspace_descriptor import (
    close_workspace_descriptor_stack,
    is_disallowed_workspace_link,
    normalize_workspace_virtual_path_parts,
    open_workspace_directory_fd,
    open_workspace_parent_descriptor_stack,
)
from core.filesystem.path_coercion import normalize_filesystem_path

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = ("WorkspaceDirectoryEntry", "list_workspace_directory")


@dataclass(frozen=True, slots=True)
class WorkspaceDirectoryEntry:
    name: str
    entry_type: str
    size_bytes: int | None
    modified_at_ms: int


def list_workspace_directory(
    workspace_root: str,
    conversation_virtual_path: str,
    *,
    error_cls: type[Exception] = ValueError,
    deadline: MonotonicDeadline | None = None,
) -> list[WorkspaceDirectoryEntry]:
    if os.name == "nt":
        parts = normalize_workspace_virtual_path_parts(
            workspace_root,
            conversation_virtual_path,
            error_cls=error_cls,
        )
        target = os.path.join(os.path.abspath(workspace_root), *parts)
        try:
            with open_windows_managed_path_handles(
                workspace_root,
                target,
                require_directory=True,
            ) as opened_path:
                path = normalize_filesystem_path(opened_path.path)
                before = FileIdentity.from_stat(opened_path.stat_result)
                entries = _read_directory_entries(path, deadline)
                after = FileIdentity.from_stat(os.stat(path, follow_symlinks=False))
                if not before.matches_descriptor_snapshot(after):
                    raise error_cls("SoAI path directory changed during listing.")
                return entries
        except FileStorageSecurityError as exception:
            if isinstance(exception.__cause__, FileNotFoundError):
                raise error_cls("SoAI path target is missing.") from exception
            raise error_cls("SoAI path directory could not be listed securely.") from exception
    parts = normalize_workspace_virtual_path_parts(
        workspace_root,
        conversation_virtual_path,
        error_cls=error_cls,
    )
    stack = open_workspace_parent_descriptor_stack(workspace_root, parts, error_cls=error_cls)
    try:
        directory_descriptor = open_workspace_directory_fd(
            stack[-1],
            parts[-1],
            error_cls=error_cls,
        )
        try:
            before = FileIdentity.from_stat(os.fstat(directory_descriptor))
            entries = _read_directory_entries(directory_descriptor, deadline)
            after = FileIdentity.from_stat(os.fstat(directory_descriptor))
            if not before.matches_descriptor_snapshot(after):
                raise error_cls("SoAI path directory changed during listing.")
            return entries
        finally:
            os.close(directory_descriptor)
    finally:
        close_workspace_descriptor_stack(stack)


def _read_directory_entries(
    directory: int | str, deadline: MonotonicDeadline | None
) -> list[WorkspaceDirectoryEntry]:
    entries: list[WorkspaceDirectoryEntry] = []
    with os.scandir(directory) as directory_entries:
        for entry in directory_entries:
            if deadline is not None and deadline.expired():
                raise TimeoutError("Workspace directory listing exceeded its operation deadline.")
            stat_result = entry.stat(follow_symlinks=False)
            if is_disallowed_workspace_link(stat_result):
                continue
            if stat.S_ISDIR(stat_result.st_mode):
                entry_type = "folder"
                size_bytes = None
            elif stat.S_ISREG(stat_result.st_mode):
                entry_type = "file"
                size_bytes = int(stat_result.st_size)
            else:
                continue
            entries.append(
                WorkspaceDirectoryEntry(
                    name=entry.name,
                    entry_type=entry_type,
                    size_bytes=size_bytes,
                    modified_at_ms=int(stat_result.st_mtime * 1000),
                )
            )
    return sorted(entries, key=lambda entry: entry.name)
