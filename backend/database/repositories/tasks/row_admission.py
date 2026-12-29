"""SoAI - Unified task row admission [backend/database/repositories/tasks/row_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import TaskConcurrencyLimitError
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES, active_task_status_placeholders
from database.core.query_execution import sync_fetch_one_as_dict
from database.core.sqlite_numbers import coerce_required_int_from_sqlite_row

if TYPE_CHECKING:
    import sqlite3

    from core.database.task_requests import CreateUnifiedTaskRequest

__all__ = ("enforce_unified_task_owner_limit", "insert_unified_task_row")


def enforce_unified_task_owner_limit(
    conn: sqlite3.Connection, request: CreateUnifiedTaskRequest
) -> None:
    if request.max_concurrent is not None:
        row = sync_fetch_one_as_dict(
            conn.execute(
                f"""SELECT COUNT(*) AS count FROM unified_tasks
                   WHERE owner_type = ? AND owner_id = ?
                   AND status IN ({active_task_status_placeholders()})
                   AND cancellation_requested_at_ms IS NULL""",
                (request.owner_type, request.owner_id, *ACTIVE_TASK_STATUS_VALUES),
            ),
        )
        active_count = coerce_required_int_from_sqlite_row(row, "count") if row else 0
        if active_count >= request.max_concurrent:
            raise TaskConcurrencyLimitError(
                request.owner_type,
                request.owner_id,
                request.max_concurrent,
            )


def insert_unified_task_row(
    conn: sqlite3.Connection, request: CreateUnifiedTaskRequest, now_ms: int
) -> None:
    progress_current = 0 if request.progress_total is not None else None
    conn.execute(
        """INSERT INTO unified_tasks (
            task_id, task_type, status, user_id, owner_id, owner_type,
            cancellation_id, created_at_ms, updated_at_ms, ttl_ms, poll_interval_ms,
            progress_current, progress_total, status_message, metadata, orchestration_state
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            request.task_id,
            request.task_type,
            request.status,
            request.user_id,
            request.owner_id,
            request.owner_type,
            request.cancellation_id,
            now_ms,
            now_ms,
            request.ttl_ms,
            request.poll_interval_ms,
            progress_current,
            request.progress_total,
            request.status_message,
            request.metadata,
            request.orchestration_state,
        ),
    )
