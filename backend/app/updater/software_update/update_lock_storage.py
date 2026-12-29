"""SoAI - Software update lock publication and owned storage cleanup [backend/app/updater/software_update/update_lock_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.filesystem.atomic_write_names import atomic_text_write_temporary_paths
from core.filesystem.atomic_writes import atomic_write_text_content
from core.logging.protocols import LoggerProtocol
from core.runtime.instance_record import RuntimeInstanceRecord, write_runtime_instance_record

__all__ = (
    "publish_update_lock_owner",
    "remove_update_lock_storage",
    "update_lock_pid_path",
)

OPERATION_LOCK_STALE_CLEANUP = "application_updater.run_software_update.stale_lock_cleanup"


def update_lock_pid_path(lock_dir: str) -> str:
    return os.path.join(lock_dir, "pid")


def remove_update_lock_storage(lock_dir: str, logger: LoggerProtocol) -> None:
    try:
        pid_file = update_lock_pid_path(lock_dir)
        identity_path = os.path.join(lock_dir, "process.json")
        owned = (
            identity_path,
            pid_file,
            *atomic_text_write_temporary_paths(identity_path),
            *atomic_text_write_temporary_paths(pid_file),
        )
        if set(os.listdir(lock_dir)).difference(os.path.basename(path) for path in owned):
            raise StateError("Update lock has unexpected contents; preserve it for repair.")
        existing = tuple(path for path in owned if os.path.lexists(path))
        if any(os.path.islink(path) or not os.path.isfile(path) for path in existing):
            raise StateError("Update lock cleanup found unsafe contents; preserve it for repair.")
        for path in existing:
            os.remove(path)
        os.rmdir(lock_dir)
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="Failed to remove stale software update lock.",
            operation=OPERATION_LOCK_STALE_CLEANUP,
            details={"lock_dir": lock_dir},
            level="warning",
        )
        raise


def publish_update_lock_owner(lock_dir: str, identity: RuntimeInstanceRecord) -> None:
    write_runtime_instance_record(os.path.join(lock_dir, "process.json"), identity)
    atomic_write_text_content(
        update_lock_pid_path(lock_dir),
        f"{identity.pid}\n",
        ensure_parent=False,
        fsync=True,
        fsync_parent_directory=True,
    )
