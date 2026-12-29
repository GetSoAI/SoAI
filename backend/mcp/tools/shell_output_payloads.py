"""SoAI - MCP shell output response payload assembly [backend/mcp/tools/shell_output_payloads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import ExitStack
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_then_cleanup,
)
from core.errors.exceptions import StateError
from core.terminal.shell_output_policy import DEFAULT_SHELL_OUTPUT_CHARS
from core.tool_calls.shell_output_projection import serialize_tool_result_for_storage
from core.tool_calls.status_values import TOOL_CALL_STATUS_RUNNING
from mcp.tools.tool_call_row_scope import active_tool_call_lacks_persisted_row

if TYPE_CHECKING:
    from core.mcp.protocols_main import ShellTranscriptProtocol
    from core.types.json import JSONDict
    from mcp.tools.internal_protocols import (
        MCPToolRuntimeSessionStoreProtocol,
        MCPUtilityToolsProtocol,
    )

__all__ = (
    "build_shell_incremental_output_payload",
    "build_shell_snapshot_output_payload",
    "build_shell_activity_output_payload",
)


async def build_shell_incremental_output_payload(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    session_id: int,
    limit: int,
    exit_code: int | None,
    status: str | None,
    max_chars: int = DEFAULT_SHELL_OUTPUT_CHARS,
) -> JSONDict:
    runtime_sessions = utility_tools.runtime_sessions
    transcript = runtime_sessions.get_shell_transcript(session_id)
    if transcript is None:
        raise StateError("Shell output is no longer retained.")
    with transcript.retain():
        async with transcript.incremental_request_lock:
            with ExitStack() as read_stack:
                payload = await uncancel_then_cleanup(
                    asyncio.to_thread(
                        read_stack.enter_context,
                        transcript.read_incremental_transaction(limit=limit, max_chars=max_chars),
                    ),
                    propagate_cancellation=True,
                    retain_resources_until_complete=True,
                )
                identity = utility_tools.active_tool_call_context.get(None)
                if identity is not None and not active_tool_call_lacks_persisted_row(utility_tools):
                    activity = build_shell_activity_output_payload(
                        runtime_sessions, session_id=session_id
                    )
                    if activity is not None:
                        persisted = await utility_tools.database_tool_calls.update_tool_call_result(
                            identity.storage_call_id,
                            status=TOOL_CALL_STATUS_RUNNING,
                            tool_result=serialize_tool_result_for_storage(
                                identity.tool_name, {"activity_output": activity}
                            ),
                        )
                        session = runtime_sessions.get_shell_session(session_id)
                        if (
                            persisted is not None
                            and session is not None
                            and session.output_text.end == activity["next_output_offset_chars"]
                        ):
                            session.output_delivery_stale = False
                payload["session_id"] = int(session_id)
                if exit_code is not None:
                    payload["exit_code"] = int(exit_code)
                if status is not None:
                    payload["status"] = status
                if current_task_has_pending_cancellation():
                    raise asyncio.CancelledError()
                return payload


def build_shell_snapshot_output_payload(
    transcript: ShellTranscriptProtocol,
    *,
    session_id: int,
    limit: int,
    exit_code: int | None,
    status: str | None,
    max_chars: int = DEFAULT_SHELL_OUTPUT_CHARS,
) -> JSONDict:
    payload = transcript.snapshot_page(limit=limit, max_chars=max_chars)
    payload["session_id"] = int(session_id)
    if exit_code is not None:
        payload["exit_code"] = int(exit_code)
    if status is not None:
        payload["status"] = status
    return payload


def build_shell_activity_output_payload(
    runtime_sessions: MCPToolRuntimeSessionStoreProtocol,
    *,
    session_id: int,
) -> JSONDict | None:
    session = runtime_sessions.get_shell_session(session_id)
    if session is None:
        return None
    span = session.output_text.snapshot()
    return {
        "session_id": session_id,
        "output": span.output,
        "output_offset_chars": span.start,
        "next_output_offset_chars": span.end,
        "output_is_snapshot": True,
    }
