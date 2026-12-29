"""SoAI - Recoverable restart purge worker [backend/app/purger/worker.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import errno
import logging
import os
import sqlite3
import sys

from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.exceptions import SoAIError, StateError
from core.files.managed_file_deletion import delete_managed_path
from core.files.managed_storage_errors import FileDeletionSecurityError, FileInUseError
from core.files.path_policy import is_same_path
from core.filesystem.atomic_write_primitives import fsync_directory
from core.logging.configuration_constants import DEFAULT_LOG_DATE_FORMAT, DEFAULT_LOG_FORMAT
from core.logging.formatters import UnifiedFormatter
from core.logging.trace import get_logger
from core.meta.paths import get_database_path, join_data_abs
from core.restart_purge.transaction import (
    RestartPurgeManifest,
    load_restart_purge_transaction,
    update_restart_purge_manifest,
)
from core.tasks.type_catalog import build_base_task_catalog
from database.fresh_database import create_fresh_installation_database

__all__ = ("resilient_purge", "run_restart_purge", "run_restart_purge_worker")

LOGGER_NAME = "SoAI.app.purger.worker"
OPERATION_PURGE_PATH = "app.purger.worker.purge_path"
OPERATION_PURGE_TRANSACTION = "app.purger.worker.transaction"
PURGE_RETRY_ATTEMPTS = 5
PURGE_RETRY_DELAY_SECONDS = 2.0


async def resilient_purge(base_path: str, path_to_purge: str, logger: logging.Logger) -> bool:
    base_dir = os.path.realpath(os.path.abspath(base_path))
    path_abs = os.path.abspath(
        path_to_purge if os.path.isabs(path_to_purge) else os.path.join(base_dir, path_to_purge)
    )
    for attempt in range(1, PURGE_RETRY_ATTEMPTS + 1):
        try:
            deleted = await delete_managed_path(base_dir, path_abs)
            if deleted:
                logger.info("Restart purge deleted: %s", path_abs)
            else:
                logger.info("Restart purge target already absent: %s", path_abs)
            return True
        except (OSError, FileDeletionSecurityError, FileInUseError) as exception:
            cause = exception.__cause__
            if isinstance(exception, FileDeletionSecurityError) and not isinstance(cause, OSError):
                log_handled_exception(
                    logger,
                    exception,
                    message="Refusing unsafe restart purge path.",
                    operation=OPERATION_PURGE_PATH,
                    details={"path": path_abs},
                    level="critical",
                )
                return False
            if await asyncio.to_thread(_is_emptied_mount_point, path_abs, cause):
                logger.info("Restart purge emptied mounted directory: %s", path_abs)
                return True
            if attempt == PURGE_RETRY_ATTEMPTS:
                log_exception(
                    logger,
                    exception,
                    message=f"Restart purge could not delete its target after {PURGE_RETRY_ATTEMPTS} attempts.",
                    operation=OPERATION_PURGE_PATH,
                    details={"path": path_abs, "attempts": PURGE_RETRY_ATTEMPTS},
                )
                return False
            await asyncio.sleep(PURGE_RETRY_DELAY_SECONDS)
    return False


def _is_emptied_mount_point(path: str, deletion_failure: BaseException | None) -> bool:
    if not isinstance(deletion_failure, OSError) or deletion_failure.errno != errno.EBUSY:
        return False
    try:
        return os.path.ismount(path) and not os.listdir(path)
    except OSError:
        return False


async def run_restart_purge(
    *,
    base_dir: str,
    sentinel_path: str,
    manifest_path: str,
    logger: logging.Logger,
) -> bool:
    _marker, manifest = load_restart_purge_transaction(
        sentinel_path=sentinel_path,
        manifest_path=manifest_path,
    )
    if manifest.state == "succeeded":
        _commit_success(sentinel_path=sentinel_path, manifest_path=manifest_path)
        return True
    database_path = get_database_path(base_dir)
    remaining = sorted(manifest.paths_to_delete, key=lambda path: is_same_path(path, database_path))
    failed: list[str] = []
    for path in tuple(remaining):
        reset_database = is_same_path(path, database_path)
        if reset_database and failed:
            break
        if await resilient_purge(base_dir, path, logger):
            if reset_database:
                await asyncio.to_thread(_initialize_reset_database, base_dir, database_path)
            remaining.remove(path)
            update_restart_purge_manifest(
                manifest_path,
                RestartPurgeManifest(
                    state="pending",
                    paths_to_delete=tuple(remaining),
                    failed_paths=tuple(failed),
                ),
            )
        else:
            failed.append(path)
    if remaining:
        update_restart_purge_manifest(
            manifest_path,
            RestartPurgeManifest(
                state="failed",
                paths_to_delete=tuple(remaining),
                failed_paths=tuple(failed),
            ),
        )
        logger.error("Restart purge retained %d path(s) for recovery.", len(remaining))
        return False
    update_restart_purge_manifest(
        manifest_path,
        RestartPurgeManifest(state="succeeded", paths_to_delete=(), failed_paths=()),
    )
    _commit_success(sentinel_path=sentinel_path, manifest_path=manifest_path)
    logger.info("Restart purge transaction committed successfully.")
    return True


def _initialize_reset_database(base_dir: str, database_path: str) -> None:
    lock_path = join_data_abs(base_dir, "locks", "soai.db_upgrade.lock")
    if any(not is_same_path(path, os.path.realpath(path)) for path in (database_path, lock_path)):
        raise StateError("Factory reset database or lock path is redirected.")
    if any(os.path.lexists(f"{database_path}{suffix}") for suffix in ("-journal", "-wal", "-shm")):
        raise StateError("Factory reset database recovery files remain.")
    if not create_fresh_installation_database(
        database_path, lock_path=lock_path, task_catalog=build_base_task_catalog()
    ):
        raise StateError("The factory reset database already exists.")


def _commit_success(*, sentinel_path: str, manifest_path: str) -> None:
    os.unlink(sentinel_path)
    fsync_directory(os.path.dirname(sentinel_path))
    os.unlink(manifest_path)
    fsync_directory(os.path.dirname(manifest_path))


def _configure_worker_logging() -> logging.Logger:
    logger = get_logger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = logging.StreamHandler()
    handler.setFormatter(
        UnifiedFormatter(
            DEFAULT_LOG_FORMAT,
            DEFAULT_LOG_DATE_FORMAT,
            use_colors=False,
        ),
    )
    previous_handlers = list(logger.handlers)
    logger.handlers = [handler]
    for previous_handler in previous_handlers:
        previous_handler.close()
    return logger


async def run_restart_purge_worker() -> int:
    if len(sys.argv) != 4:
        raise StateError("Restart purger requires base, sentinel, and manifest paths.")
    base_dir = os.path.abspath(sys.argv[1])
    logger = _configure_worker_logging()
    try:
        succeeded = await run_restart_purge(
            base_dir=base_dir,
            sentinel_path=os.path.abspath(sys.argv[2]),
            manifest_path=os.path.abspath(sys.argv[3]),
            logger=logger,
        )
    except (OSError, SoAIError, ValueError, sqlite3.Error) as exception:
        log_exception(
            logger,
            exception,
            message="Restart purge transaction failed.",
            operation=OPERATION_PURGE_TRANSACTION,
            level="critical",
        )
        return 1
    return 0 if succeeded else 1
