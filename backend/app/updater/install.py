"""SoAI - Update installation from zip with backup and verification [backend/app/updater/install.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import fnmatch
import os

from app.backup.copy_no_symlinks.constants import UPDATER_EXCLUSIONS
from core.errors.exception_logging import log_exception
from core.logging.protocols import LoggerProtocol

__all__ = ("estimate_installation_size",)

OPERATION_APPLICATION_UPDATER_ESTIMATE_INSTALLATION_SIZE = (
    "application_updater.estimate_installation_size"
)


def estimate_installation_size(base_path: str, logger: LoggerProtocol) -> int:
    total_size = 0
    try:
        for dirpath, dirnames, filenames in os.walk(base_path):
            dirnames[:] = [
                dirname
                for dirname in dirnames
                if not any(fnmatch.fnmatch(dirname, pattern) for pattern in UPDATER_EXCLUSIONS)
            ]
            for filename in filenames:
                if any(fnmatch.fnmatch(filename, pattern) for pattern in UPDATER_EXCLUSIONS):
                    continue
                filepath = os.path.join(dirpath, filename)
                try:
                    total_size += os.path.getsize(filepath)
                except OSError:
                    continue
    except OSError as exception:
        log_exception(
            logger,
            exception,
            message="Failed to estimate installation size",
            operation=OPERATION_APPLICATION_UPDATER_ESTIMATE_INSTALLATION_SIZE,
        )
        return 0
    return total_size
