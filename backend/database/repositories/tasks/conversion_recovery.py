"""SoAI - Atomic recovery of owned file conversion results [backend/database/repositories/tasks/conversion_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import StateError
from core.files.conversion_lifecycle import (
    CONVERSION_RECOVERY_CODES,
    CONVERSION_STAGING_RETIRABLE,
    CONVERSION_STAGING_RETIRED,
)
from core.serialization.json import serialize_json_compact_stable_strict
from core.tasks.enums import TaskStatus
from core.tasks.status_policy import TERMINAL_TASK_STATUS_VALUES, terminal_task_status_placeholders
from core.tasks.type_catalog import TASK_OWNER_FILE_EXPLORER_CONVERT, TASK_TYPE_FILE_EXPLORER_OP
from core.timing.epoch import epoch_ms
from core.tool_calls.active_owned_tool_call import FILE_CONVERSION_TOOL_NAME
from core.tool_calls.status_values import (
    TOOL_CALL_STATUS_COMPLETED,
    TOOL_CALL_STATUS_ERROR,
    TOOL_CALL_STATUS_PENDING,
    TOOL_CALL_STATUS_RUNNING,
)
from database.core.query_execution import query_to_dicts
from database.core.sqlite_numbers import coerce_required_nonempty_str_from_sqlite_row
from database.repositories.users.tool_call_row_mapping import format_tool_call_row

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "query_conversion_staging_tasks",
    "query_unsettled_conversion_tools",
    "record_conversion_recovery",
    "record_conversion_staging_retired",
)


async def query_unsettled_conversion_tools(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, *, after_storage_call_id: str, limit: int
) -> list[JSONDict]:
    return await self.core.reader.execute_read(
        _query_unsettled_conversion_tools, after_storage_call_id, limit
    )


async def _query_unsettled_conversion_tools(
    connection: aiosqlite.Connection, after_storage_call_id: str, limit: int
) -> list[JSONDict]:
    rows = await query_to_dicts(
        connection,
        f"""
        SELECT calls.* FROM unified_tasks AS tasks
          JOIN webui_chat_tool_calls AS calls ON calls.owner_task_id = tasks.task_id
         WHERE tasks.owner_type = 'system' AND tasks.owner_id = ? AND tasks.task_type = ?
           AND tasks.status IN ({terminal_task_status_placeholders()})
           AND calls.tool_name = ? AND calls.status IN (?, ?) AND calls.id > ?
         ORDER BY calls.id ASC LIMIT ?
        """,
        (
            TASK_OWNER_FILE_EXPLORER_CONVERT,
            TASK_TYPE_FILE_EXPLORER_OP,
            *TERMINAL_TASK_STATUS_VALUES,
            FILE_CONVERSION_TOOL_NAME,
            TOOL_CALL_STATUS_PENDING,
            TOOL_CALL_STATUS_RUNNING,
            after_storage_call_id,
            limit,
        ),
    )
    return [formatted for row in rows if (formatted := format_tool_call_row(row)) is not None]


async def query_conversion_staging_tasks(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, *, after_task_id: str, limit: int
) -> list[str]:
    return await self.core.reader.execute_read(_query_staging_tasks, after_task_id, limit)


async def _query_staging_tasks(
    connection: aiosqlite.Connection, after_task_id: str, limit: int
) -> list[str]:
    rows = await query_to_dicts(
        connection,
        f"""
        SELECT task_id FROM unified_tasks
         WHERE owner_type = 'system' AND owner_id = ? AND task_type = ?
           AND status IN ({terminal_task_status_placeholders()})
           AND progress_details IS NOT ? AND task_id > ?
         ORDER BY task_id ASC LIMIT ?
        """,
        (
            TASK_OWNER_FILE_EXPLORER_CONVERT,
            TASK_TYPE_FILE_EXPLORER_OP,
            *TERMINAL_TASK_STATUS_VALUES,
            CONVERSION_STAGING_RETIRED,
            after_task_id,
            limit,
        ),
    )
    return [coerce_required_nonempty_str_from_sqlite_row(row, "task_id") for row in rows]


async def record_conversion_recovery(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    storage_call_id: str,
    *,
    recovered_result: JSONDict | None,
) -> bool:
    return await self.core.writer.queue_write_operation(
        _record_recovery,
        task_id,
        storage_call_id,
        recovered_result,
        retain_resources_until_complete=True,
    )


def _record_recovery(
    connection: sqlite3.Connection,
    task_id: str,
    storage_call_id: str,
    recovered_result: JSONDict | None,
) -> bool:
    now = epoch_ms()
    result = (
        serialize_json_compact_stable_strict(recovered_result)
        if recovered_result is not None
        else None
    )
    updated = connection.execute(
        """
        UPDATE unified_tasks
           SET progress_details = :retirable, updated_at_ms = :now,
               status = CASE WHEN :result IS NULL THEN status ELSE :completed END,
               completed_at_ms = CASE WHEN :result IS NULL THEN completed_at_ms ELSE :now END,
               result = COALESCE(:result, result),
               error_code = CASE WHEN :result IS NULL THEN error_code ELSE NULL END,
               error_type = CASE WHEN :result IS NULL THEN error_type ELSE NULL END,
               error_message = CASE WHEN :result IS NULL THEN error_message ELSE NULL END,
               public_error_message = CASE WHEN :result IS NULL THEN public_error_message ELSE NULL END,
               status_message = CASE WHEN :result IS NULL THEN status_message ELSE NULL END
         WHERE task_id = :task_id AND task_type = :task_type AND owner_id = :owner_id
           AND status = :failed AND json_extract(metadata, '$.storage_call_id') = :call_id
           AND json_extract(result, '$.code') IN (:cleanup_incomplete, :publication_uncertain)
           AND progress_details IS NOT :retirable AND progress_details IS NOT :retired
        """,
        {
            "retirable": CONVERSION_STAGING_RETIRABLE,
            "retired": CONVERSION_STAGING_RETIRED,
            "now": now,
            "result": result,
            "completed": TaskStatus.COMPLETED.value,
            "failed": TaskStatus.FAILED.value,
            "task_id": task_id,
            "task_type": TASK_TYPE_FILE_EXPLORER_OP,
            "owner_id": TASK_OWNER_FILE_EXPLORER_CONVERT,
            "call_id": storage_call_id,
            "cleanup_incomplete": CONVERSION_RECOVERY_CODES[0],
            "publication_uncertain": CONVERSION_RECOVERY_CODES[1],
        },
    ).rowcount
    if not updated or result is None:
        return bool(updated)
    updated_tool = connection.execute(
        """
        UPDATE webui_chat_tool_calls
           SET status = ?, tool_result = ?, error_message = NULL,
               completed_at_ms = COALESCE(completed_at_ms, ?)
         WHERE id = ? AND owner_task_id = ? AND tool_name = ?
           AND (status IN (?, ?) OR (status = ? AND json_extract(tool_result, '$.code') IN (?, ?)))
        """,
        (
            TOOL_CALL_STATUS_COMPLETED,
            result,
            now,
            storage_call_id,
            task_id,
            FILE_CONVERSION_TOOL_NAME,
            TOOL_CALL_STATUS_PENDING,
            TOOL_CALL_STATUS_RUNNING,
            TOOL_CALL_STATUS_ERROR,
            *CONVERSION_RECOVERY_CODES,
        ),
    ).rowcount
    if (
        not updated_tool
        and connection.execute(
            "SELECT 1 FROM webui_chat_tool_calls WHERE id = ? AND owner_task_id = ?",
            (storage_call_id, task_id),
        ).fetchone()
        is not None
    ):
        raise StateError("The recovered conversion conflicts with its recorded tool call.")
    return True


async def record_conversion_staging_retired(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, task_id: str
) -> bool:
    return await self.core.writer.queue_write_operation(_record_staging_retired, task_id)


def _record_staging_retired(connection: sqlite3.Connection, task_id: str) -> bool:
    return (
        connection.execute(
            f"""
        UPDATE unified_tasks SET progress_details = ?, updated_at_ms = ?
         WHERE task_id = ? AND task_type = ? AND owner_id = ?
           AND status IN ({terminal_task_status_placeholders()})
           AND (
               progress_details IN (?, ?) OR
               COALESCE(json_extract(result, '$.code') NOT IN (?, ?), 1)
           )
        """,
            (
                CONVERSION_STAGING_RETIRED,
                epoch_ms(),
                task_id,
                TASK_TYPE_FILE_EXPLORER_OP,
                TASK_OWNER_FILE_EXPLORER_CONVERT,
                *TERMINAL_TASK_STATUS_VALUES,
                CONVERSION_STAGING_RETIRABLE,
                CONVERSION_STAGING_RETIRED,
                *CONVERSION_RECOVERY_CODES,
            ),
        ).rowcount
        > 0
    )
