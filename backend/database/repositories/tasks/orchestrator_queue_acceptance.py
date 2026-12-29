"""SoAI - Durable orchestrator queue task acceptance operations [backend/database/repositories/tasks/orchestrator_queue_acceptance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sqlite3
from typing import TYPE_CHECKING

from core.database.task_requests import CreateDurableInferenceTaskRequest
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    ServiceUnavailableError,
    SoAIError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.hardware.disk_usage import read_disk_usage_with_parent_fallback
from core.tasks.errors import TaskIDCollisionError
from core.tasks.status_policy import (
    ACTIVE_TASK_STATUS_VALUES,
    active_task_status_placeholders,
)
from core.timing.epoch import epoch_ms
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_numbers import (
    coerce_optional_str_from_sqlite_row,
    coerce_required_int_from_sqlite_row,
)
from database.repositories.tasks.durable_acceptance_policy import (
    DurableAcceptancePolicy,
)
from database.repositories.tasks.orchestrator_queue_insertion import (
    insert_orchestrator_queue_item,
)
from database.repositories.tasks.orchestrator_queue_phases import (
    NON_TERMINAL_QUEUE_PHASES,
)
from database.repositories.tasks.orchestrator_queue_sequence import (
    reserve_next_enqueue_sequence,
)
from database.repositories.tasks.row_admission import (
    enforce_unified_task_owner_limit,
    insert_unified_task_row,
)

if TYPE_CHECKING:
    from core.hardware.protocols_storage import StorageManagerProtocol

__all__ = (
    "sync_accept_durable_inference_task",
    "enforce_durable_acceptance_policy",
    "insert_durable_inference_queue_item",
    "insert_durable_inference_task",
    "enforce_durable_queue_hard_limit",
    "enforce_min_free_disk_bytes",
)


def sync_accept_durable_inference_task(
    conn: sqlite3.Connection,
    request: CreateDurableInferenceTaskRequest,
    policy: DurableAcceptancePolicy,
) -> int:
    enforce_durable_acceptance_policy(conn, policy)
    return insert_durable_inference_task(conn, request)


def insert_durable_inference_task(
    conn: sqlite3.Connection,
    request: CreateDurableInferenceTaskRequest,
) -> int:
    try:
        enforce_unified_task_owner_limit(conn, request.task)
        insert_unified_task_row(conn, request.task, epoch_ms())
    except sqlite3.IntegrityError as exception:
        exc_str = str(exception)
        if "UNIQUE constraint failed" in exc_str or "PRIMARY KEY constraint" in exc_str:
            existing_row = sync_fetch_one_as_dict(
                conn.execute(
                    "SELECT status FROM unified_tasks WHERE task_id = ?",
                    (request.task.task_id,),
                ),
            )
            existing_status = (
                coerce_optional_str_from_sqlite_row(existing_row, "status")
                if existing_row is not None
                else None
            ) or "unknown"
            raise TaskIDCollisionError(request.task.task_id, existing_status) from exception
        raise
    return insert_durable_inference_queue_item(conn, request)


def insert_durable_inference_queue_item(
    conn: sqlite3.Connection, request: CreateDurableInferenceTaskRequest
) -> int:
    queue_item = request.queue_item
    enqueue_seq = reserve_next_enqueue_sequence(conn)
    now = epoch_ms()
    insert_orchestrator_queue_item(
        conn,
        task_id=queue_item.task_id,
        enqueue_seq=enqueue_seq,
        phase=queue_item.phase,
        routing_key=queue_item.routing_key,
        plugin_name=queue_item.plugin_name,
        available_at_ms=queue_item.available_at_ms,
        lease_owner=queue_item.lease_owner,
        lease_expires_at_ms=queue_item.lease_expires_at_ms,
        attempt_count=queue_item.attempt_count,
        dedup_hash=queue_item.dedup_hash,
        dedup_lead_task_id=queue_item.dedup_lead_task_id,
        request_source=queue_item.request_source,
        delivery_mode=queue_item.delivery_mode,
        request_priority=queue_item.request_priority,
        priority_order_at_ms=queue_item.priority_order_at_ms,
        now=now,
    )
    return enqueue_seq


def enforce_durable_acceptance_policy(
    conn: sqlite3.Connection,
    policy: DurableAcceptancePolicy,
) -> None:
    enforce_durable_queue_hard_limit(conn, policy.durable_queue_hard_limit_tasks)
    enforce_min_free_disk_bytes(
        filesystem_path=policy.filesystem_path,
        min_free_disk_bytes=policy.min_free_disk_bytes_for_accept,
        storage_manager=policy.storage_manager,
    )


def enforce_durable_queue_hard_limit(conn: sqlite3.Connection, hard_limit_tasks: int) -> None:
    if hard_limit_tasks <= 0:
        return
    queue_phase_placeholders = ", ".join("?" for _ in NON_TERMINAL_QUEUE_PHASES)
    row = sync_fetch_one_as_dict(
        conn.execute(
            f"""
            SELECT COUNT(*) AS count
              FROM orchestrator_queue_items AS oq
              JOIN unified_tasks AS ut ON ut.task_id = oq.task_id
             WHERE oq.phase IN ({queue_phase_placeholders})
               AND ut.status IN ({active_task_status_placeholders()})
               AND ut.cancellation_requested_at_ms IS NULL
            """,
            (*NON_TERMINAL_QUEUE_PHASES, *ACTIVE_TASK_STATUS_VALUES),
        ),
    )
    queue_depth = coerce_required_int_from_sqlite_row(row, "count") if row else 0
    if queue_depth >= hard_limit_tasks:
        error = ServiceUnavailableError(
            f"Durable inference queue hard limit reached ({hard_limit_tasks} tasks).",
            details={"queue_depth": queue_depth, "hard_limit_tasks": hard_limit_tasks},
        )
        apply_public_error_payload(
            error,
            ErrorPublicPayload(
                code=error.code,
                message="The queue is full. Retry this rejected request after active work finishes.",
                details={"reason": "durable_queue_full"},
                http_status=error.http_status,
            ),
        )
        raise error


def enforce_min_free_disk_bytes(
    *,
    filesystem_path: str,
    min_free_disk_bytes: int,
    storage_manager: StorageManagerProtocol | None = None,
) -> None:
    if min_free_disk_bytes <= 0:
        return
    if storage_manager is None:
        disk_usage = read_disk_usage_with_parent_fallback(filesystem_path)
        free_bytes, disk_usage_path = disk_usage.free_bytes, disk_usage.disk_usage_path
    else:
        (headroom,) = storage_manager.inspect_disk_headroom((filesystem_path,))
        free_bytes, disk_usage_path = headroom.available_bytes, headroom.target.disk_usage_path
    if free_bytes < min_free_disk_bytes:
        raise InsufficientDiskSpaceError(
            "Durable inference acceptance requires more free disk space.",
            details={
                "disk_usage_path": disk_usage_path,
                "filesystem_path": filesystem_path,
                "free_bytes": free_bytes,
                "required_min_free_bytes": min_free_disk_bytes,
            },
        )


async def durable_acceptance_disk_failure(
    policy: DurableAcceptancePolicy, *, operation: str
) -> SoAIError | None:
    try:
        await asyncio.to_thread(
            enforce_min_free_disk_bytes,
            filesystem_path=policy.filesystem_path,
            min_free_disk_bytes=policy.min_free_disk_bytes_for_accept,
            storage_manager=policy.storage_manager,
        )
    except (OSError, SoAIError) as exception:
        return coerce_to_soai_error(exception, operation=operation)
    return None
