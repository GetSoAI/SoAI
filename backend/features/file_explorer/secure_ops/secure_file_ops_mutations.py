"""SoAI - Secure file ops mutations [backend/features/file_explorer/secure_ops/secure_file_ops_mutations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os
import shutil
import stat
import sys

from core.errors.exceptions import NotFoundError, SecurityError, StateError, ValidationError
from core.files.anchored_directory import (
    ensure_anchored_directory,
    open_anchored_workspace_parent,
    open_anchored_workspace_transfer,
)
from core.files.commit_receipt import FilePublicationUncertainError
from core.files.file_identity import FileIdentity
from core.files.move_errors import DestinationExistsError
from core.files.posix_anchored_directory import PosixAnchoredDirectory
from core.files.windows_anchored_directory import WindowsAnchoredDirectory
from core.files.windows_directory_operations import open_relative_windows_entry
from core.files.windows_entry_publication import publish_windows_entry_handle
from core.files.windows_handle_operations import close_windows_path_resources
from core.files.windows_readonly_deletion import (
    remove_file_with_readonly_support,
    remove_tree_with_readonly_support,
)
from core.filesystem.exclusive_rename import rename_file_without_replacement
from features.file_explorer.secure_ops.secure_copy_mutations import (
    copy_directory,
    copy_file,
)
from features.file_explorer.secure_ops.secure_read_ops import require_source_identity
from features.file_explorer.secure_ops.staged_upload_destination import (
    open_pinned_destination_directory,
)
from features.file_explorer.secure_ops.windows_directory_tree import (
    remove_directory_no_symlinks_windows,
)

__all__ = (
    "copy_directory",
    "copy_file",
    "create_directory",
    "move_entry",
    "remove_directory_recursive",
    "remove_file",
)


def _open_workspace_parent(root_path: str, real_path: str, *, allow_symlinks: bool) -> int:
    parent_path = os.path.dirname(real_path)
    try:
        return open_pinned_destination_directory(
            root_path, parent_path, allow_symlinks=allow_symlinks
        )
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"Directory not found: '{os.path.basename(parent_path)}'.",
            operation="file_explorer.open_directory",
        ) from exception


def create_directory(real_path: str, *, root_path: str, allow_symlinks: bool) -> None:
    if allow_symlinks:
        os.makedirs(real_path, exist_ok=True)
        return
    try:
        ensure_anchored_directory(root_path, real_path)
    except StateError as exception:
        if isinstance(exception.__cause__, NotADirectoryError):
            raise ValidationError(
                "Workspace path contains an entry that is not a directory.",
                operation="file_explorer.create_directory",
            ) from exception
        raise SecurityError(
            "Workspace directory traversal could not be verified.",
            operation="file_explorer.create_directory",
        ) from exception


def remove_file(real_path: str, *, root_path: str, allow_symlinks: bool) -> None:
    if os.name == "nt":
        try:
            if allow_symlinks:
                remove_file_with_readonly_support(real_path)
            else:
                with open_anchored_workspace_parent(root_path, real_path) as (_root, parent):
                    parent.remove_file(os.path.basename(real_path))
                    parent.flush()
        except FileNotFoundError as exception:
            raise NotFoundError(
                f"File not found: '{os.path.basename(real_path)}'.",
                operation="file_explorer.remove_file",
            ) from exception
        except IsADirectoryError as exception:
            raise ValidationError(
                "Target is a directory, not a file.",
            ) from exception
        return
    name = os.path.basename(real_path)
    dir_fd = _open_workspace_parent(root_path, real_path, allow_symlinks=allow_symlinks)
    try:
        if not allow_symlinks:
            st = os.lstat(name, dir_fd=dir_fd)
            if stat.S_ISLNK(st.st_mode):
                raise SecurityError(
                    "Cannot remove symbolic link.",
                    operation="file_explorer.remove_file",
                )
        os.unlink(name, dir_fd=dir_fd)
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"File not found: '{name}'.",
            operation="file_explorer.remove_file",
        ) from exception
    except IsADirectoryError as exception:
        raise ValidationError(
            "Target is a directory, not a file.",
        ) from exception
    finally:
        os.close(dir_fd)


def remove_directory_recursive(real_path: str, *, root_path: str, allow_symlinks: bool) -> None:
    if not os.path.isdir(real_path):
        raise NotFoundError(
            f"Directory not found: '{os.path.basename(real_path)}'.",
            operation="file_explorer.remove_directory",
        )
    if os.name == "nt" and not allow_symlinks:
        remove_directory_no_symlinks_windows(real_path, root_path=root_path)
        return
    if allow_symlinks:
        remove_tree_with_readonly_support(real_path)
        return
    dir_fd = _open_workspace_parent(root_path, real_path, allow_symlinks=False)
    try:
        shutil.rmtree(os.path.basename(real_path), dir_fd=dir_fd)
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"Directory not found: '{os.path.basename(real_path)}'.",
            operation="file_explorer.remove_directory",
        ) from exception
    except NotADirectoryError as exception:
        raise SecurityError(
            "Directory was replaced before deletion.",
            operation="file_explorer.remove_directory",
        ) from exception
    finally:
        os.close(dir_fd)


def move_entry(
    source_path: str,
    destination_path: str,
    *,
    root_path: str,
    allow_symlinks: bool,
    overwrite: bool = False,
    expected_identity: FileIdentity | None = None,
) -> None:
    if not overwrite and os.path.lexists(destination_path):
        raise DestinationExistsError(
            "Destination path already exists.", operation="file_explorer.move_entry"
        )
    published = False
    try:
        if allow_symlinks:
            if expected_identity is not None:
                require_source_identity(source_path, expected_identity)
            if overwrite:
                os.replace(source_path, destination_path)
            else:
                rename_file_without_replacement(source_path, destination_path)
            return
        with open_anchored_workspace_transfer(
            root_path, source_path, destination_path, source_writable=True
        ) as (_root, source_parent, destination_parent):
            source_name, destination_name = os.path.basename(source_path), os.path.basename(
                destination_path
            )
            if isinstance(source_parent, PosixAnchoredDirectory) and isinstance(
                destination_parent, PosixAnchoredDirectory
            ):
                source_stat = os.stat(
                    source_name, dir_fd=source_parent.descriptor, follow_symlinks=False
                )
                if stat.S_ISLNK(source_stat.st_mode):
                    raise SecurityError("Cannot move symbolic link.")
                if expected_identity is not None:
                    require_source_identity(
                        source_name, expected_identity, directory=source_parent.descriptor
                    )
                if overwrite and stat.S_ISREG(source_stat.st_mode):
                    os.replace(
                        source_name,
                        destination_name,
                        src_dir_fd=source_parent.descriptor,
                        dst_dir_fd=destination_parent.descriptor,
                    )
                else:
                    rename_file_without_replacement(
                        source_name,
                        destination_name,
                        source_dir_fd=source_parent.descriptor,
                        destination_dir_fd=destination_parent.descriptor,
                    )
            elif isinstance(source_parent, WindowsAnchoredDirectory) and isinstance(
                destination_parent, WindowsAnchoredDirectory
            ):
                directory = os.path.isdir(source_path)
                handle = open_relative_windows_entry(
                    source_parent.native_handle, source_name, directory=directory, delete=True
                )
                try:
                    if expected_identity is not None:
                        require_source_identity(source_path, expected_identity)
                    publish_windows_entry_handle(
                        handle,
                        destination_parent.native_handle,
                        destination_name,
                        overwrite=overwrite and not directory,
                    )
                    published = True
                finally:
                    close_windows_path_resources(
                        [handle], leaf_file_descriptor=-1, primary_exception=sys.exception()
                    )
            else:
                raise StateError("Move requires compatible native workspace authorities.")
            published = True
            source_parent.flush()
            destination_parent.flush()
    except (OSError, StateError) as exception:
        if published:
            raise FilePublicationUncertainError(
                "Moved entry publication requires verification.", cause=exception
            ) from exception
        if isinstance(exception, FileExistsError):
            raise DestinationExistsError(
                "Destination path already exists.", operation="file_explorer.move_entry"
            ) from exception
        if isinstance(exception, FileNotFoundError):
            raise NotFoundError(
                "Source or destination parent not found.", operation="file_explorer.move_entry"
            ) from exception
        if isinstance(exception, OSError) and exception.errno == errno.EXDEV:
            raise ValidationError(
                "Cross-device moves are not supported. Copy the entry and delete the source.",
                operation="file_explorer.move_entry",
            ) from exception
        if isinstance(exception, StateError):
            raise SecurityError(
                "Move workspace traversal could not be verified.", cause=exception
            ) from exception
        raise
