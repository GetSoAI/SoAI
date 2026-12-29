"""SoAI - Set restored-over directories aside in one step [backend/app/backup/restore_replaced_directories.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from app.backup.backup_removal import sync_remove_tree_no_symlinks
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.files.temp_files import create_secure_temp_directory
from core.filesystem.path_coercion import normalize_filesystem_path
from core.filesystem.windows_sharing_conflicts import rename_with_sharing_retry
from core.logging.trace import get_logger

__all__ = (
    "RESTORE_STAGING_PREFIX",
    "sync_discard_replaced_directory",
    "sync_return_replaced_directory",
    "sync_set_directory_aside",
)

LOGGER_NAME = "SoAI.app.backup.restore_replaced_directories"
OPERATION_DISCARD = "app.backup.restore_replaced_directories.discard"
RESTORE_STAGING_PREFIX = ".soai_restore_staging."
_REPLACED_NAME = "replaced"


def sync_set_directory_aside(directory_path: str) -> str:
    holder_path = create_secure_temp_directory(
        prefix=RESTORE_STAGING_PREFIX,
        suffix=".replaced",
        directory=os.path.dirname(directory_path),
    )
    try:
        rename_with_sharing_retry(
            normalize_filesystem_path(directory_path),
            normalize_filesystem_path(os.path.join(holder_path, _REPLACED_NAME)),
        )
    except OSError:
        os.rmdir(normalize_filesystem_path(holder_path))
        raise
    return holder_path


def sync_return_replaced_directory(holder_path: str, directory_path: str) -> None:
    rename_with_sharing_retry(
        normalize_filesystem_path(os.path.join(holder_path, _REPLACED_NAME)),
        normalize_filesystem_path(directory_path),
    )
    os.rmdir(normalize_filesystem_path(holder_path))


def sync_discard_replaced_directory(holder_path: str) -> None:
    try:
        sync_remove_tree_no_symlinks(holder_path)
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        log_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Replaced data could not be removed after the restore and stays beside it.",
            operation=OPERATION_DISCARD,
            details={"folder": os.path.basename(holder_path)},
            level="warning",
        )
