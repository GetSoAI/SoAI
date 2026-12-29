"""SoAI - Preserve accepted Windows installation support files [backend/core/bootstrap/windows_installation_support.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import stat
from contextlib import ExitStack
from typing import TYPE_CHECKING

from core.bootstrap.install_payload_copy import copy_install_entry, install_entry_copy_size
from core.bootstrap.install_target_windows import (
    validate_windows_install_target,
)
from core.errors.exceptions import ConflictError, ValidationError
from core.files.windows_managed_path_handles import retain_windows_path_ancestors
from core.files.windows_reparse_points import is_windows_reparse_point
from core.filesystem.file_sync import fsync_install_entry
from core.filesystem.path_coercion import normalize_filesystem_path

__all__ = ("stage_windows_installation_support",)

if TYPE_CHECKING:
    from core.hardware.protocols_storage import StorageManagerProtocol


def stage_windows_installation_support(
    installed_root: str,
    staging_root: str,
    reservation_provider: StorageManagerProtocol,
) -> None:
    if os.path.normcase(os.path.abspath(installed_root)) == os.path.normcase(
        os.path.abspath(staging_root)
    ):
        return
    source = os.path.join(installed_root, "installer-support")
    if not os.path.lexists(normalize_filesystem_path(source)):
        return
    validate_windows_install_target(source, create=False)
    with ExitStack() as resources:
        retain_windows_path_ancestors(source, resources)
        retained_files = tuple(
            os.path.join(source, name)
            for name in sorted(os.listdir(normalize_filesystem_path(source)))
            if name.casefold().startswith("install-diagnostics-")
            and name.casefold().endswith(".zip")
        )
        destination = os.path.join(staging_root, "installer-support")
        worker = os.path.join(source, "UninstallWorker.exe")
        if os.path.lexists(normalize_filesystem_path(worker)) and not os.path.lexists(
            normalize_filesystem_path(os.path.join(destination, "UninstallWorker.exe"))
        ):
            retained_files += (worker,)
        if not retained_files:
            return
        for retained_file in retained_files:
            attributes = os.stat(normalize_filesystem_path(retained_file), follow_symlinks=False)
            if not stat.S_ISREG(attributes.st_mode) or is_windows_reparse_point(attributes):
                raise ValidationError(
                    "Retained Windows installer support must contain regular files."
                )
        validate_windows_install_target(destination)
        retain_windows_path_ancestors(destination, resources)
        for retained_file in retained_files:
            target = os.path.join(destination, os.path.basename(retained_file))
            if os.path.lexists(normalize_filesystem_path(target)):
                raise ConflictError(
                    "Incoming application files conflict with retained Windows installation support."
                )
        required_bytes = sum(
            install_entry_copy_size(retained_file) for retained_file in retained_files
        )
        with (
            reservation_provider.reserve_disk_space(
                path=destination,
                required_bytes=required_bytes,
                operation="core.bootstrap.install_windows.stage_support",
                details={"retained_file_count": len(retained_files)},
            ) as reservation,
            reservation.claim_write_bytes(required_bytes) as claim,
        ):
            for retained_file in retained_files:
                copy_install_entry(retained_file, destination)
            fsync_install_entry(destination)
            claim.commit()
