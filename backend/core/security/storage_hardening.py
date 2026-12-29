"""SoAI - Low disk space hardening findings [backend/core/security/storage_hardening.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.security.hardening_types import SecurityHardeningIssue

if TYPE_CHECKING:
    from core.hardware.protocols import HardwareManagerProtocol
    from core.hardware.protocols_storage import StorageManagerProtocol

__all__ = ("collect_storage_hardening_issues",)

LOGGER_NAME = "SoAI.core.security.storage_hardening"
OPERATION_COLLECT_STORAGE_HARDENING = "security_hardening.collect_storage"
STORAGE_INSPECTION_EXCEPTIONS: tuple[type[Exception], ...] = (
    OSError,
    StateError,
    *RECOVERABLE_EXCEPTIONS,
)


async def collect_storage_hardening_issues(
    hardware_manager: HardwareManagerProtocol,
    storage_manager: StorageManagerProtocol,
) -> tuple[SecurityHardeningIssue, ...]:
    try:
        storage_space_low = hardware_manager.storage_space_low or await asyncio.to_thread(
            storage_manager.is_installation_space_low
        )
    except STORAGE_INSPECTION_EXCEPTIONS as exception:
        log_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Failed to inspect free disk space for the security hardening audit.",
            operation=OPERATION_COLLECT_STORAGE_HARDENING,
            level="warning",
        )
        return (
            SecurityHardeningIssue(
                issue_id="storage_space_check_failed",
                message=(
                    "Free disk space on the volumes that hold SoAI and its data could not be "
                    "read. Review backend logs."
                ),
                config_keys=(),
            ),
        )
    if not storage_space_low:
        return ()
    return (
        SecurityHardeningIssue(
            issue_id="storage_space_low",
            message=(
                "Disk space is low on a volume that holds SoAI or its data. Free up space: a "
                "full disk can stop logs, backups and updates from being written."
            ),
            config_keys=(),
        ),
    )
