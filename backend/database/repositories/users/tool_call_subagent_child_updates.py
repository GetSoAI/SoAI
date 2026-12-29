"""SoAI - Subagent background child tool-call transactions [backend/database/repositories/users/tool_call_subagent_child_updates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.agent.subagent_child_tool_calls import SubagentBackgroundChildUpdate
from core.agent.subagent_parent_stream_finalization import (
    apply_stored_background_child_update,
)
from core.database.requests import UpdateSubagentChildToolCallRequest
from core.errors.exceptions import ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict, parse_json_value_or_none
from core.tool_calls.status_values import TOOL_CALL_STATUS_RUNNING, is_terminal_tool_call_status
from database.core.query_execution import sync_fetch_one_as_dict
from database.repositories.users.tool_call_row_mapping import format_tool_call_row
from database.repositories.users.tool_call_validation import (
    require_non_empty_string_from_row,
    validate_non_negative_integer,
    validate_optional_string,
    validate_required_epoch_ms_integer,
    validate_status,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("sync_update_subagent_child_tool_call",)

_SUBAGENT_TOOL_NAME = "subagent_spawn"


def _validated_update(
    request: UpdateSubagentChildToolCallRequest,
) -> SubagentBackgroundChildUpdate:
    child_call_id = require_non_empty_string_from_row(request.child_call_id, "child_call_id")
    status = validate_status(
        request.status,
        operation="subagent child update",
        call_id=child_call_id,
    )
    if status != TOOL_CALL_STATUS_RUNNING and not is_terminal_tool_call_status(status):
        raise ValidationError("Subagent child update status must be running or terminal.")
    duration_ms = validate_non_negative_integer(request.duration_ms, "duration_ms")
    if duration_ms is None:
        raise ValidationError("Subagent child update duration_ms is required.")
    return SubagentBackgroundChildUpdate(
        owner_task_id=require_non_empty_string_from_row(request.owner_task_id, "owner_task_id"),
        status=status,
        duration_ms=duration_ms,
        error_message=validate_optional_string(request.error_message, "error_message"),
        result_payload=parse_json_value_or_none(request.tool_result, field="tool_result"),
    )


def sync_update_subagent_child_tool_call(
    conn: sqlite3.Connection,
    request: UpdateSubagentChildToolCallRequest,
) -> JSONDict | None:
    conv_id = require_non_empty_string_from_row(request.conv_id, "conv_id")
    parent_call_id = require_non_empty_string_from_row(request.parent_call_id, "parent_call_id")
    assistant_turn_at_ms = validate_required_epoch_ms_integer(
        request.assistant_turn_at_ms,
        "assistant_turn_at_ms",
    )
    model_variant_index = validate_non_negative_integer(
        request.model_variant_index,
        "model_variant_index",
    )
    if model_variant_index is None:
        raise ValidationError("Subagent child update model_variant_index is required.")
    update = _validated_update(request)
    row = sync_fetch_one_as_dict(
        conn.execute(
            """
            SELECT id, tool_result
            FROM webui_chat_tool_calls
            WHERE conv_id = ?
              AND assistant_turn_at_ms = ?
              AND model_variant_index = ?
              AND call_id = ?
              AND tool_name = ?
            ORDER BY created_at_ms DESC, id DESC
            LIMIT 1
            """,
            (
                conv_id,
                assistant_turn_at_ms,
                model_variant_index,
                parent_call_id,
                _SUBAGENT_TOOL_NAME,
            ),
        ),
    )
    if row is None:
        return None
    storage_call_id = require_non_empty_string_from_row(row.get("id"), "id")
    stored_result_text = row.get("tool_result")
    if not isinstance(stored_result_text, str) or not stored_result_text.strip():
        return None
    stored_result = parse_json_dict(stored_result_text, field="tool_result")
    if not apply_stored_background_child_update(
        stored_result,
        child_call_id=request.child_call_id,
        update=update,
    ):
        return None
    conn.execute(
        "UPDATE webui_chat_tool_calls SET tool_result = ? WHERE id = ?",
        (serialize_json_compact_stable_strict(stored_result), storage_call_id),
    )
    return format_tool_call_row(
        sync_fetch_one_as_dict(
            conn.execute(
                "SELECT * FROM webui_chat_tool_calls WHERE id = ? LIMIT 1",
                (storage_call_id,),
            ),
        ),
    )
