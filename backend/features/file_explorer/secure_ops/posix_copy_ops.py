"""SoAI - POSIX copy operations for secure file explorer mutations [backend/features/file_explorer/secure_ops/posix_copy_ops.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
from contextlib import ExitStack
from typing import TYPE_CHECKING

from core.errors.exceptions import (
    SecurityError,
    SoAIError,
    StateError,
)
from core.files.anchored_directory import (
    open_anchored_workspace_transfer,
    require_anchored_directory_identity,
)
from core.files.commit_receipt import FileCleanupIncompleteError
from core.files.managed_file_deletion import clear_managed_directory_descriptor
from core.files.posix_anchored_directory import PosixAnchoredDirectory
from features.file_explorer.secure_ops.copy_error_coercion import (
    raise_copy_directory_exception,
)
from features.file_explorer.secure_ops.posix_copy_metadata import copy_directory_metadata
from features.file_explorer.secure_ops.posix_file_copy import copy_file_from_directory_descriptor

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = ("copy_directory_no_symlinks_posix",)


def copy_directory_no_symlinks_posix(
    source_path: str,
    destination_path: str,
    *,
    root_path: str,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
) -> None:
    published = False
    try:
        with ExitStack() as ownership:
            root, source_parent, destination_parent = ownership.enter_context(
                open_anchored_workspace_transfer(root_path, source_path, destination_path)
            )
            if not isinstance(source_parent, PosixAnchoredDirectory) or not isinstance(
                destination_parent, PosixAnchoredDirectory
            ):
                raise StateError("POSIX copy requires one anchored workspace authority.")
            source = source_parent.open_directory(os.path.basename(source_path))
            ownership.callback(source.close)
            temporary_name = f".copying_{os.urandom(16).hex()}"
            temporary = destination_parent.create_directory(temporary_name)
            ownership.callback(temporary.close)
            try:
                for traversed_path, directories, files, source_descriptor in os.fwalk(
                    ".",
                    follow_symlinks=False,
                    dir_fd=source.descriptor,
                ):
                    relative = os.path.relpath(traversed_path, ".")
                    with ExitStack() as traversal:
                        destination = temporary
                        for component in (() if relative == "." else relative.split(os.sep)):
                            destination = destination.open_directory(component)
                            traversal.callback(destination.close)
                        for name in (*directories, *files):
                            if stat.S_ISLNK(os.lstat(name, dir_fd=source_descriptor).st_mode):
                                raise SecurityError(
                                    "Cannot copy directory containing symlink.",
                                    operation="file_explorer.copy_directory",
                                )
                        for name in directories:
                            child = destination.create_directory(name)
                            child.close()
                        for name in files:
                            copy_file_from_directory_descriptor(
                                source_descriptor,
                                filename=name,
                                destination_path=name,
                                destination_directory=destination.descriptor,
                                write_reservation=write_reservation,
                            )
                for traversed_path, _, _, source_descriptor in os.fwalk(
                    ".",
                    topdown=False,
                    follow_symlinks=False,
                    dir_fd=source.descriptor,
                ):
                    relative = os.path.relpath(traversed_path, ".")
                    with ExitStack() as traversal:
                        destination = temporary
                        for component in (() if relative == "." else relative.split(os.sep)):
                            destination = destination.open_directory(component)
                            traversal.callback(destination.close)
                        copy_directory_metadata(source_descriptor, destination.descriptor)
                        destination.flush()
                for path, directory in (
                    (root_path, root),
                    (os.path.dirname(source_path), source_parent),
                    (source_path, source),
                    (os.path.dirname(destination_path), destination_parent),
                    (os.path.join(os.path.dirname(destination_path), temporary_name), temporary),
                ):
                    require_anchored_directory_identity(path, directory.identity)
                destination_parent.publish_directory(
                    temporary_name, os.path.basename(destination_path)
                )
                published = True
                require_anchored_directory_identity(destination_path, temporary.identity)
                destination_parent.flush()
            finally:
                if not published:
                    try:
                        clear_managed_directory_descriptor(temporary.descriptor)
                        destination_parent.remove_directory(
                            temporary_name, expected_identity=temporary.identity
                        )
                    except (OSError, SoAIError) as failure:
                        raise FileCleanupIncompleteError(
                            "Directory copy staging requires cleanup.",
                            details={"retained_names": [temporary_name]},
                            cause=failure,
                        ) from failure
    except (OSError, SoAIError) as exception:
        raise_copy_directory_exception(
            exception,
            operation="file_explorer.copy_directory",
            not_found_message="Source or destination parent not found.",
            published=published,
        )
