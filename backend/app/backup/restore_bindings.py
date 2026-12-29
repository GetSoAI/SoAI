"""SoAI - Backup restore database and key destination bindings [backend/app/backup/restore_bindings.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
from typing import TYPE_CHECKING

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from app.backup.restore_destinations import (
    ensure_restore_destination_is_safe,
    resolve_restore_destination,
)
from app.backup.validated_manifest_entries import ValidatedManifestEntry
from app.config.schema_disk_reconciliation import (
    coerce_config_yaml_mapping,
    reconcile_config_payload,
)
from core.backup.paths import (
    get_backup_relative_config_path,
    get_backup_relative_database_path,
    get_backup_relative_encryption_key_path,
    get_backup_relative_files_path,
)
from core.config.default_schema.schema import build_default_config_schema
from core.config.dotted_key_access import get_nested_config_value
from core.config.layout import apply_config_layout
from core.config.path_resolution import ConfigPathResolutionError
from core.errors.exceptions import SecurityError, StateError, ValidationError
from core.files.path_policy import (
    is_path_inside_directory,
    is_path_overlap_with_base,
    safe_join_relative_under_base_lexical,
)
from core.files.private_storage import people_storage_root
from core.files.protected_sqlite_runtime_paths import (
    ensure_directory_excludes_protected_sqlite_runtime_files,
    ensure_not_protected_sqlite_runtime_file,
)
from core.filesystem.open_files import read_regular_file_no_symlink
from database.people_attachment_validation import validate_people_files

if TYPE_CHECKING:
    from app.backup.restore_staging import StagedRestorePaths
    from core.logging.protocols import LoggerProtocol

__all__ = (
    "require_active_database_destination",
    "validate_private_files",
    "verify_restore_bindings",
)

OPERATION = "app.backup.restore_bindings.verify"
_MAX_CONFIG_BYTES = 16 * 1024 * 1024


def _same_path(first_path: str, second_path: str) -> bool:
    return os.path.normcase(os.path.abspath(first_path)) == os.path.normcase(
        os.path.abspath(second_path)
    )


def require_active_database_destination(
    restore_destinations: dict[str, str],
    active_database_path: str,
) -> None:
    configured_path = restore_destinations.get("db_path")
    if not isinstance(configured_path, str) or not _same_path(
        configured_path, active_database_path
    ):
        raise StateError(
            "The configured database path differs from the database SoAI is using. Restart SoAI so both match, then retry the restore.",
        )


def _load_restored_configuration_paths(
    config_path: str,
    entry: ValidatedManifestEntry,
    *,
    base_path: str,
    logger: LoggerProtocol,
) -> tuple[str | None, str | None, str]:
    content = read_regular_file_no_symlink(
        config_path,
        max_bytes=_MAX_CONFIG_BYTES,
    )
    if len(content) != entry.size_bytes or not hmac.compare_digest(
        hashlib.sha256(content).hexdigest(), entry.sha256_hash
    ):
        raise SecurityError("The backup configuration does not match its manifest digest.")
    try:
        loaded = YAML(typ="safe").load(content.decode("utf-8", errors="strict"))
        payload = coerce_config_yaml_mapping(loaded, config_path=entry.rel_path)
        reconciled = reconcile_config_payload(
            payload=payload,
            schema=build_default_config_schema(),
            logger=logger,
            migration_message="Restore validation: Config migrations applied: %s",
        ).data
        apply_config_layout(reconciled, base_path=base_path)
    except (YAMLError, ValueError, ConfigPathResolutionError) as exception:
        raise ValidationError(
            "The backup configuration cannot be read to verify restore destinations.",
            cause=exception,
        ) from exception
    database_path = get_nested_config_value(reconciled, "DATA.DATABASE.PATHS.SYSTEM_DB")
    encryption_key_path = get_nested_config_value(reconciled, "SYSTEM.PATHS.SYSTEM_ENCRYPTION_KEY")
    files_path = get_nested_config_value(reconciled, "DATA.FILES.PATHS.FILES_STORAGE")
    if not isinstance(files_path, str) or not os.path.isabs(files_path):
        raise ValidationError("Invalid restored managed files location.")
    return (
        database_path if isinstance(database_path, str) else None,
        encryption_key_path if isinstance(encryption_key_path, str) else None,
        files_path,
    )


def verify_restore_bindings(
    *,
    backup_path: str,
    entries: list[ValidatedManifestEntry],
    restore_destinations: dict[str, str],
    base_path: str,
    logger: LoggerProtocol,
) -> None:
    database_path = restore_destinations["db_path"]
    entries_by_path = {entry.rel_path: entry for entry in entries}
    for entry in entries:
        if entry.rel_path == get_backup_relative_database_path():
            continue
        destination = resolve_restore_destination(
            entry.rel_path,
            restore_destinations=restore_destinations,
        )
        ensure_not_protected_sqlite_runtime_file(destination, database_path, operation=OPERATION)
        if entry.entry_type == "directory":
            ensure_directory_excludes_protected_sqlite_runtime_files(
                destination,
                database_path,
                operation=OPERATION,
            )
    config_entry = entries_by_path.get(get_backup_relative_config_path())
    if config_entry is None:
        return
    restored_bindings = _load_restored_configuration_paths(
        os.path.join(backup_path, config_entry.rel_path),
        config_entry,
        base_path=base_path,
        logger=logger,
    )
    for rel_path, destination_key, restored_path in (
        (get_backup_relative_database_path(), "db_path", restored_bindings[0]),
        (get_backup_relative_encryption_key_path(), "encryption_key_path", restored_bindings[1]),
    ):
        if rel_path not in entries_by_path:
            continue
        if restored_path is None or not _same_path(
            restored_path, restore_destinations[destination_key]
        ):
            raise ValidationError(
                "The restored configuration points the database or encryption key to a different location than this restore writes. Restore the configuration separately or correct its paths first.",
                details={"rel_path": rel_path},
            )


def validate_private_files(
    *,
    database_gate: sqlite3.Connection,
    staged_database: StagedRestorePaths | None,
    staged: dict[str, StagedRestorePaths],
    destinations: dict[str, str],
    entries: list[ValidatedManifestEntry],
    base_path: str,
    timeout: float,
    logger: LoggerProtocol,
) -> None:
    configured_database: str | None = destinations["db_path"]
    root = destinations["files_storage_path"]
    config = staged.get(get_backup_relative_config_path())
    if config:
        entry = next(
            entry for entry in entries if entry.rel_path == get_backup_relative_config_path()
        )
        configured_database, _, root = _load_restored_configuration_paths(
            config.staging_path, entry, base_path=base_path, logger=logger
        )
    if not configured_database:
        raise StateError("Missing database destination.")
    ensure_restore_destination_is_safe(configured_database)
    ensure_restore_destination_is_safe(root)
    database: sqlite3.Connection | str = database_gate
    if staged_database:
        if not _same_path(configured_database, staged_database.destination_path):
            raise ValidationError("The restored database does not match the configured location.")
        database = staged_database.staging_path
    elif not _same_path(configured_database, destinations["db_path"]):
        database = configured_database

    private = people_storage_root(root)
    if is_path_overlap_with_base(private, configured_database):
        raise ValidationError("The database overlaps private attachment storage.")
    projected_root = root
    for target, paths in staged.items():
        destination = paths.destination_path
        if is_path_overlap_with_base(destination, configured_database):
            raise ValidationError(
                "Restore would replace the configured database outside SQLite ownership."
            )
        if target == get_backup_relative_files_path() and is_path_inside_directory(
            destination, root
        ):
            projected_root = safe_join_relative_under_base_lexical(
                base_path=paths.staging_path,
                relative_path=os.path.relpath(root, destination),
                description="Restored managed files",
                error_cls=ValidationError,
            )
        elif is_path_overlap_with_base(destination, private):
            raise ValidationError("Restore would partially replace private attachment storage.")
    validate_people_files(database, projected_root, timeout)
