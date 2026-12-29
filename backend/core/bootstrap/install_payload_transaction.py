"""SoAI - Atomic managed install payload transaction [backend/core/bootstrap/install_payload_transaction.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import errno
import os
import shutil
from collections.abc import Callable
from contextlib import ExitStack
from typing import TYPE_CHECKING

from core.bootstrap.install_payload import (
    INSTALL_MANIFEST_FILENAME,
    managed_root_entries,
    validate_existing_install_edition,
    validate_installation_source_target,
    write_install_manifest,
)
from core.bootstrap.install_payload_copy import copy_install_entry, install_entry_copy_size
from core.errors.exceptions import ProcessGroupCleanupError
from core.files.temp_files import create_secure_temp_directory
from core.filesystem.atomic_write_primitives import fsync_directory
from core.filesystem.exclusive_rename import (
    exchange_filesystem_entries,
    rename_file_without_replacement,
)
from core.filesystem.file_sync import fsync_install_entry
from core.filesystem.path_coercion import normalize_filesystem_path
from core.filesystem.windows_access_control import copy_windows_discretionary_acl
from core.filesystem.windows_sharing_conflicts import (
    remove_path_with_sharing_retry,
    replace_with_sharing_retry,
)
from core.meta.paths import join_data_abs
from core.platform.os import is_linux

__all__ = (
    "copy_managed_payload",
    "publish_staged_install_entry",
    "replace_install_entry",
)

if TYPE_CHECKING:
    from core.hardware.protocols_storage import StorageManagerProtocol


def copy_managed_payload(
    source: str,
    target: str,
    *,
    reservation_provider: StorageManagerProtocol,
    edition: str,
    product_version: str,
    core_version: str,
    prepare_staging: Callable[[str], None] | None = None,
    complete_installation: Callable[[], None] | None = None,
    rollback_installation: Callable[[], None] | None = None,
) -> None:
    source_root = os.path.abspath(source)
    target_root = os.path.abspath(target)
    same_root = validate_installation_source_target(source_root, target_root)
    validate_existing_install_edition(target_root, edition)
    root_entries = (*managed_root_entries(edition), INSTALL_MANIFEST_FILENAME)
    if same_root:
        payload_completed = False
        cleanup_verified = True
        try:
            if prepare_staging is not None:
                prepare_staging(source_root)
            write_install_manifest(
                target_root,
                source_root,
                reservation_provider=reservation_provider,
                edition=edition,
                product_version=product_version,
                core_version=core_version,
            )
            if complete_installation is not None:
                complete_installation()
            payload_completed = True
        except ProcessGroupCleanupError:
            cleanup_verified = False
            raise
        finally:
            if not payload_completed and cleanup_verified and rollback_installation is not None:
                rollback_installation()
        return
    with ExitStack() as allocation:
        staging = create_secure_temp_directory(
            directory=target_root, prefix=".soai_install_staging."
        )
        allocation.callback(_safe_remove, target_root, staging)
        backup = create_secure_temp_directory(
            directory=target_root, prefix=".soai_install_previous."
        )
        allocation.callback(_safe_remove, target_root, backup)
        required_bytes = _managed_payload_copy_size(source_root, root_entries)
        reservation = reservation_provider.reserve_disk_space(
            path=target_root,
            required_bytes=required_bytes,
            operation="core.bootstrap.install_payload.copy_managed_payload",
            details={
                "source_root": source_root,
                "target_root": target_root,
                "required_bytes": required_bytes,
            },
        )
        allocation.callback(reservation.release)
        original_entries = frozenset(
            path
            for path in (
                *(os.path.join(target_root, entry) for entry in root_entries),
                join_data_abs(target_root, "vendor"),
            )
            if os.path.lexists(path)
        )
        allocation.pop_all()
    cleanup_verified = True
    try:
        payload_completed = False
        try:
            with reservation.claim_write_bytes(required_bytes) as claim:
                _copy_staging_payload(source_root, staging, root_entries)
                if prepare_staging is not None:
                    prepare_staging(staging)
                claim.commit()
            _backup_staged_entries(target_root, backup, staging, root_entries)
            _move_staged_entries(target_root, staging, root_entries)
            write_install_manifest(
                target_root,
                source_root,
                reservation_provider=reservation_provider,
                edition=edition,
                product_version=product_version,
                core_version=core_version,
            )
            if complete_installation is not None:
                complete_installation()
            payload_completed = True
        except ProcessGroupCleanupError as exception:
            cleanup_verified = False

            async def release_verified_reservation() -> None:
                reservation.release()

            exception.owned_cleanup_callbacks.append(release_verified_reservation)
            raise
        finally:
            if not payload_completed and cleanup_verified:
                if rollback_installation is not None:
                    rollback_installation()
                _restore_managed_entries(target_root, backup, root_entries, original_entries)
                _safe_remove(target_root, staging)
                _safe_remove(target_root, backup)
        if os.path.isdir(backup):
            _safe_remove(target_root, backup)
        _safe_remove(target_root, staging)
    finally:
        if cleanup_verified:
            reservation.release()


def _managed_payload_copy_size(
    source_root: str,
    root_entries: tuple[str, ...],
) -> int:
    total_size = 0
    for entry in root_entries:
        total_size += install_entry_copy_size(os.path.join(source_root, entry))
    total_size += install_entry_copy_size(join_data_abs(source_root, "vendor"))
    return total_size


def _copy_staging_payload(
    source: str,
    staging: str,
    root_entries: tuple[str, ...],
) -> None:
    for entry in root_entries:
        source_entry = os.path.join(source, entry)
        if os.path.exists(source_entry):
            copy_install_entry(source_entry, staging)
    vendor_source = join_data_abs(source, "vendor")
    if os.path.exists(vendor_source):
        copy_install_entry(vendor_source, join_data_abs(staging))


def publish_staged_install_entry(
    source_entry: str, target_parent: str, *, staging_root: str
) -> None:
    source_entry = normalize_filesystem_path(source_entry)
    target_parent = normalize_filesystem_path(target_parent)
    target_entry = os.path.join(target_parent, os.path.basename(source_entry))
    if is_linux():
        try:
            if os.path.lexists(target_entry):
                exchange_filesystem_entries(source_entry, target_entry)
            else:
                rename_file_without_replacement(source_entry, target_entry)
        except OSError as exception:
            if exception.errno not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
                raise
        else:
            fsync_directory(target_parent, strict=True)
            fsync_directory(os.path.dirname(source_entry), strict=True)
            return
    replace_install_entry(source_entry, target_parent, staging_root=staging_root)


def replace_install_entry(source_entry: str, target_parent: str, *, staging_root: str) -> None:
    source_entry = normalize_filesystem_path(source_entry)
    target_parent = normalize_filesystem_path(target_parent)
    staging_root = normalize_filesystem_path(staging_root)
    os.makedirs(target_parent, exist_ok=True)
    target_entry = os.path.join(target_parent, os.path.basename(source_entry))
    if os.path.isdir(source_entry) and not os.path.islink(source_entry):
        if os.path.lexists(target_entry) and (
            not os.path.isdir(target_entry) or os.path.islink(target_entry)
        ):
            _safe_remove(target_parent, target_entry)
        os.makedirs(target_entry, exist_ok=True)
        source_names = os.listdir(source_entry)
        for name in source_names:
            replace_install_entry(
                os.path.join(source_entry, name), target_entry, staging_root=staging_root
            )
        for name in os.listdir(target_entry):
            if name not in source_names:
                _safe_remove(target_entry, os.path.join(target_entry, name))
        shutil.copystat(source_entry, target_entry, follow_symlinks=False)
        if os.name == "nt":
            copy_windows_discretionary_acl(source_entry, target_entry)
        fsync_directory(target_entry, strict=True)
        fsync_directory(target_parent, strict=True)
        return
    scratch = create_secure_temp_directory(prefix=".replacement_", directory=staging_root)
    try:
        copy_install_entry(source_entry, scratch)
        staged_entry = os.path.join(scratch, os.path.basename(source_entry))
        fsync_install_entry(staged_entry)
        if os.path.isdir(target_entry) and not os.path.islink(target_entry):
            _safe_remove(target_parent, target_entry)
        replace_with_sharing_retry(staged_entry, target_entry)
        fsync_directory(target_parent, strict=True)
        fsync_directory(scratch, strict=True)
    finally:
        _safe_remove(staging_root, scratch)
        fsync_directory(staging_root, strict=True)


def _backup_staged_entries(
    target: str,
    backup: str,
    staging: str,
    root_entries: tuple[str, ...],
) -> None:
    for entry in root_entries:
        if not os.path.exists(os.path.join(staging, entry)) and entry != INSTALL_MANIFEST_FILENAME:
            continue
        source_entry = os.path.join(target, entry)
        if os.path.exists(source_entry):
            backup_entry = os.path.join(backup, entry)
            os.makedirs(os.path.dirname(backup_entry), exist_ok=True)
            shutil.move(source_entry, backup_entry)
    vendor_source = join_data_abs(target, "vendor")
    if os.path.exists(join_data_abs(staging, "vendor")) and os.path.exists(vendor_source):
        vendor_backup_parent = join_data_abs(backup)
        os.makedirs(vendor_backup_parent, exist_ok=True)
        shutil.move(vendor_source, os.path.join(vendor_backup_parent, "vendor"))


def _move_staged_entries(
    target: str,
    staging: str,
    root_entries: tuple[str, ...],
) -> None:
    for entry in root_entries:
        source_entry = os.path.join(staging, entry)
        if os.path.exists(source_entry):
            shutil.move(source_entry, os.path.join(target, entry))
    vendor_source = join_data_abs(staging, "vendor")
    if os.path.exists(vendor_source):
        vendor_target_parent = join_data_abs(target)
        os.makedirs(vendor_target_parent, exist_ok=True)
        shutil.move(vendor_source, os.path.join(vendor_target_parent, "vendor"))


def _restore_managed_entries(
    target: str,
    backup: str,
    root_entries: tuple[str, ...],
    original_entries: frozenset[str],
) -> None:
    for entry in root_entries:
        target_entry = os.path.join(target, entry)
        backup_entry = os.path.join(backup, entry)
        if target_entry in original_entries and not os.path.lexists(backup_entry):
            continue
        if os.path.lexists(target_entry):
            _safe_remove(target, target_entry)
        if os.path.exists(backup_entry):
            shutil.move(backup_entry, target_entry)
    target_vendor = join_data_abs(target, "vendor")
    if target_vendor in original_entries and not os.path.lexists(join_data_abs(backup, "vendor")):
        return
    if os.path.exists(target_vendor):
        _safe_remove(target, target_vendor)
    backup_vendor = join_data_abs(backup, "vendor")
    if os.path.exists(backup_vendor):
        target_vendor_parent = join_data_abs(target)
        os.makedirs(target_vendor_parent, exist_ok=True)
        shutil.move(backup_vendor, os.path.join(target_vendor_parent, "vendor"))


def _safe_remove(target: str, path: str) -> None:
    target_root = os.path.normcase(os.path.abspath(target))
    candidate = os.path.normcase(os.path.abspath(path))
    if candidate == target_root:
        raise ValueError(f"Refusing to remove install target root: {path}")
    if os.path.commonpath([target_root, candidate]) != target_root:
        raise ValueError(f"Refusing to remove path outside install target: {path}")
    candidate = normalize_filesystem_path(candidate)
    if not os.path.lexists(candidate):
        return
    remove_path_with_sharing_retry(candidate)
