"""SoAI - File storage reconciliation helpers [backend/files/reconciliation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass

from core.collections.sets import compute_set_deltas
from core.concurrency.bounded_blocking import BoundedBlockingPool, run_bounded_blocking_call
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.task_groups import (
    DEFAULT_CANCELLATION_TIMEOUT_SEC,
    cancel_and_await,
)
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.database_types import FileCatalogReconciliationRecord
from core.files.operations import async_remove
from core.files.protected_subtrees import (
    ProtectedFileRoots,
    check_file_access,
    is_protected_file_path,
)
from core.files.protocols import DatabaseFilesProtocol
from core.filesystem.async_queries import async_isdir
from core.filesystem.path_coercion import normalize_filesystem_path
from core.logging.trace import get_logger
from core.timing.constants import RESPONSIVE_TIMEOUT_SEC

__all__ = (
    "PhysicalFileScanResult",
    "collect_physical_files",
    "reconcile_file_storage",
)

LOGGER_NAME = "SoAI.files.reconciliation"
OPERATION = "file_manager.initialize"


@dataclass(frozen=True, slots=True)
class PhysicalFileScanResult:
    paths: set[str]
    scan_error_count: int
    timed_out: bool

    @property
    def scan_had_errors(self) -> bool:
        return self.scan_error_count > 0


def _compute_worker_count(requested_concurrency: int) -> int:
    available_cpus = os.cpu_count() or 4
    return min(requested_concurrency, available_cpus * 2, 32)


async def collect_physical_files(
    storage_root: str,
    concurrency: int,
    timeout_seconds: float,
    *,
    protected_paths: tuple[str, ...] = (),
    pool: BoundedBlockingPool | None = None,
) -> PhysicalFileScanResult:
    await check_file_access(storage_root, protected_paths, pool=pool, operation="files.reconcile")
    if not await async_isdir(storage_root):
        return PhysicalFileScanResult(
            paths=set(), scan_error_count=1 if protected_paths else 0, timed_out=False
        )
    normalized_concurrency = max(1, int(concurrency))
    worker_count = _compute_worker_count(normalized_concurrency)
    queue_capacity = max(256, min(worker_count * 512, 16384))
    dir_queue: asyncio.Queue[str] = asyncio.Queue(maxsize=queue_capacity)
    await asyncio.wait_for(dir_queue.put(storage_root), timeout=RESPONSIVE_TIMEOUT_SEC)

    worker_file_sets: list[set[str]] = [set() for _ in range(worker_count)]
    worker_error_counts: list[int] = [0] * worker_count

    def _scan_directory(path: str) -> tuple[list[tuple[str, bool, bool]], int]:
        records: list[tuple[str, bool, bool]] = []
        error_count = 0
        is_protected = ProtectedFileRoots(protected_paths).batch_matcher()
        try:
            with os.scandir(normalize_filesystem_path(path)) as it:
                for entry in it:
                    if is_protected(entry.path):
                        continue
                    try:
                        if entry.is_symlink():
                            continue
                        is_dir = entry.is_dir(follow_symlinks=False)
                        is_file = entry.is_file(follow_symlinks=False)
                    except OSError:
                        error_count += 1
                        continue
                    records.append((os.path.join(path, entry.name), is_dir, is_file))
        except OSError:
            return ([], 1)
        return (records, error_count)

    async def _worker(worker_index: int) -> None:
        local_files = worker_file_sets[worker_index]
        while True:
            try:
                directory = await dir_queue.get()
            except asyncio.CancelledError:
                return
            try:
                stack = [directory]
                while stack:
                    current_dir = stack.pop()
                    entries, errors = await run_joined_thread_call(
                        _scan_directory,
                        current_dir,
                        pool=pool,
                        task_name="files-reconciliation-scan",
                    )
                    if errors:
                        worker_error_counts[worker_index] += errors
                    for entry_path, is_dir, is_file in entries:
                        if is_file:
                            local_files.add(entry_path)
                        elif is_dir:
                            try:
                                dir_queue.put_nowait(entry_path)
                            except asyncio.QueueFull:
                                stack.append(entry_path)
            finally:
                dir_queue.task_done()

    workers = [create_ephemeral_task(_worker(index)) for index in range(worker_count)]
    scan_timed_out = False
    try:
        await asyncio.wait_for(dir_queue.join(), timeout=timeout_seconds)
    except TimeoutError:
        scan_timed_out = True
    finally:
        await cancel_and_await(workers, timeout_sec=DEFAULT_CANCELLATION_TIMEOUT_SEC)
    merged_paths: set[str] = set()
    for file_set in worker_file_sets:
        merged_paths.update(file_set)
    total_scan_errors = sum(worker_error_counts)
    return PhysicalFileScanResult(
        paths=merged_paths,
        scan_error_count=total_scan_errors,
        timed_out=scan_timed_out,
    )


async def reconcile_file_storage(
    database_files: DatabaseFilesProtocol,
    storage_root: str,
    concurrency: int,
    directory_scan_timeout_seconds: float,
    *,
    pool: BoundedBlockingPool,
    protected_paths: tuple[str, ...] = (),
) -> None:
    logger = get_logger(LOGGER_NAME)
    logger.debug("Starting file storage reconciliation...")
    try:
        records = await database_files.get_all_file_records_for_reconciliation()
        try:
            db_filepath_to_id = await run_bounded_blocking_call(
                pool,
                _reconciliation_file_ids,
                records,
                protected_paths,
                total_timeout_sec=directory_scan_timeout_seconds,
            )
        except OSError as exception:
            log_exception(
                logger,
                exception,
                message="Cannot verify protected paths. Skipping reconciliation.",
                operation=OPERATION,
                level="warning",
            )
            return
        scan_result = await collect_physical_files(
            storage_root,
            concurrency,
            directory_scan_timeout_seconds,
            protected_paths=protected_paths,
            pool=pool,
        )
        if protected_paths and scan_result.scan_had_errors:
            logger.warning("Incomplete protected storage scan. Skipping reconciliation.")
            return
        if scan_result.timed_out:
            logger.warning(
                "File storage scan timed out after %.0f seconds. Reconciliation will be skipped to avoid acting on incomplete data.",
                directory_scan_timeout_seconds,
            )
            return
        physical_files = scan_result.paths
        ghost_paths, orphaned_files = compute_set_deltas(set(db_filepath_to_id), physical_files)
        skip_ghost_purge = scan_result.scan_had_errors
        if skip_ghost_purge:
            logger.warning(
                "File storage scan completed with %s error(s). Ghost record purge will be skipped to avoid deleting records based on an incomplete scan.",
                scan_result.scan_error_count,
            )
        if orphaned_files:
            logger.warning(
                "Found %s orphaned file(s) in storage. Purging...",
                len(orphaned_files),
            )
            for fpath in orphaned_files:
                if await run_bounded_blocking_call(
                    pool,
                    is_protected_file_path,
                    fpath,
                    protected_paths,
                    total_timeout_sec=directory_scan_timeout_seconds,
                ):
                    continue
                try:
                    await async_remove(fpath)
                    logger.info("Deleted orphaned file: %s", fpath)
                except OSError as exception:
                    log_exception(
                        logger,
                        exception,
                        message="Failed to delete orphaned file",
                        operation=OPERATION,
                        details={"file_path": fpath},
                    )
        if ghost_paths:
            if skip_ghost_purge:
                logger.warning(
                    "Skipping purge of %s potential ghost record(s) due to scan errors.",
                    len(ghost_paths),
                )
            else:
                ghost_record_ids = [db_filepath_to_id[fpath] for fpath in ghost_paths]
                logger.warning(
                    "Found %s ghost record(s) in database. Purging...",
                    len(ghost_record_ids),
                )
                deleted_count = await database_files.delete_files_by_ids(ghost_record_ids)
                logger.info(
                    "Deleted %s ghost record(s) from the database.",
                    deleted_count,
                )
        logger.debug("File storage reconciliation complete.")
    except RECOVERABLE_EXCEPTIONS as exception:
        coerced = coerce_to_soai_error(
            exception,
            operation="file_manager.initialize",
        )
        log_exception(
            logger,
            coerced,
            message="Critical error during file storage reconciliation; aborting startup.",
            operation=OPERATION,
            level="critical",
        )
        raise coerced from exception


def _reconciliation_file_ids(
    records: list[FileCatalogReconciliationRecord], protected_paths: tuple[str, ...]
) -> dict[str, str]:
    is_protected = ProtectedFileRoots(protected_paths).batch_matcher()
    return {
        record["file_path"]: record["id"]
        for record in records
        if record["file_path"] and not is_protected(record["file_path"])
    }
