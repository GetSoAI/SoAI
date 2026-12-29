"""SoAI - Remember that a backup no longer matches its manifest [backend/app/backup/backup_damage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from app.backup.archive_io import write_marker_file
from core.errors.exceptions import SecurityError

__all__ = (
    "BackupDamagedError",
    "backup_is_recorded_as_damaged",
    "record_backup_condition",
)

_DAMAGED_MARKER_NAME = ".damaged"


class BackupDamagedError(SecurityError): ...


def backup_is_recorded_as_damaged(backup_path: str) -> bool:
    return os.path.lexists(os.path.join(backup_path, _DAMAGED_MARKER_NAME))


def record_backup_condition(backup_path: str, *, damaged: bool) -> None:
    marker_path = os.path.join(backup_path, _DAMAGED_MARKER_NAME)
    if damaged:
        write_marker_file(marker_path)
    elif os.path.lexists(marker_path):
        os.remove(marker_path)
