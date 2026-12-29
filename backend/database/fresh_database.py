"""SoAI - Verified fresh-install database creation [backend/database/fresh_database.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Sequence

from core.bootstrap.config_scalars import read_yaml_scalar_keys
from core.bootstrap.launcher_config import is_fresh_core_archive_initialization
from core.bootstrap.lock import acquire_interprocess_lock
from core.config.path_resolution import resolve_default_config_schema_path
from core.filesystem.atomic_write_names import atomic_temporary_path
from core.filesystem.atomic_write_primitives import (
    cleanup_temp_file_on_failure,
    ensure_parent_directory,
    fsync_directory,
)
from core.filesystem.exclusive_rename import rename_file_without_replacement
from core.filesystem.file_sync import fsync_install_entry
from core.meta.paths import get_config_yaml_path, get_database_path, join_data_abs
from core.sqlite.connections import connect_existing_sqlite_file
from core.sqlite.file_permissions import secure_sqlite_file_permissions
from core.sqlite.policy import SQLITE_BASE_PRAGMAS, configure_sqlite_connection
from core.tasks.type_catalog import TaskTypeCatalog, build_base_task_catalog
from database.schema_creation import sync_create_database_schema

__all__ = ("create_fresh_core_archive_database", "create_fresh_installation_database")

_PRIVATE_DATABASE_MODE = 0o700


def create_fresh_core_archive_database(base_dir: str, arguments: Sequence[str]) -> None:
    if not is_fresh_core_archive_initialization(base_dir, arguments):
        return
    archive_paths = {
        "SYSTEM.PATHS.SYSTEM_DATA": "data",
        "SYSTEM.PATHS.LOCKS": "locks",
        "SYSTEM.PATHS.SYSTEM_ENCRYPTION_KEY": "secret.key",
        "DATA.DATABASE.PATHS.SYSTEM_DB": "database/soai.db",
    }
    default_config_path = resolve_default_config_schema_path(get_config_yaml_path(base_dir))
    if read_yaml_scalar_keys(default_config_path, keys=tuple(archive_paths)) != archive_paths:
        return
    create_fresh_installation_database(
        get_database_path(base_dir),
        lock_path=join_data_abs(base_dir, "locks", "soai.db_upgrade.lock"),
        task_catalog=build_base_task_catalog(),
    )


def _build_private_database(private_path: str, task_catalog: TaskTypeCatalog) -> None:
    secure_sqlite_file_permissions(private_path, create_missing=True)
    connection = connect_existing_sqlite_file(private_path, read_only=False, timeout=60.0)
    try:
        configure_sqlite_connection(connection, SQLITE_BASE_PRAGMAS)
        sync_create_database_schema(connection, task_catalog)
    finally:
        connection.close()
    fsync_install_entry(private_path)


def create_fresh_installation_database(
    db_path: str, *, lock_path: str, task_catalog: TaskTypeCatalog
) -> bool:
    with acquire_interprocess_lock(lock_path, timeout_sec=60.0):
        if os.path.lexists(db_path):
            return False
        ensure_parent_directory(db_path, mode=_PRIVATE_DATABASE_MODE)
        private_path = atomic_temporary_path(db_path, partial=True)
        published = False
        try:
            _build_private_database(private_path, task_catalog)
            rename_file_without_replacement(private_path, db_path)
            published = True
        finally:
            if not published:
                cleanup_temp_file_on_failure(f"{private_path}-journal")
                cleanup_temp_file_on_failure(private_path)
        fsync_directory(os.path.dirname(db_path), strict=True)
        secure_sqlite_file_permissions(db_path)
    return True
