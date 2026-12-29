"""SoAI - Subagent parent tool-call terminal transactions [backend/database/repositories/users/tool_call_subagent_parent_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.agent.subagent_parent_stream_finalization import (
    fail_stored_running_background_children,
    finalize_stored_subagent_stream,
)
from core.database.requests import SubagentParentToolCallFinalizationResult
from core.errors.exceptions import ValidationError
from core.logging.trace import get_logger
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from database.core.query_execution import (
    sync_fetch_changes_count,
    sync_fetch_one_as_dict,
)
from database.repositories.users.tool_call_row_mapping import format_tool_call_row
from database.repositories.users.tool_call_validation import (
    require_non_empty_string_from_row,
    validate_non_negative_integer,
    validate_optional_string,
    validate_required_epoch_ms_integer,
    validate_status,
    validate_status_completed_at_ms_pair,
    validate_terminal_status_error_message,
)

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = (
    "sync_fail_running_subagent_background_children",
    "sync_finalize_subagent_parent_tool_call_if_unfinished",
)

LOGGER_NAME = "SoAI.database.repositories.tool_call_subagent_parent_finalization"
_SUBAGENT_TOOL_NAME = "subagent_spawn"


def _merge_stored_stream_into_terminal_result(
    *,
    stored_result_text: JSONValue,
    terminal_result_text: str | None,
    parent_status: str,
    completed_at_ms: int,
    call_id: str,
) -> tuple[str | None, str | None]:
    if stored_result_text is None:
        return terminal_result_text, None
    if not isinstance(stored_result_text, str) or not stored_result_text.strip():
        return None, f"Unreadable stored subagent parent tool result (call_id={call_id})."
    if terminal_result_text is None:
        return None, None
    try:
        stored_result = parse_json_dict(stored_result_text, field="tool_result")
    except ValidationError:
        return None, f"Unreadable stored subagent parent tool result (call_id={call_id})."
    merged, malformed_count = finalize_stored_subagent_stream(
        stored_result,
        parse_json_dict(terminal_result_text, field="tool_result"),
        parent_status=parent_status,
        completed_at_ms=completed_at_ms,
    )
    corruption_message = (
        f"Stored subagent stream contains {malformed_count} malformed entries (call_id={call_id})."
        if malformed_count
        else None
    )
    return serialize_json_compact_stable_strict(merged), corruption_message


def sync_finalize_subagent_parent_tool_call_if_unfinished(
    conn: sqlite3.Connection,
    conv_id: str,
    parent_tool_call_id: str,
    parent_turn_id: str,
    parent_iteration_index: int,
    status: str,
    error_message: str | None,
    tool_result: str | None,
    duration_ms: int,
    completed_at_ms: int,
) -> SubagentParentToolCallFinalizationResult:
    normalized_conv_id = require_non_empty_string_from_row(conv_id, "conv_id")
    normalized_call_id = require_non_empty_string_from_row(parent_tool_call_id, "call_id")
    normalized_turn_id = require_non_empty_string_from_row(parent_turn_id, "turn_id")
    validated_iteration_index = validate_non_negative_integer(
        parent_iteration_index,
        "iteration_index",
    )
    if validated_iteration_index is None:
        return SubagentParentToolCallFinalizationResult(row=None)
    validated_status = validate_status(
        status,
        operation="subagent parent finalize",
        call_id=normalized_call_id,
    )
    validated_error_message = validate_optional_string(error_message, "error_message")
    validated_error_message = validate_terminal_status_error_message(
        validated_status,
        validated_error_message,
        operation="subagent parent finalize",
        call_id=normalized_call_id,
    )
    validated_duration_ms = validate_non_negative_integer(duration_ms, "duration_ms")
    validated_completed_at_ms = validate_required_epoch_ms_integer(
        completed_at_ms,
        "completed_at_ms",
    )
    validate_status_completed_at_ms_pair(
        validated_status,
        validated_completed_at_ms,
        operation="subagent parent finalize",
        call_id=normalized_call_id,
    )
    row = sync_fetch_one_as_dict(
        conn.execute(
            """
            SELECT id, tool_result
            FROM webui_chat_tool_calls
            WHERE conv_id = ?
              AND call_id = ?
              AND turn_id = ?
              AND iteration_index = ?
              AND tool_name = ?
              AND status IN ('pending', 'running')
            ORDER BY created_at_ms DESC, id DESC
            LIMIT 1
            """,
            (
                normalized_conv_id,
                normalized_call_id,
                normalized_turn_id,
                validated_iteration_index,
                _SUBAGENT_TOOL_NAME,
            ),
        ),
    )
    if row is None:
        return SubagentParentToolCallFinalizationResult(row=None)
    storage_call_id = require_non_empty_string_from_row(row.get("id"), "id")
    resolved_tool_result, corruption_message = _merge_stored_stream_into_terminal_result(
        stored_result_text=row.get("tool_result"),
        terminal_result_text=tool_result,
        parent_status=validated_status,
        completed_at_ms=validated_completed_at_ms,
        call_id=normalized_call_id,
    )
    conn.execute(
        """
        UPDATE webui_chat_tool_calls
           SET status = ?,
               tool_result = COALESCE(?, tool_result),
               error_message = COALESCE(?, error_message),
               duration_ms = COALESCE(?, duration_ms, 0),
               completed_at_ms = COALESCE(?, completed_at_ms)
         WHERE id = ?
           AND status IN ('pending', 'running')
        """,
        (
            validated_status,
            resolved_tool_result,
            validated_error_message,
            validated_duration_ms,
            validated_completed_at_ms,
            storage_call_id,
        ),
    )
    if sync_fetch_changes_count(conn) < 1:
        return SubagentParentToolCallFinalizationResult(row=None)
    if corruption_message is not None and resolved_tool_result is None:
        return SubagentParentToolCallFinalizationResult(
            row=None, corruption_message=corruption_message
        )
    return SubagentParentToolCallFinalizationResult(
        corruption_message=corruption_message,
        row=format_tool_call_row(
            sync_fetch_one_as_dict(
                conn.execute(
                    "SELECT * FROM webui_chat_tool_calls WHERE id = ? LIMIT 1",
                    (storage_call_id,),
                ),
            ),
        ),
    )


def sync_fail_running_subagent_background_children(
    conn: sqlite3.Connection,
    completed_at_ms: int,
    limit: int,
) -> int:
    validated_completed_at_ms = validate_required_epoch_ms_integer(
        completed_at_ms,
        "completed_at_ms",
    )
    page_size = validate_non_negative_integer(limit, "limit")
    if page_size is None or page_size == 0:
        raise ValidationError("Subagent background child sweep limit must be positive.")
    after_id = ""
    updated_count = 0
    while True:
        rows = conn.execute(
            """
            SELECT id, call_id, tool_result
            FROM webui_chat_tool_calls
            WHERE tool_name = ?
              AND status NOT IN ('pending', 'running')
              AND instr(tool_result, '"background"') > 0
              AND id > ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (_SUBAGENT_TOOL_NAME, after_id, page_size),
        ).fetchall()
        if not rows:
            return updated_count
        after_id = str(rows[-1]["id"])
        for row in rows:
            try:
                stored_result = parse_json_dict(str(row["tool_result"]), field="tool_result")
            except ValidationError:
                get_logger(LOGGER_NAME).warning(
                    "Skipped unreadable subagent parent tool result (call_id=%s).",
                    row["call_id"],
                )
                continue
            if not fail_stored_running_background_children(
                stored_result,
                completed_at_ms=validated_completed_at_ms,
            ):
                continue
            conn.execute(
                "UPDATE webui_chat_tool_calls SET tool_result = ? WHERE id = ?",
                (serialize_json_compact_stable_strict(stored_result), row["id"]),
            )
            updated_count += 1
