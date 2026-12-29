"""SoAI - Database tasks CRUD operations [backend/database/repositories/tasks/crud.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.database.task_requests import (
    CreateUnifiedTaskRequest,
)
from core.errors.exceptions import StateError
from core.files.conversion_lifecycle import CONVERSION_STAGING_RETIRED
from core.studio.image_execution import ImageExecutionPolicy
from core.tasks.metadata_json import parse_task_metadata_dict
from core.tasks.status_policy import (
    ACTIVE_TASK_STATUS_VALUES,
    TERMINAL_TASK_STATUS_VALUES,
    active_task_status_placeholders,
    terminal_task_status_placeholders,
)
from core.tasks.type_catalog import TASK_OWNER_FILE_EXPLORER_CONVERT, TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.tool_calls.status_values import TOOL_CALL_STATUS_PENDING, TOOL_CALL_STATUS_RUNNING
from database.core.query_execution import sync_fetch_all_as_dicts, sync_fetch_one_as_dict
from database.core.sql_builders import build_update_statement
from database.repositories.tasks.conversation_interaction_suspension import (
    sync_suspend_conversation_input_for_interaction,
)
from database.repositories.tasks.image_queue_replay import (
    sync_image_queue_owner_matches,
    sync_image_task_status_write_permitted,
)
from database.repositories.tasks.image_task_state import decode_image_task_state
from database.repositories.tasks.mutation_admission_clock import advance_mutation_admission_clock
from database.repositories.tasks.mutation_lifecycle import sync_cleanup_expired_mutation_admissions
from database.repositories.tasks.orchestrator_queue_phases import (
    sync_update_queue_phase_for_status,
)
from database.repositories.tasks.row_admission import (
    enforce_unified_task_owner_limit,
    insert_unified_task_row,
)
from database.repositories.tasks.translation_task_state import (
    sync_translation_queue_replay_permitted,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from database.core.sqlite_values import SQLiteRowDict, SQLiteValue

__all__ = (
    "sync_cleanup_expired_unified_tasks",
    "sync_create_unified_task",
    "sync_delete_unified_task",
    "sync_update_unified_task_status",
)

_ALLOWED_UNIFIED_TASK_STATUS_UPDATE_COLS = frozenset(
    (
        "status",
        "updated_at_ms",
        "status_message",
        "progress_current",
        "progress_total",
        "progress_details",
    ),
)


def sync_create_unified_task(
    conn: sqlite3.Connection,
    request: CreateUnifiedTaskRequest,
) -> bool:
    existing_task_row = sync_fetch_one_as_dict(
        conn.execute("SELECT task_id FROM unified_tasks WHERE task_id = ?", (request.task_id,)),
    )
    if existing_task_row is not None:
        return False
    enforce_unified_task_owner_limit(conn, request)
    now = epoch_ms()
    try:
        insert_unified_task_row(conn, request, now)
    except sqlite3.IntegrityError as exception:
        exception_message = str(exception)
        is_task_id_collision = (
            "UNIQUE constraint failed: unified_tasks.task_id" in exception_message
            or "PRIMARY KEY constraint" in exception_message
        )
        if is_task_id_collision:
            return False
        raise
    if request.interaction_checkpoint is not None:
        sync_suspend_conversation_input_for_interaction(
            conn,
            task_id=request.task_id,
            checkpoint=request.interaction_checkpoint,
            created_at_ms=now,
        )
    return True


def sync_update_unified_task_status(
    conn: sqlite3.Connection,
    task_id: str,
    status: str,
    status_message: str | None = None,
    progress_current: int | None = None,
    progress_total: int | None = None,
    progress_details: str | None = None,
    *,
    expected_image_execution: JSONDict | None = None,
) -> bool:
    now = epoch_ms()
    if not sync_translation_queue_replay_permitted(conn, task_id, now_ms=now):
        return False
    if not sync_image_task_status_write_permitted(conn, task_id, status=status, now_ms=now):
        return False
    if not sync_image_queue_owner_matches(conn, task_id, expected_image_execution):
        return False
    updates: dict[str, SQLiteValue] = {"status": status, "updated_at_ms": now}
    if status_message is not None:
        updates["status_message"] = status_message
    if progress_current is not None:
        updates["progress_current"] = progress_current
    if progress_total is not None:
        updates["progress_total"] = progress_total
    if progress_details is not None:
        updates["progress_details"] = progress_details
    where_params: list[SQLiteValue] = [task_id]
    where_params.extend(ACTIVE_TASK_STATUS_VALUES)
    sql, params = build_update_statement(
        table="unified_tasks",
        updates=updates,
        where_clause=f"task_id = ? AND status IN ({active_task_status_placeholders()})",
        where_params=tuple(where_params),
        allowed_columns=set(_ALLOWED_UNIFIED_TASK_STATUS_UPDATE_COLS),
    )
    updated = conn.execute(sql, params).rowcount > 0
    if updated:
        sync_update_queue_phase_for_status(conn, task_id, task_status=status)
    return updated


def sync_delete_unified_task(conn: sqlite3.Connection, task_id: str) -> bool:
    row = sync_fetch_one_as_dict(
        conn.execute("SELECT * FROM unified_tasks WHERE task_id = ?", (task_id,))
    )
    if row is not None and not _task_ownership_allows_deletion(conn, row):
        return False
    return conn.execute("DELETE FROM unified_tasks WHERE task_id = ?", (task_id,)).rowcount > 0


def _task_ownership_allows_deletion(conn: sqlite3.Connection, row: SQLiteRowDict) -> bool:
    if row.get("owner_id") == TASK_OWNER_FILE_EXPLORER_CONVERT:
        if row.get("progress_details") != CONVERSION_STAGING_RETIRED:
            return False
        return (
            conn.execute(
                """
                SELECT 1 FROM webui_chat_tool_calls
                 WHERE owner_task_id = ? AND status IN (?, ?)
                 LIMIT 1
                """,
                (row["task_id"], TOOL_CALL_STATUS_PENDING, TOOL_CALL_STATUS_RUNNING),
            ).fetchone()
            is None
        )
    metadata = row.get("metadata")
    task_type = row.get("task_type")
    if isinstance(metadata, str) and "image_record_rejected" in parse_task_metadata_dict(
        metadata,
        task_type=task_type if isinstance(task_type, str) else None,
        reject_duplicate_keys=True,
    ):
        return False
    owned = decode_image_task_state(row)
    if owned is not None and owned.execution.policy is ImageExecutionPolicy.STUDIO:
        return False
    return owned is None or (owned.terminal is not None and owned.terminal.settled)


def sync_cleanup_expired_unified_tasks(conn: sqlite3.Connection) -> tuple[str, ...]:
    now = epoch_ms()
    sync_cleanup_expired_mutation_admissions(conn, now)
    candidates = sync_fetch_all_as_dicts(
        conn.execute(
            f"""
        SELECT * FROM unified_tasks
         WHERE ttl_ms IS NOT NULL
           AND (COALESCE(completed_at_ms, updated_at_ms, created_at_ms) + ttl_ms) < ?
           AND status IN ({terminal_task_status_placeholders()})
           AND NOT EXISTS (
               SELECT 1 FROM mutation_admissions
                WHERE accepted_task_id = unified_tasks.task_id
           )
        """,
            (now, *TERMINAL_TASK_STATUS_VALUES),
        )
    )
    if any(row.get("task_type") == TASK_TYPE_TEXT_TRANSLATION for row in candidates):
        advance_mutation_admission_clock(conn, now)
    deleted: list[str] = []
    for row in candidates:
        if _task_ownership_allows_deletion(conn, row):
            task_id = row["task_id"]
            if not isinstance(task_id, str):
                raise StateError("An expiring task has an invalid identity.")
            if conn.execute("DELETE FROM unified_tasks WHERE task_id = ?", (task_id,)).rowcount:
                deleted.append(task_id)
    return tuple(deleted)
