"""SoAI - POSIX file copy publication for secure file explorer mutations [backend/features/file_explorer/secure_ops/posix_file_copy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING

from core.errors.exceptions import (
    NotFoundError,
    SecurityError,
    SoAIError,
    StateError,
    ValidationError,
)
from core.files.anchored_directory import (
    open_anchored_workspace_transfer,
    require_anchored_directory_identity,
)
from core.files.descriptor_copy import copy_descriptor_snapshot
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.move_errors import DestinationExistsError
from core.files.posix_anchored_directory import PosixAnchoredDirectory
from core.files.secure_open_flags import secure_read_only_open_flags
from core.filesystem.descriptor_io import open_descriptor
from core.filesystem.exclusive_rename import rename_file_without_replacement
from features.file_explorer.secure_ops.copy_error_coercion import (
    raise_copy_file_exception,
)
from features.file_explorer.secure_ops.link_checks import is_no_symlink_open_error

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = ("copy_file_no_symlinks_posix", "copy_file_from_directory_descriptor")


@contextmanager
def copy_file_descriptor_to_entry(
    source_descriptor: int,
    *,
    destination_path: str,
    destination_stat: os.stat_result,
    destination_directory: int,
    write_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> Generator[FileIdentity, None, None]:
    destination_descriptor = -1
    copy_completed = False
    try:
        open_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        destination_descriptor = open_descriptor(
            destination_path,
            open_flags,
            int(destination_stat.st_mode) & 0o777,
            dir_fd=destination_directory,
        )
        with (
            os.fdopen(source_descriptor, "rb", closefd=False) as source_stream,
            os.fdopen(
                destination_descriptor,
                "wb",
                closefd=False,
            ) as dest_stream,
        ):
            copy_descriptor_snapshot(
                source_stream,
                dest_stream,
                FileIdentity.from_stat(destination_stat),
                reservation=write_reservation,
            )
            os.fchmod(destination_descriptor, int(destination_stat.st_mode) & 0o777)
            os.utime(
                destination_descriptor,
                ns=(
                    int(destination_stat.st_atime_ns),
                    int(destination_stat.st_mtime_ns),
                ),
            )
            os.fsync(destination_descriptor)
        copy_completed = True
        yield FileIdentity.from_stat(os.fstat(destination_descriptor))
    finally:
        try:
            if destination_descriptor >= 0 and not copy_completed:
                directory = PosixAnchoredDirectory(destination_directory)
                directory.remove_file(
                    destination_path,
                    expected_identity=FileIdentity.from_stat(os.fstat(destination_descriptor)),
                )
        finally:
            if destination_descriptor >= 0:
                os.close(destination_descriptor)


def copy_file_no_symlinks_posix(
    source_path: str,
    destination_path: str,
    *,
    root_path: str,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
    overwrite: bool = False,
) -> None:
    published = False
    try:
        with (
            open_anchored_workspace_transfer(root_path, source_path, destination_path) as (
                root,
                source_parent,
                destination_parent,
            ),
            ExitStack() as staging,
        ):
            if not isinstance(source_parent, PosixAnchoredDirectory) or not isinstance(
                destination_parent, PosixAnchoredDirectory
            ):
                raise StateError("POSIX copy requires one anchored workspace authority.")
            source = open_descriptor(
                os.path.basename(source_path),
                secure_read_only_open_flags(directory=False),
                dir_fd=source_parent.descriptor,
            )
            temporary: tuple[str, FileIdentity] | None = None
            try:
                information = os.fstat(source)
                if not stat.S_ISREG(information.st_mode):
                    raise ValidationError(
                        "Unsupported source file type.", operation="file_explorer.copy_file"
                    )
                temporary_name = f".copying_{os.urandom(16).hex()}"
                temporary_identity = staging.enter_context(
                    copy_file_descriptor_to_entry(
                        source,
                        destination_path=temporary_name,
                        destination_stat=information,
                        destination_directory=destination_parent.descriptor,
                        write_reservation=write_reservation,
                    )
                )
                temporary = (temporary_name, temporary_identity)
                for path, directory in (
                    (root_path, root),
                    (os.path.dirname(source_path), source_parent),
                    (os.path.dirname(destination_path), destination_parent),
                ):
                    require_anchored_directory_identity(path, directory.identity)
                destination_parent.require_file_identity(temporary_name, temporary_identity)
                if overwrite:
                    os.replace(
                        temporary_name,
                        os.path.basename(destination_path),
                        src_dir_fd=destination_parent.descriptor,
                        dst_dir_fd=destination_parent.descriptor,
                    )
                else:
                    rename_file_without_replacement(
                        temporary_name,
                        os.path.basename(destination_path),
                        source_dir_fd=destination_parent.descriptor,
                        destination_dir_fd=destination_parent.descriptor,
                    )
                temporary = None
                published = True
                destination_parent.require_file_identity(
                    os.path.basename(destination_path), temporary_identity
                )
                destination_parent.flush()
            finally:
                try:
                    if temporary is not None:
                        destination_parent.remove_file(temporary[0], expected_identity=temporary[1])
                finally:
                    close_file_descriptor_stack([source], primary_exception=sys.exception())
    except (OSError, SoAIError) as exception:
        if not published and isinstance(exception, OSError) and is_no_symlink_open_error(exception):
            raise SecurityError(
                "Cannot copy symbolic link.", operation="file_explorer.copy_file"
            ) from exception
        raise_copy_file_exception(
            exception,
            source_path=source_path,
            operation="file_explorer.copy_file",
            published=published,
        )


def copy_file_from_directory_descriptor(
    source_directory: int,
    *,
    filename: str,
    destination_path: str,
    destination_directory: int,
    write_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> None:
    source_descriptor = -1
    try:
        source_descriptor = open_descriptor(
            filename, secure_read_only_open_flags(directory=False), dir_fd=source_directory
        )
        source_information = os.fstat(source_descriptor)
        if not stat.S_ISREG(source_information.st_mode):
            raise ValidationError(
                "Unsupported source file type.",
                operation="file_explorer.copy_directory",
            )
        try:
            with copy_file_descriptor_to_entry(
                source_descriptor,
                destination_path=destination_path,
                destination_stat=source_information,
                destination_directory=destination_directory,
                write_reservation=write_reservation,
            ) as identity:
                PosixAnchoredDirectory(destination_directory).require_file_identity(
                    destination_path, identity
                )
        except FileNotFoundError as exception:
            raise NotFoundError(
                "Destination parent directory does not exist.",
                operation="file_explorer.copy_directory",
            ) from exception
    except FileNotFoundError as exception:
        raise NotFoundError(
            f"Source file not found: '{filename}'.",
            operation="file_explorer.copy_directory",
        ) from exception
    except FileExistsError as exception:
        raise DestinationExistsError(
            "Destination path already exists.",
            operation="file_explorer.copy_directory",
        ) from exception
    except OSError as exception:
        if is_no_symlink_open_error(exception):
            raise SecurityError(
                "Cannot copy symbolic link.",
                operation="file_explorer.copy_directory",
            ) from exception
        raise StateError(
            "Failed to open source file for directory copy.",
            operation="file_explorer.copy_directory",
        ) from exception
    finally:
        if source_descriptor >= 0:
            os.close(source_descriptor)
