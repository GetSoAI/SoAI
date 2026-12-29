"""SoAI - Stored subagent parent-stream child transitions [backend/core/agent/subagent_parent_stream_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.tool_calls.status_values import (
    TOOL_CALL_STATUS_CANCELLED,
    TOOL_CALL_STATUS_ERROR,
    is_active_tool_call_status,
    is_terminal_tool_call_status,
)
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.agent.subagent_child_tool_calls import SubagentBackgroundChildUpdate
    from core.types.json import JSONDict

__all__ = (
    "CHILD_BACKGROUND_FIELD",
    "CHILD_OWNER_TASK_ID_FIELD",
    "SUBAGENT_CHILD_CANCELLED_MESSAGE",
    "SUBAGENT_CHILD_UNFINISHED_MESSAGE",
    "apply_stored_background_child_update",
    "fail_stored_running_background_children",
    "finalize_stored_subagent_stream",
)

CHILD_BACKGROUND_FIELD = "background"
CHILD_OWNER_TASK_ID_FIELD = "owner_task_id"
SUBAGENT_CHILD_CANCELLED_MESSAGE = "Subagent cancelled before the child tool call completed."
SUBAGENT_CHILD_UNFINISHED_MESSAGE = "Subagent finished before the child tool call completed."
_BACKGROUND_CHILD_RESTART_MESSAGE = "SoAI restarted before the background shell completed."
_SUBAGENT_STREAM_FIELD = "subagent_stream"
_TOOL_CALLS_FIELD = "tool_calls"
_TEXT_BLOCKS_FIELD = "text_blocks"


def apply_stored_background_child_update(
    stored_result: JSONDict,
    *,
    child_call_id: str,
    update: SubagentBackgroundChildUpdate,
) -> bool:
    stream = stored_result.get(_SUBAGENT_STREAM_FIELD)
    if not isinstance(stream, dict):
        return False
    tool_calls = stream.get(_TOOL_CALLS_FIELD)
    if not isinstance(tool_calls, list):
        return False
    for entry in tool_calls:
        if not isinstance(entry, dict) or entry.get("call_id") != child_call_id:
            continue
        status = entry.get("status")
        if not isinstance(status, str) or is_terminal_tool_call_status(status):
            return False
        if entry.get(CHILD_OWNER_TASK_ID_FIELD) != update.owner_task_id:
            return False
        entry["status"] = update.status
        entry["duration_ms"] = update.duration_ms
        if update.result_payload is not None:
            entry["result"] = update.result_payload
        if update.error_message is not None:
            entry["error"] = update.error_message
        return True
    return False


def _finalize_active_child(
    entry: JSONDict,
    *,
    status: str,
    error_message: str,
    completed_at_ms: int,
) -> None:
    started_at_ms = entry.get("started_at_ms")
    entry["status"] = status
    entry["error"] = error_message
    entry["duration_ms"] = (
        max(0, completed_at_ms - started_at_ms)
        if is_strict_int(started_at_ms) and started_at_ms >= 0
        else 0
    )


def _child_is_active(entry: JSONDict) -> bool:
    status = entry.get("status")
    return isinstance(status, str) and is_active_tool_call_status(status)


def finalize_stored_subagent_stream(
    stored_result: JSONDict,
    terminal_result: JSONDict,
    *,
    parent_status: str,
    completed_at_ms: int,
) -> tuple[JSONDict, int]:
    stored_stream = stored_result.get(_SUBAGENT_STREAM_FIELD)
    if not isinstance(stored_stream, dict):
        return terminal_result, 0
    child_status = (
        TOOL_CALL_STATUS_CANCELLED
        if parent_status == TOOL_CALL_STATUS_CANCELLED
        else TOOL_CALL_STATUS_ERROR
    )
    child_error = (
        SUBAGENT_CHILD_CANCELLED_MESSAGE
        if child_status == TOOL_CALL_STATUS_CANCELLED
        else SUBAGENT_CHILD_UNFINISHED_MESSAGE
    )
    stored_tool_calls = stored_stream.get(_TOOL_CALLS_FIELD)
    malformed_count = 0
    tool_calls = stored_tool_calls if isinstance(stored_tool_calls, list) else []
    for entry in tool_calls:
        if not isinstance(entry, dict):
            malformed_count += 1
            continue
        call_id = entry.get("call_id")
        status = entry.get("status")
        if (
            not isinstance(call_id, str)
            or not call_id.strip()
            or not isinstance(status, str)
            or not (is_active_tool_call_status(status) or is_terminal_tool_call_status(status))
        ):
            malformed_count += 1
            continue
        if not _child_is_active(entry):
            continue
        if entry.get(CHILD_BACKGROUND_FIELD) is True:
            _finalize_active_child(
                entry,
                status=TOOL_CALL_STATUS_ERROR,
                error_message=_BACKGROUND_CHILD_RESTART_MESSAGE,
                completed_at_ms=completed_at_ms,
            )
            continue
        _finalize_active_child(
            entry,
            status=child_status,
            error_message=child_error,
            completed_at_ms=completed_at_ms,
        )
    merged = dict(terminal_result)
    merged[_SUBAGENT_STREAM_FIELD] = {
        **stored_stream,
        _TOOL_CALLS_FIELD: tool_calls,
        _TEXT_BLOCKS_FIELD: stored_stream.get(_TEXT_BLOCKS_FIELD, []),
    }
    return merged, malformed_count


def fail_stored_running_background_children(
    stored_result: JSONDict,
    *,
    completed_at_ms: int,
) -> bool:
    stream = stored_result.get(_SUBAGENT_STREAM_FIELD)
    if not isinstance(stream, dict):
        return False
    tool_calls = stream.get(_TOOL_CALLS_FIELD)
    if not isinstance(tool_calls, list):
        return False
    changed = False
    for entry in tool_calls:
        if (
            isinstance(entry, dict)
            and entry.get(CHILD_BACKGROUND_FIELD) is True
            and _child_is_active(entry)
        ):
            _finalize_active_child(
                entry,
                status=TOOL_CALL_STATUS_ERROR,
                error_message=_BACKGROUND_CHILD_RESTART_MESSAGE,
                completed_at_ms=completed_at_ms,
            )
            changed = True
    return changed
