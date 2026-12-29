"""SoAI - Anchored Windows directory copy and removal [backend/features/file_explorer/secure_ops/windows_directory_tree.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import secrets
import sys
from collections.abc import Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import SoAIError, StateError
from core.files.anchored_directory import (
    open_anchored_workspace_parent,
    open_anchored_workspace_transfer,
)
from core.files.commit_receipt import FileCleanupIncompleteError, FilePublicationUncertainError
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.windows_anchored_directory import WindowsAnchoredDirectory
from core.files.windows_directory_removal import (
    clear_windows_anchored_directory,
    windows_tree_entry_is_directory,
)
from core.files.windows_entry_publication import publish_windows_entry_handle
from core.files.windows_file_metadata import copy_windows_handle_metadata
from features.file_explorer.secure_ops.windows_copy_ops import copy_windows_file_descriptor

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = ("copy_directory_no_symlinks_windows", "remove_directory_no_symlinks_windows")


@dataclass(slots=True)
class _CopyFrame:
    source: WindowsAnchoredDirectory
    destination: WindowsAnchoredDirectory
    path: str
    names: Iterator[str]
    ownership: ExitStack


def _copy_contents(
    source: WindowsAnchoredDirectory,
    destination: WindowsAnchoredDirectory,
    source_path: str,
    reservation: DiskSpaceReservationLeaseProtocol | None,
) -> None:
    frames = [_CopyFrame(source, destination, source_path, iter(source.names()), ExitStack())]
    try:
        while frames:
            current = frames[-1]
            name = next(current.names, None)
            if name is None:
                copy_windows_handle_metadata(
                    current.source.native_handle, current.destination.native_handle
                )
                current.destination.flush()
                frames.pop().ownership.close()
                continue
            path = os.path.join(current.path, name)
            if windows_tree_entry_is_directory(path):
                with ExitStack() as children:
                    origin = current.source.open_directory(name, writable=False)
                    children.callback(origin.close)
                    target = current.destination.create_directory(name)
                    children.callback(target.close)
                    names = iter(origin.names())
                    frames.append(_CopyFrame(origin, target, path, names, children.pop_all()))
            else:
                descriptor = current.source.open_file(name)
                try:
                    copy_windows_file_descriptor(descriptor, current.destination, name, reservation)
                finally:
                    close_file_descriptor_stack([descriptor], primary_exception=sys.exception())
    finally:
        with ExitStack() as cleanup:
            for frame in frames:
                cleanup.callback(frame.ownership.close)


def copy_directory_no_symlinks_windows(
    source_path: str,
    destination_path: str,
    *,
    root_path: str,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
) -> None:
    published = False
    with open_anchored_workspace_transfer(root_path, source_path, destination_path) as (
        _root,
        source_parent,
        destination_parent,
    ):
        if not isinstance(source_parent, WindowsAnchoredDirectory) or not isinstance(
            destination_parent, WindowsAnchoredDirectory
        ):
            raise StateError("Windows directory copy requires one workspace authority.")
        source = source_parent.open_directory(os.path.basename(source_path), writable=False)
        try:
            name = ""
            temporary: WindowsAnchoredDirectory | None = None
            for _attempt in range(10):
                name = f".copying_{secrets.token_hex(16)}"
                try:
                    temporary = destination_parent.create_directory(name, delete=True)
                    break
                except FileExistsError:
                    continue
            if temporary is None:
                raise StateError("Windows directory copy could not acquire private staging.")
            identity = temporary.identity
            try:
                _copy_contents(source, temporary, source_path, write_reservation)
                publish_windows_entry_handle(
                    temporary.native_handle,
                    destination_parent.native_handle,
                    os.path.basename(destination_path),
                )
                published = True
                destination_parent.flush()
            except (OSError, SoAIError) as failure:
                if published:
                    raise FilePublicationUncertainError(
                        "Windows directory copy publication could not be flushed.", cause=failure
                    ) from failure
                raise
            finally:
                try:
                    if not published:
                        clear_windows_anchored_directory(
                            temporary, os.path.join(os.path.dirname(destination_path), name)
                        )
                except (OSError, SoAIError) as failure:
                    raise FileCleanupIncompleteError(
                        "Windows directory copy staging requires cleanup.",
                        details={"retained_names": [name]},
                        cause=failure,
                    ) from failure
                finally:
                    temporary.close()
                if not published:
                    try:
                        destination_parent.remove_directory(name, expected_identity=identity)
                    except (OSError, SoAIError) as failure:
                        raise FileCleanupIncompleteError(
                            "Windows directory copy staging requires cleanup.",
                            details={"retained_names": [name]},
                            cause=failure,
                        ) from failure
        finally:
            source.close()


def remove_directory_no_symlinks_windows(path: str, *, root_path: str) -> None:
    with open_anchored_workspace_parent(root_path, path) as (_root, parent):
        if not isinstance(parent, WindowsAnchoredDirectory):
            raise StateError("Windows directory removal requires native workspace authority.")
        name = os.path.basename(path)
        directory = parent.open_directory(name)
        try:
            identity = directory.identity
            clear_windows_anchored_directory(directory, path)
        except (OSError, SoAIError) as failure:
            raise FileCleanupIncompleteError(
                "Windows directory removal requires completion.",
                details={"retained_names": [name]},
                cause=failure,
            ) from failure
        finally:
            directory.close()
        try:
            parent.remove_directory(name, expected_identity=identity)
            parent.flush()
        except (OSError, SoAIError) as failure:
            raise FileCleanupIncompleteError(
                "Windows directory removal requires completion.",
                details={"retained_names": [name]},
                cause=failure,
            ) from failure
