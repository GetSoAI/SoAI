"""SoAI - Handle-anchored Windows file copying and exclusive publication [backend/features/file_explorer/secure_ops/windows_copy_ops.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import secrets
import sys
from typing import TYPE_CHECKING

from core.errors.exceptions import SoAIError, StateError
from core.files.anchored_directory import open_anchored_workspace_transfer
from core.files.commit_receipt import FileCleanupIncompleteError, FilePublicationUncertainError
from core.files.content_errors import FileContentChangedError
from core.files.descriptor_copy import copy_descriptor_snapshot
from core.files.file_identity import FileIdentity
from core.files.managed_storage_traversal import close_file_descriptor_stack
from core.files.windows_anchored_directory import WindowsAnchoredDirectory
from core.files.windows_entry_deletion import mark_windows_entry_handle_for_deletion
from core.files.windows_file_metadata import copy_windows_handle_metadata
from core.files.windows_handle_operations import windows_handle_from_descriptor

if TYPE_CHECKING:
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

__all__ = ("copy_file_no_symlinks_windows", "copy_windows_file_descriptor")


def copy_file_no_symlinks_windows(
    source_path: str,
    destination_path: str,
    *,
    root_path: str,
    write_reservation: DiskSpaceReservationLeaseProtocol | None,
    overwrite: bool = False,
) -> None:
    with open_anchored_workspace_transfer(root_path, source_path, destination_path) as (
        _root,
        source_parent,
        destination_parent,
    ):
        if not isinstance(source_parent, WindowsAnchoredDirectory) or not isinstance(
            destination_parent, WindowsAnchoredDirectory
        ):
            raise StateError("Windows copy requires one anchored workspace authority.")
        source = source_parent.open_file(os.path.basename(source_path))
        try:
            copy_windows_file_descriptor(
                source,
                destination_parent,
                os.path.basename(destination_path),
                write_reservation,
                overwrite=overwrite,
            )
        finally:
            close_file_descriptor_stack([source], primary_exception=sys.exception())


def copy_windows_file_descriptor(
    source: int,
    parent: WindowsAnchoredDirectory,
    destination: str,
    reservation: DiskSpaceReservationLeaseProtocol | None,
    *,
    overwrite: bool = False,
) -> None:
    snapshot = FileIdentity.from_stat(os.fstat(source))
    descriptor = -1
    name = ""
    for _attempt in range(10):
        name = f".copying_{secrets.token_hex(16)}"
        try:
            descriptor = parent.open_file(name, create=True, delete=True)
            break
        except FileExistsError:
            continue
    if descriptor < 0:
        raise StateError("Windows copy staging could not acquire an exclusive file.")
    published = False
    try:
        with (
            os.fdopen(source, "rb", closefd=False) as origin,
            os.fdopen(descriptor, "wb", closefd=False) as target,
        ):
            copy_descriptor_snapshot(origin, target, snapshot, reservation=reservation)
        copy_windows_handle_metadata(
            windows_handle_from_descriptor(source), windows_handle_from_descriptor(descriptor)
        )
        if not snapshot.matches_descriptor_snapshot(FileIdentity.from_stat(os.fstat(source))):
            raise FileContentChangedError("The source changed during the Windows file copy.")
        os.fsync(descriptor)
        parent.publish_file_descriptor(descriptor, destination, overwrite=overwrite)
        published = True
        parent.flush()
    except (OSError, SoAIError) as failure:
        if published:
            raise FilePublicationUncertainError(
                "Windows copy publication could not be flushed.", cause=failure
            ) from failure
        raise
    finally:
        primary = sys.exception()
        try:
            if not published:
                try:
                    mark_windows_entry_handle_for_deletion(
                        windows_handle_from_descriptor(descriptor)
                    )
                except (OSError, SoAIError) as failure:
                    raise FileCleanupIncompleteError(
                        "Windows copy staging requires cleanup.",
                        details={"retained_names": [name]},
                        cause=primary or failure,
                    ) from failure
        finally:
            close_file_descriptor_stack([descriptor], primary_exception=sys.exception())
