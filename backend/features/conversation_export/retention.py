"""SoAI - Conversation PDF export artifact retention and recovery [backend/features/conversation_export/retention.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import AsyncExitStack
from itertools import batched
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import ServiceUnavailableError
from core.files.file_identity import FileIdentity
from core.logging.trace import get_logger
from core.tasks.enums import TaskStatus
from core.tasks.finalization import finalize
from core.tasks.task_lock_control import task_lock_control
from core.tasks.type_catalog import TASK_TYPE_CONVERSATION_PDF_EXPORT
from core.timing.constants import CONTROL_TIMEOUT_SEC, LOCAL_IO_TIMEOUT_SEC, SHORT_POLL_INTERVAL_SEC
from core.timing.durations import seconds_to_ms
from core.timing.epoch import epoch_ms
from features.conversation_export.artifacts import (
    CONVERSATION_PDF_EXPORT_MARKER_NAME,
    build_conversation_pdf_artifact_paths,
    cleanup_conversation_pdf_task_directory,
)

if TYPE_CHECKING:
    from core.tasks.protocols import TaskRegistryLifecycleView
    from core.tasks.protocols_query import TaskRegistryQueryView
    from core.tasks.task import Task
    from features.conversation_export.leases import ConversationPdfExportLeases

__all__ = ("recover_orphaned_conversation_pdf_exports", "sweep_conversation_pdf_export_artifacts")

LOGGER_NAME = "SoAI.features.conversation_export.retention"
OPERATION_SWEEP = "conversation_export.retention.sweep"


def _marked_directory_identity(path: str) -> FileIdentity | None:
    try:
        identity = FileIdentity.from_stat(os.lstat(path))
        if identity.is_directory and os.path.isfile(
            os.path.join(path, CONVERSATION_PDF_EXPORT_MARKER_NAME)
        ):
            return identity
    except FileNotFoundError:
        return None
    return None


def _marked_directories(temp_dir: str) -> list[tuple[str, FileIdentity]]:
    marked: list[tuple[str, FileIdentity]] = []
    try:
        with os.scandir(temp_dir) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    identity = _marked_directory_identity(entry.path)
                    if identity is not None:
                        marked.append((entry.name, identity))
    except FileNotFoundError:
        return []
    return marked


def _expired_artifact(task: Task | None, directory: FileIdentity, cutoff_ms: int) -> bool:
    if task is not None and not task.status.is_terminal():
        return False
    completed_at = task.completed_at_ms if task is not None else None
    age_origin_ms = directory.modified_ns // 1_000_000 if completed_at is None else completed_at
    return age_origin_ms <= cutoff_ms


def _remove_expired_directory(
    path: str, expected: FileIdentity, task: Task | None, cutoff_ms: int
) -> bool:
    current = _marked_directory_identity(path)
    return (
        current is not None
        and current.matches_file_object(expected)
        and _expired_artifact(task, current, cutoff_ms)
        and _remove_directory(path)
    )


def _remove_directory(task_dir: str) -> bool:
    if os.path.islink(task_dir):
        return False
    cleanup_conversation_pdf_task_directory(task_dir)
    return not os.path.isdir(task_dir)


async def recover_orphaned_conversation_pdf_exports(
    *,
    temp_dir: str,
    registry: TaskRegistryLifecycleView,
    queries: TaskRegistryQueryView,
    leases: ConversationPdfExportLeases,
) -> None:
    cutoff_ms = epoch_ms() - seconds_to_ms(CONTROL_TIMEOUT_SEC)
    after_created_at_ms = 0
    after_task_id = ""
    while True:
        candidates = await queries.query_active_by_type_keyset(
            TASK_TYPE_CONVERSATION_PDF_EXPORT,
            after_created_at_ms=after_created_at_ms,
            after_task_id=after_task_id,
        )
        if not candidates or candidates[0].created_at_ms >= cutoff_ms:
            return
        for candidate in candidates:
            if candidate.created_at_ms >= cutoff_ms:
                return
            async with leases.owners.bounded_lock(
                candidate.task_id, SHORT_POLL_INTERVAL_SEC
            ) as lock:
                if not lock.acquired:
                    continue
                current = await registry.get(candidate.task_id, force_refresh=True)
                if current is None or current.status.is_terminal():
                    continue
                settled = await finalize(
                    registry,
                    current.task_id,
                    TaskStatus.FAILED,
                    error_code=503,
                    error_message="PDF export was interrupted.",
                    status_message="PDF export was interrupted",
                )
                if settled is not None and settled.status is not TaskStatus.COMPLETED:
                    paths = build_conversation_pdf_artifact_paths(temp_dir, current.task_id)
                    await run_joined_thread_call(
                        _remove_directory,
                        paths.task_dir,
                        task_name="remove-orphaned-pdf-export",
                        retain_resources_until_complete=True,
                        preserve_cancellation_requests=True,
                    )
        after_created_at_ms = candidates[-1].created_at_ms
        after_task_id = candidates[-1].task_id


async def sweep_conversation_pdf_export_artifacts(
    *,
    temp_dir: str,
    retention_sec: int,
    registry: TaskRegistryLifecycleView,
    leases: ConversationPdfExportLeases,
) -> int:
    entries = await run_joined_thread_call(
        _marked_directories, temp_dir, task_name="marked-pdf-export-artifacts"
    )
    cutoff_ms = epoch_ms() - seconds_to_ms(retention_sec)
    removed = 0
    first_failed_lookup: TimeoutError | ServiceUnavailableError | None = None
    deferred_artifacts = 0
    for batch in batched(entries, 100):
        try:
            async with asyncio.timeout(LOCAL_IO_TIMEOUT_SEC):
                tasks, _ = await registry.get_many(
                    tuple(task_id for task_id, _ in batch), force_refresh=True
                )
        except (TimeoutError, ServiceUnavailableError) as exception:
            first_failed_lookup = first_failed_lookup or exception
            deferred_artifacts += len(batch)
            continue
        by_id = {task.task_id: task for task in tasks}
        for task_id, identity in batch:
            if not _expired_artifact(by_id.get(task_id), identity, cutoff_ms):
                continue
            try:
                removed += await _sweep_candidate(
                    temp_dir, task_id, identity, cutoff_ms, registry, leases
                )
            except ServiceUnavailableError as exception:
                first_failed_lookup = first_failed_lookup or exception
                deferred_artifacts += 1
    if first_failed_lookup is not None:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            first_failed_lookup,
            operation=OPERATION_SWEEP,
            message="PDF export cleanup deferred artifacts after task lookups failed.",
            details={"deferred_artifacts": deferred_artifacts},
            level="warning",
        )
    return removed


async def _sweep_candidate(
    temp_dir: str,
    task_id: str,
    identity: FileIdentity,
    cutoff_ms: int,
    registry: TaskRegistryLifecycleView,
    leases: ConversationPdfExportLeases,
) -> bool:
    async with AsyncExitStack() as lifetime:
        try:
            async with asyncio.timeout(SHORT_POLL_INTERVAL_SEC):
                owner = await lifetime.enter_async_context(
                    leases.owners.bounded_lock(task_id, SHORT_POLL_INTERVAL_SEC)
                )
                if not owner.acquired:
                    return False
                await lifetime.enter_async_context(task_lock_control(registry, task_id))
                if leases.has_readers(task_id):
                    return False
                task = await registry.get(task_id, force_refresh=True)
        except TimeoutError:
            return False
        return await run_joined_thread_call(
            _remove_expired_directory,
            os.path.join(temp_dir, task_id),
            identity,
            task,
            cutoff_ms,
            task_name="remove-expired-pdf-export",
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
