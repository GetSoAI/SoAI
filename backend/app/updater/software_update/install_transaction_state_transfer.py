"""SoAI - Snapshot and restore configured update destinations [backend/app/updater/software_update/install_transaction_state_transfer.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from app.backup.backup_removal import sync_remove_tree_no_symlinks
from app.updater.software_update.activation_state import (
    ACTIVATION_IDENTITY_FILENAME,
    read_update_activation_identity,
)
from app.updater.software_update.install_transaction_inventory import installed_original_path
from app.updater.software_update.install_transaction_persisted_state import (
    PERSISTED_STATE_DIRECTORY,
    PersistedUpdateState,
    persisted_directory_staging,
)
from app.updater.software_update.install_transaction_state import (
    MANAGED_INSTALL_METADATA_RELATIVE_COMPONENTS,
    MANAGED_ROLLBACK_DIR,
    UpdateTransactionPaths,
    is_preserved_top_level_item,
)
from core.bootstrap.install_payload_copy import copy_install_entry
from core.bootstrap.install_payload_transaction import replace_install_entry
from core.bootstrap.windows_product_registration import synchronize_windows_product_version
from core.errors.exceptions import StateError
from core.filesystem.atomic_write_primitives import fsync_directory
from core.filesystem.install_tree_sync import fsync_install_tree

__all__ = (
    "remove_candidate_application_roots",
    "restore_application_update_state",
    "copy_persisted_update_state",
    "install_persisted_update_directories",
    "restore_persisted_update_state",
)


def remove_candidate_application_roots(
    *,
    base_path: str,
    top_level_ignore_patterns: tuple[str, ...],
    replacement_roots: tuple[str, ...] | None,
    rollback_old_path: str,
) -> None:
    for item_name in os.listdir(base_path) if replacement_roots is None else replacement_roots:
        if (item_name,) == MANAGED_INSTALL_METADATA_RELATIVE_COMPONENTS:
            continue
        if is_preserved_top_level_item(item_name, top_level_ignore_patterns):
            continue
        if os.path.lexists(os.path.join(rollback_old_path, item_name)):
            continue
        sync_remove_tree_no_symlinks(os.path.join(base_path, item_name))


def restore_application_update_state(
    paths: UpdateTransactionPaths, *, persisted_state_present: bool
) -> None:
    if os.path.isfile(os.path.join(paths.transaction_path, ACTIVATION_IDENTITY_FILENAME)):
        identity = read_update_activation_identity(paths)
        if identity.edition == "soai-core":
            synchronize_windows_product_version(
                paths.base_path, product_version=identity.from_version
            )
    for item_name in os.listdir(paths.rollback_old_path):
        if item_name == MANAGED_ROLLBACK_DIR or (
            persisted_state_present and item_name == PERSISTED_STATE_DIRECTORY
        ):
            continue
        source_item = os.path.join(paths.rollback_old_path, item_name)
        destination_item = os.path.join(paths.base_path, item_name)
        replace_install_entry(source_item, paths.base_path, staging_root=paths.transaction_path)
        fsync_install_tree(destination_item)


def copy_persisted_update_state(
    paths: UpdateTransactionPaths,
    state: PersistedUpdateState,
    *,
    retained_installation_root: str | None = None,
) -> None:
    for slot in state.original_entries:
        source = installed_original_path(
            paths, slot, state, retained_installation_root=retained_installation_root
        )
        destination = os.path.join(paths.rollback_old_path, *slot.split("/"))
        copy_install_entry(source, os.path.dirname(destination))


def _replace_directory(
    paths: UpdateTransactionPaths, slot: str, source: str, destination: str
) -> None:
    if os.path.basename(source) != os.path.basename(destination):
        raise StateError("Update directory source does not match its destination name.")
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    staging = persisted_directory_staging(paths, slot, destination)
    if os.path.lexists(staging):
        sync_remove_tree_no_symlinks(staging)
    os.mkdir(staging, mode=0o700)
    fsync_directory(os.path.dirname(staging), strict=True)
    try:
        replace_install_entry(source, os.path.dirname(destination), staging_root=staging)
    finally:
        sync_remove_tree_no_symlinks(staging)
        fsync_directory(os.path.dirname(staging), strict=True)


def install_persisted_update_directories(
    paths: UpdateTransactionPaths,
    state: PersistedUpdateState,
    staged_directories: dict[str, str],
) -> None:
    if any(destination not in state.directory_destinations for destination in staged_directories):
        raise StateError("Update directory installation is outside the rollback inventory.")
    for slot, destination in state.destinations.items():
        source = staged_directories.get(destination)
        if source is not None:
            _replace_directory(paths, slot, source, destination)


def restore_persisted_update_state(
    paths: UpdateTransactionPaths, state: PersistedUpdateState
) -> None:
    for slot, destination in state.destinations.items():
        if slot in state.original_entries:
            source = os.path.join(paths.rollback_old_path, *slot.split("/"))
            if destination in state.directory_destinations:
                _replace_directory(paths, slot, source, destination)
            else:
                if os.path.isdir(destination):
                    sync_remove_tree_no_symlinks(destination)
                copy_install_entry(source, os.path.dirname(destination))
            fsync_install_tree(destination)
        elif os.path.lexists(destination):
            sync_remove_tree_no_symlinks(destination)
        if destination in state.directory_destinations and slot not in state.original_entries:
            staging = persisted_directory_staging(paths, slot, destination)
            if os.path.lexists(staging):
                sync_remove_tree_no_symlinks(staging)
        parent = os.path.dirname(destination)
        if os.path.isdir(parent):
            fsync_directory(parent, strict=True)
    for parent in sorted(state.absent_parents, key=len, reverse=True):
        if os.path.isdir(parent) and not os.listdir(parent):
            os.rmdir(parent)
            fsync_directory(os.path.dirname(parent), strict=True)
