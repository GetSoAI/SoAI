"""SoAI - Bounded conversation-owned image source inference [backend/database/repositories/tasks/studio_conversation_sources.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from functools import partial
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import NotFoundError, ValidationError
from core.studio.account_access import resolve_studio_artifact_access
from core.studio.image_publication import image_receipt_workspace_path
from core.studio.tool_intent import StudioConversationLineage
from core.studio.tool_operations import LOCAL_IMAGE_TOOL_NAMES
from core.types.json import JSONDict
from database.core.query_execution import query_to_dicts
from database.core.read_transaction import run_read_transaction
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.core.sqlite_progress import sqlite_progress_handler
from database.core.sqlite_values import SQLiteValue
from database.repositories.tasks.account_access import read_human_account_policy
from database.repositories.tasks.studio_output_records import resolve_owned_studio_image
from database.repositories.tasks.studio_provenance import resolve_saved_studio_output

if TYPE_CHECKING:
    from database.repositories.tasks.image_task_state import PersistedImageTaskState
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("infer_studio_conversation_source",)

_CONVERSATION_SOURCE_WINDOW = 32
_CONVERSATION_QUERY_STEP_COUNT = 1000
_CONVERSATION_QUERY_STEP_BATCHES = 100


def _conversation_source_query() -> tuple[str, tuple[str, ...]]:
    tool_names = tuple(sorted(LOCAL_IMAGE_TOOL_NAMES))
    placeholders = ", ".join("?" for _ in tool_names)
    query = f"""
SELECT json_extract(calls.tool_result, '$.studio_task.task_id') AS task_id,
       json_extract(calls.tool_result, '$.studio_task.output_index') AS output_index
  FROM webui_chat_tool_calls AS calls
  JOIN webui_conversations AS conversations ON conversations.id = calls.conv_id
  JOIN webui_messages AS message ON message.conv_id = calls.conv_id
       AND message.role = 'assistant' AND message.message_type = 'chat'
       AND message.assistant_turn_at_ms = calls.assistant_turn_at_ms
       AND message.model_variant_index = calls.model_variant_index
 WHERE calls.conv_id = ?
   AND conversations.user_id = ?
   AND calls.status = 'completed'
   AND calls.tool_name IN ({placeholders})
   AND (calls.turn_id IS NULL OR EXISTS (
       SELECT 1 FROM webui_agent_turns AS turn
       WHERE turn.conv_id = calls.conv_id AND turn.user_id = conversations.user_id
         AND turn.turn_id = calls.turn_id AND turn.turn_scope = 'root'
         AND turn.status != 'abandoned'))
   AND ((calls.assistant_turn_at_ms < ? AND calls.model_variant_index = 0)
        OR (calls.assistant_turn_at_ms = ? AND calls.model_variant_index = ?))
   AND json_type(calls.tool_result, '$.studio_task.task_id') = 'text'
   AND json_type(calls.tool_result, '$.studio_task.output_index') = 'integer'
   AND coalesce(json_extract(calls.tool_result, '$.workspace_path'), ?) = ?
 ORDER BY calls.assistant_turn_at_ms DESC, calls.model_variant_index DESC, calls.sequence_index DESC
 LIMIT ?
"""
    return query, tool_names


async def _infer_conversation_source(
    connection: aiosqlite.Connection, lineage: StudioConversationLineage, workspace_path: str
) -> JSONDict | None:
    query, tool_names = _conversation_source_query()
    normalized_path = workspace_path.replace("\\", "/")
    remaining = _CONVERSATION_QUERY_STEP_BATCHES

    def interrupt_exhausted_query() -> bool:
        nonlocal remaining
        remaining -= 1
        return remaining <= 0

    async with sqlite_progress_handler(
        connection,
        interrupt_exhausted_query,
        _CONVERSATION_QUERY_STEP_COUNT,
        cleanup_message="Conversation source query cleanup failed.",
    ):
        try:
            rows = await query_to_dicts(
                connection,
                query,
                (
                    lineage.conv_id,
                    lineage.user_id,
                    *tool_names,
                    lineage.assistant_turn_at_ms,
                    lineage.assistant_turn_at_ms,
                    lineage.model_variant_index,
                    normalized_path,
                    normalized_path,
                    _CONVERSATION_SOURCE_WINDOW + 1,
                ),
            )
        except aiosqlite.OperationalError as exception:
            if remaining <= 0 and exception.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT:
                return None
            raise

    if not rows or len(rows) > _CONVERSATION_SOURCE_WINDOW:
        return None
    account, policy = await read_human_account_policy(connection, lineage.user_id)
    user = resolve_studio_artifact_access(account, policy)
    identities = tuple(
        dict.fromkeys(
            (
                coerce_required_nonempty_str_from_sqlite_row(row, "task_id"),
                coerce_required_int_from_sqlite_row(row, "output_index"),
            )
            for row in rows
        )
    )
    pairs = ", ".join("(?, ?)" for _ in identities)
    values: tuple[SQLiteValue, ...] = tuple(value for pair in identities for value in pair)
    artifacts = await query_to_dicts(
        connection,
        f"""WITH selected(task_id, requested_index) AS (VALUES {pairs})
            SELECT task.*, archive.outcome, archive.execution_snapshot, archive.output_index,
                   selected.requested_index
            FROM selected
            CROSS JOIN unified_tasks AS task ON task.task_id = selected.task_id
            LEFT JOIN studio_output_archive AS archive ON archive.task_id = task.task_id
                AND archive.output_index = selected.requested_index
            WHERE task.user_id = ?""",
        (*values, lineage.user_id),
    )
    tasks: dict[str, PersistedImageTaskState | None] = {}
    match: JSONDict | None = None
    for row in artifacts:
        task_id = coerce_required_nonempty_str_from_sqlite_row(row, "task_id")
        index = coerce_required_int_from_sqlite_row(row, "requested_index")
        try:
            if task_id not in tasks:
                tasks[task_id] = None
                tasks[task_id] = resolve_owned_studio_image(row)
            receipt, workspace = resolve_saved_studio_output(row, tasks[task_id], task_id, index)
        except (NotFoundError, ValidationError):
            continue
        if (
            user.get("workspace_path") == workspace
            and image_receipt_workspace_path(receipt) == normalized_path
        ):
            if match is not None:
                return None
            match = {"task_id": task_id, "index": index, "sha256": receipt.sha256_hex}
    return match


async def infer_studio_conversation_source(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    lineage: StudioConversationLineage,
    workspace_path: str,
) -> JSONDict | None:
    return await self.core.reader.execute_read(
        run_read_transaction,
        partial(_infer_conversation_source, lineage=lineage, workspace_path=workspace_path),
    )
