"""SoAI - Model-facing result recovery guidance [backend/core/tool_calls/tool_result_omission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.mcp.server_tool_risk import MCP_SERVER_CREDENTIAL_TOOLS, MCP_SERVER_HOST_COMMAND_TOOLS
from core.tool_calls.tool_result_prompt_primitives import safe_json_dumps
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_non_negative_strict_int

__all__ = (
    "build_tool_result_omission_stub_json",
    "result_continuation",
    "shell_read_coordinates",
    "text_page_keys",
    "can_read_retained_result",
)


def text_page_keys(tool_name: str, result: JSONValue) -> tuple[str, ...]:
    if tool_name not in ("read_file", "skill_read") or not isinstance(result, dict):
        return ()
    if "next_character_offset" not in result:
        return ()
    keys = (
        "content",
        "start_line",
        "character_offset",
        "next_character_offset",
        "next_offset",
        "source_relative",
    )
    return tuple(key for key in keys if key in result)


def can_read_retained_result(tool_name: str, result: JSONValue) -> bool:
    if tool_name in MCP_SERVER_CREDENTIAL_TOOLS or tool_name in MCP_SERVER_HOST_COMMAND_TOOLS:
        return False
    if tool_name == "ask_user" or tool_name.startswith("subagent_"):
        return False
    return not (
        tool_name == "memory_conversation_history"
        and isinstance(result, dict)
        and result.get("action") == "tool_result"
    )


def shell_read_coordinates(tool_name: str, result: JSONValue) -> JSONDict:
    if tool_name != "shell_output_read" or not isinstance(result, dict):
        return {}
    return {
        key: value
        for key in ("session_id", "output_offset_bytes")
        if is_non_negative_strict_int(value := result.get(key))
    }


def result_continuation(
    tool_name: str, result: JSONValue, iteration: int | None, tool_call_id: str = ""
) -> str:
    fields = result if isinstance(result, dict) else {}
    if tool_name in ("plan_get", "plan_write"):
        revision = fields.get("revision")
        suffix = f" with revision={revision}" if is_non_negative_strict_int(revision) else ""
        return f"Use plan_get{suffix}. Follow next_offset with the same revision."
    if tool_name in MCP_SERVER_HOST_COMMAND_TOOLS:
        session_id = fields.get("session_id")
        session = (
            f"session_id={session_id}"
            if is_non_negative_strict_int(session_id)
            else "the original session_id"
        )
        if tool_name == "shell_output_search":
            return f"Retry shell_output_search with {session}, the same query, case_sensitive and starting offset, and a smaller limit or max_output_tokens. Pass next_offset as offset until null."
        if tool_name == "shell_output_read":
            start = fields.get("output_offset_bytes")
            position = (
                f"output_offset_bytes={start} without offset or from_end"
                if is_non_negative_strict_int(start)
                else "the original starting position"
            )
            return (
                f"Retry shell_output_read with {session}, {position} and smaller max_output_tokens. "
                "Only after reading that page, pass its next_output_offset_bytes as output_offset_bytes while has_more."
            )
        return f"Use shell_output_read with {session}. Pass next_output_offset_bytes as output_offset_bytes without offset or from_end."
    if tool_name == "read_file" or (
        tool_name == "skill_read" and fields.get("activated") is not True
    ):
        read = (
            "skill_read with the same skill_id, path and source_relative setting"
            if tool_name == "skill_read"
            else "read_file with the same file_path, mode=slice, render=raw"
        )
        return (
            f"Use {read}. If the prompt omitted or cut page text, retry from the original position "
            "with limit=1 and a smaller character_limit. Otherwise use next_character_offset on "
            "start_line until null, then advance to next_offset."
        )
    if tool_name == "list_dir":
        return "Use list_dir with a smaller limit and follow next_offset."
    if not can_read_retained_result(tool_name, result):
        if tool_name == "memory_conversation_history":
            return "Request the same original page alone. Do not request the result of a page read."
        return ""
    if iteration is not None:
        return f"Use memory_conversation_history action=tool_result, iteration_index={iteration}, tool_call_id={safe_json_dumps(tool_call_id)}, offset=0. Follow next_offset. Do not repeat the operation."
    if tool_name == "grep_files":
        return "Use grep_files with a smaller head_limit and offset. Read individual matches with read_file."
    if tool_name == "glob_files":
        return "Narrow glob_files by path or pattern."
    return ""


def build_tool_result_omission_stub_json(
    *, tool_call_id: str, tool_name: str, result: JSONValue = None, continuation: str | None = None
) -> str:
    payload: JSONDict = {
        "__soai_tool_result_omitted__": True,
        "reason": "tool_result_prompt_budget_exceeded",
        "tool_call_id": tool_call_id,
        "tool_name": tool_name,
        **shell_read_coordinates(tool_name, result),
    }
    guidance = (
        result_continuation(tool_name, result, None) if continuation is None else continuation
    )
    if guidance:
        payload["continuation"] = guidance
    return safe_json_dumps(payload).strip()
