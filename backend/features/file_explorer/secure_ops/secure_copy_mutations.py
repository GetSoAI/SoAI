"""SoAI - Secure copy mutations [backend/features/file_explorer/secure_ops/secure_copy_mutations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING

from core.errors.exceptions import NotFoundError, SecurityError, ValidationError
from core.files.descriptor_copy import copy_descriptor_snapshot
from core.files.file_identity import FileIdentity
from core.files.move_errors import DestinationExistsError
from core.filesystem.open_files import open_binary
from features.file_explorer.secure_ops.copy_error_coercion import (
    raise_copy_directory_exception,
    raise_copy_file_exception,
)
from features.file_explorer.secure_ops.copy_temp_directory import (
    allocate_copy_temp_directory,
)
from features.file_explorer.secure_ops.link_checks import (
    is_linkish_path,
)
from features.file_explorer.secure_ops.posix_copy_ops import (
    copy_directory_no_symlinks_posix,
)
from features.file_explorer.secure_ops.posix_file_copy import copy_file_no_symlinks_posix
from features.file_explorer.secure_ops.windows_copy_ops import copy_file_no_symlinks_windows
from features.file_explorer.secure_ops.windows_directory_tree import (
    copy_directory_no_symlinks_windows,
)

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = (
    "copy_directory",
    "copy_file",
)


def _require_destination_parent_directory(destination_path: str, *, operation: str) -> None:
    parent_dir = os.path.dirname(destination_path) or "."
    if os.path.isdir(parent_dir):
        return
    if os.path.exists(parent_dir):
        raise ValidationError(
            "Destination parent path is not a directory.",
            operation=operation,
        )
    raise NotFoundError(
        "Destination parent directory does not exist.",
        operation=operation,
    )


def _copy_file_no_overwrite(
    source_path: str,
    destination_path: str,
    *,
    follow_symlinks: bool,
    write_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> None:
    with (
        open_binary(source_path, mode="rb", nonblocking=True) as source_stream,
        open_binary(destination_path, mode="xb") as dest_stream,
    ):
        copy_descriptor_snapshot(
            source_stream,
            dest_stream,
            FileIdentity.from_stat(os.fstat(source_stream.fileno())),
            reservation=write_reservation,
        )
    shutil.copystat(source_path, destination_path, follow_symlinks=follow_symlinks)


def _commit_temp_file_no_overwrite(temp_file_path: str, destination_path: str) -> None:
    if os.name == "nt":
        os.rename(temp_file_path, destination_path)
        return
    os.link(temp_file_path, destination_path)
    os.unlink(temp_file_path)


def _copy_file_for_copytree(
    source_path: str,
    destination_path: str,
    *,
    follow_symlinks: bool,
    write_reservation: DiskSpaceReservationLeaseProtocol | None,
) -> str:
    _copy_file_no_overwrite(
        source_path,
        destination_path,
        follow_symlinks=follow_symlinks,
        write_reservation=write_reservation,
    )
    return destination_path


def copy_file(
    source_path: str,
    destination_path: str,
    *,
    root_path: str,
    allow_symlinks: bool,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
    overwrite: bool = False,
) -> None:
    if not overwrite and os.path.lexists(destination_path):
        raise DestinationExistsError(
            "Destination path already exists.",
            operation="file_explorer.copy_file",
        )
    _require_destination_parent_directory(
        destination_path,
        operation="file_explorer.copy_file",
    )
    if not allow_symlinks and os.path.islink(source_path):
        raise SecurityError(
            "Cannot copy symbolic link.",
            operation="file_explorer.copy_file",
        )
    if not os.path.isfile(source_path):
        raise NotFoundError(
            f"Source file not found: '{os.path.basename(source_path)}'.",
            operation="file_explorer.copy_file",
        )
    temp_path = ""
    try:
        if os.name == "nt" and not allow_symlinks:
            copy_file_no_symlinks_windows(
                source_path,
                destination_path,
                root_path=root_path,
                write_reservation=write_reservation,
                overwrite=overwrite,
            )
            return
        if os.name != "nt" and not allow_symlinks:
            copy_file_no_symlinks_posix(
                source_path,
                destination_path,
                root_path=root_path,
                write_reservation=write_reservation,
                overwrite=overwrite,
            )
            return
        temp_path = allocate_copy_temp_directory(
            destination_path,
            operation="file_explorer.copy_file",
            mode=0o700,
        )
        temp_file_path = os.path.join(temp_path, os.path.basename(destination_path))
        _copy_file_no_overwrite(
            source_path,
            temp_file_path,
            follow_symlinks=allow_symlinks,
            write_reservation=write_reservation,
        )
        if overwrite:
            os.replace(temp_file_path, destination_path)
        else:
            _commit_temp_file_no_overwrite(temp_file_path, destination_path)
    except OSError as exception:
        raise_copy_file_exception(
            exception,
            source_path=source_path,
            operation="file_explorer.copy_file",
        )
    finally:
        if temp_path and os.path.lexists(temp_path):
            shutil.rmtree(temp_path)


def copy_directory(
    source_path: str,
    destination_path: str,
    *,
    root_path: str,
    allow_symlinks: bool,
    write_reservation: DiskSpaceReservationLeaseProtocol | None = None,
) -> None:
    if os.path.lexists(destination_path):
        raise DestinationExistsError(
            "Destination path already exists.",
            operation="file_explorer.copy_directory",
        )
    _require_destination_parent_directory(
        destination_path,
        operation="file_explorer.copy_directory",
    )
    if not os.path.isdir(source_path):
        raise NotFoundError(
            f"Source directory not found: '{os.path.basename(source_path)}'.",
            operation="file_explorer.copy_directory",
        )
    if os.name == "nt" and not allow_symlinks:
        if is_linkish_path(source_path):
            raise SecurityError(
                "Cannot copy symbolic link.",
                operation="file_explorer.copy_directory",
            )
        try:
            copy_directory_no_symlinks_windows(
                source_path,
                destination_path,
                root_path=root_path,
                write_reservation=write_reservation,
            )
        except OSError as exception:
            raise_copy_directory_exception(
                exception,
                operation="file_explorer.copy_directory",
                not_found_message="Source or destination parent not found.",
            )
        return
    if os.name != "nt" and not allow_symlinks:
        if os.path.islink(source_path):
            raise SecurityError(
                "Cannot copy symbolic link.",
                operation="file_explorer.copy_directory",
            )
        copy_directory_no_symlinks_posix(
            source_path,
            destination_path,
            root_path=root_path,
            write_reservation=write_reservation,
        )
        return
    try:
        shutil.copytree(
            source_path,
            destination_path,
            symlinks=allow_symlinks,
            copy_function=lambda source_file, destination_file: _copy_file_for_copytree(
                source_file,
                destination_file,
                follow_symlinks=allow_symlinks,
                write_reservation=write_reservation,
            ),
        )
    except OSError as exception:
        raise_copy_directory_exception(
            exception,
            operation="file_explorer.copy_directory",
            not_found_message=(f"Source directory not found: '{os.path.basename(source_path)}'."),
        )
