"""SoAI - Structured subagent parent tool call update models [backend/features/agent/subagents/parent_tool_call_update_models.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.agent.status_values import SUBAGENT_STATUS_CANCELLED
from core.agent.subagent_child_tool_calls import SubagentBackgroundChildUpdate
from core.agent.subagent_parent_stream_finalization import (
    CHILD_BACKGROUND_FIELD,
    CHILD_OWNER_TASK_ID_FIELD,
    SUBAGENT_CHILD_CANCELLED_MESSAGE,
    SUBAGENT_CHILD_UNFINISHED_MESSAGE,
)
from core.assistant_timeline.tool_result_truncation import (
    TIMELINE_TOOL_RESULT_OUTPUT_INLINE_MAX_CHARS,
)
from core.errors.exceptions import ValidationError
from core.tool_calls.status_values import (
    TOOL_CALL_STATUS_CANCELLED,
    TOOL_CALL_STATUS_ERROR,
    TOOL_CALL_STATUS_RUNNING,
    is_terminal_tool_call_status,
)
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.execution.protocols import SubagentSnapshot
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "ChildToolCallState",
    "BackgroundChildState",
    "apply_background_child_state",
    "finalize_unfinished_child_tool_calls",
    "TextBlockState",
    "build_live_subagent_record",
    "build_subagent_parent_tool_result",
    "normalize_result_with_output_delta",
    "order_child_tool_call_payloads",
    "running_background_shell_ids",
)


def _append_capped_output(existing_output: str, delta: str) -> str:
    if not delta:
        return existing_output
    next_output = f"{existing_output}{delta}"
    if len(next_output) <= TIMELINE_TOOL_RESULT_OUTPUT_INLINE_MAX_CHARS:
        return next_output
    return next_output[len(next_output) - TIMELINE_TOOL_RESULT_OUTPUT_INLINE_MAX_CHARS :]


def normalize_result_with_output_delta(
    existing_result: JSONValue | None,
    output_delta: str,
) -> JSONValue:
    if not output_delta:
        return existing_result if existing_result is not None else {"output": ""}
    if isinstance(existing_result, dict):
        existing_output = existing_result.get("output")
        next_result = dict(existing_result)
        next_result["output"] = _append_capped_output(
            existing_output if isinstance(existing_output, str) else "",
            output_delta,
        )
        return next_result
    normalized_result: JSONDict = {}
    if existing_result is not None:
        normalized_result["value"] = existing_result
    normalized_result["output"] = _append_capped_output("", output_delta)
    return normalized_result


@dataclass(slots=True)
class TextBlockState:
    text: str
    started_at_ms: int
    block_index: int
    stream_order: int

    def to_json_dict(self) -> JSONDict:
        return {
            "text": self.text,
            "started_at_ms": self.started_at_ms,
            "block_index": self.block_index,
            "stream_order": self.stream_order,
        }


def build_subagent_parent_tool_result(
    *,
    subagent_record: JSONDict | None,
    child_tool_calls: list[JSONDict],
    text_blocks: list[TextBlockState],
) -> JSONDict:
    if subagent_record is None:
        raise ValidationError("Structured subagent parent tool result requires subagent.")
    payload: JSONDict = {
        "subagent": subagent_record,
        "subagent_stream": {
            "tool_calls": child_tool_calls,
            "text_blocks": [block.to_json_dict() for block in text_blocks],
        },
    }
    return payload


def build_live_subagent_record(
    *,
    snapshot: SubagentSnapshot,
    result_text: str | None,
    token_usage: JSONDict | None,
) -> JSONDict:
    return {
        "subagent_id": snapshot.subagent_id,
        "execution_type": snapshot.execution_type,
        "owner_task_id": snapshot.owner_task_id,
        "status": snapshot.status,
        "status_message": snapshot.status_message,
        "mode": snapshot.mode,
        "display_name": snapshot.display_name,
        "conv_id": snapshot.conv_id,
        "parent_turn_id": snapshot.parent_turn_id,
        "parent_tool_call_id": snapshot.parent_tool_call_id,
        "parent_iteration_index": snapshot.parent_iteration_index,
        "started_at_ms": snapshot.started_at_ms,
        "updated_at_ms": snapshot.updated_at_ms,
        "finished_at_ms": snapshot.finished_at_ms,
        "requested_model": snapshot.requested_model,
        "result_text": result_text,
        "error_message": snapshot.error_message,
        "error_type": snapshot.error_type,
        "token_usage": token_usage,
    }


@dataclass(slots=True)
class ChildToolCallState:
    call_id: str
    tool_name: str
    order_index: int
    stream_order: int
    content_index_before: int
    sequence_index: int | None = None
    started_at_ms: int | None = None
    duration_ms: int | None = None
    status: str = "pending"
    arguments: JSONValue | None = None
    result: JSONValue | None = None
    error: str | None = None
    code_diffs: list[JSONDict] | None = None
    background_owner_task_id: str | None = None

    def to_json_dict(self) -> JSONDict:
        stream_order, started_at_ms, sequence_index, _, _ = _resolve_child_tool_call_ordering_key(
            self,
        )
        payload: JSONDict = {
            "call_id": self.call_id,
            "tool_name": self.tool_name,
            "status": self.status,
            "sequence_index": sequence_index,
            "started_at_ms": started_at_ms,
            "stream_order": stream_order,
            "content_index_before": self.content_index_before,
        }
        if self.duration_ms is not None:
            payload["duration_ms"] = self.duration_ms
        if self.arguments is not None:
            payload["arguments"] = self.arguments
        if self.result is not None:
            payload["result"] = self.result
        if self.code_diffs is not None:
            payload["code_diffs"] = [dict(entry) for entry in self.code_diffs]
        if isinstance(self.error, str) and self.error.strip():
            payload["error"] = self.error.strip()
        if self.background_owner_task_id is not None:
            payload[CHILD_BACKGROUND_FIELD] = True
            payload[CHILD_OWNER_TASK_ID_FIELD] = self.background_owner_task_id
        return payload


def _resolve_child_tool_call_ordering_key(
    item: ChildToolCallState,
) -> tuple[int, int, int, int, str]:
    if not is_strict_int(item.stream_order) or item.stream_order < 0:
        raise ValidationError("Subagent child tool call stream_order is required.")
    if not is_strict_int(item.started_at_ms) or item.started_at_ms < 0:
        raise ValidationError("Subagent child tool call started_at_ms is required.")
    if not is_strict_int(item.sequence_index) or item.sequence_index < 0:
        raise ValidationError("Subagent child tool call sequence_index is required.")
    if not is_strict_int(item.content_index_before) or item.content_index_before < 0:
        raise ValidationError("Subagent child tool call content_index_before is required.")
    return (
        item.stream_order,
        item.started_at_ms,
        item.sequence_index,
        item.order_index,
        item.call_id,
    )


def order_child_tool_call_payloads(child_tool_calls: list[ChildToolCallState]) -> list[JSONDict]:
    ordered = sorted(
        child_tool_calls,
        key=_resolve_child_tool_call_ordering_key,
    )
    return [item.to_json_dict() for item in ordered]


@dataclass(slots=True)
class BackgroundChildState:
    owner_task_id: str
    result: JSONValue
    terminal_update: SubagentBackgroundChildUpdate | None = None


def update_background_child_state(
    background: BackgroundChildState, update: SubagentBackgroundChildUpdate
) -> None:
    if update.status == TOOL_CALL_STATUS_RUNNING:
        if update.result_payload is not None:
            background.result = update.result_payload
    else:
        background.terminal_update = update


def apply_background_child_state(
    child_tool_call: ChildToolCallState,
    background: BackgroundChildState,
) -> None:
    child_tool_call.background_owner_task_id = background.owner_task_id
    child_tool_call.status = TOOL_CALL_STATUS_RUNNING
    child_tool_call.result = background.result
    child_tool_call.error = None
    child_tool_call.duration_ms = None
    terminal_update = background.terminal_update
    if terminal_update is None:
        return
    child_tool_call.status = terminal_update.status
    child_tool_call.duration_ms = terminal_update.duration_ms
    if terminal_update.result_payload is not None:
        child_tool_call.result = terminal_update.result_payload
    child_tool_call.error = terminal_update.error_message


def finalize_unfinished_child_tool_calls(
    child_tool_calls: list[ChildToolCallState],
    subagent_status: str,
    terminal_timestamp_ms: int,
) -> None:
    child_terminal_status = (
        TOOL_CALL_STATUS_CANCELLED
        if subagent_status == SUBAGENT_STATUS_CANCELLED
        else TOOL_CALL_STATUS_ERROR
    )
    for child_tool_call in child_tool_calls:
        if is_terminal_tool_call_status(child_tool_call.status):
            continue
        if child_tool_call.background_owner_task_id is not None:
            continue
        child_tool_call.status = child_terminal_status
        child_started_at_ms = (
            int(child_tool_call.started_at_ms)
            if is_strict_int(child_tool_call.started_at_ms) and child_tool_call.started_at_ms >= 0
            else terminal_timestamp_ms
        )
        child_tool_call.duration_ms = max(
            0,
            terminal_timestamp_ms - child_started_at_ms,
        )
        child_tool_call.error = (
            SUBAGENT_CHILD_CANCELLED_MESSAGE
            if child_terminal_status == TOOL_CALL_STATUS_CANCELLED
            else SUBAGENT_CHILD_UNFINISHED_MESSAGE
        )


def running_background_shell_ids(
    background_children: Iterable[BackgroundChildState],
) -> tuple[int, ...]:
    running_ids: list[int] = []
    for background in background_children:
        if background.terminal_update is not None or not isinstance(background.result, dict):
            continue
        session_id = background.result.get("session_id")
        if is_strict_int(session_id):
            running_ids.append(session_id)
    return tuple(running_ids)
