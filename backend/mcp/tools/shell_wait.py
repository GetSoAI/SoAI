"""SoAI - MCP utility tool: shell_wait [backend/mcp/tools/shell_wait.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from math import ceil
from typing import TYPE_CHECKING

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exceptions import PayloadTooLargeError, StateError
from core.logging.trace import get_logger
from core.mcp.shell_wait_policy import resolve_shell_wait_timeout_ms
from core.state.access import AccessAction
from core.terminal.shell_output_policy import resolve_max_output_chars
from core.timing.constants import ASYNC_POLL_SLICE_SEC
from mcp.tools.access_control import require_tool_action
from mcp.tools.argument_fields import reject_unexpected_parameters
from mcp.tools.error import MCPToolError, build_invalid_params_error, get_arg
from mcp.tools.internal_protocols import MCPUtilityToolsProtocol
from mcp.tools.shell_output_arguments import parse_shell_output_limit
from mcp.tools.shell_output_matching import ShellOutputLineMatcher, compile_shell_wait_pattern
from mcp.tools.shell_output_payloads import build_shell_incremental_output_payload
from mcp.tools.shell_session_cleanup import (
    ShellSessionCleanupDeps,
    require_shell_terminal_session_finalized,
)
from mcp.tools.shell_session_output_streaming import drain_shell_session_output_for_interval
from mcp.tools.shell_session_support import parse_session_id

if TYPE_CHECKING:
    from core.mcp.runtime_types import ShellSession
    from core.types.json import JSONDict

__all__ = ("tool_shell_wait",)

LOGGER_NAME_MCP_TOOLS_SHELL_WAIT = "SoAI.mcp.tools.shell_wait"
OPERATION_MCP_TOOLS_SHELL_WAIT_FINALIZE = "mcp.tools.shell_wait.finalize"
SHELL_WAIT_TOOL_NAME = "shell_wait"
SHELL_WAIT_STATUS_EXITED = "exited"
SHELL_WAIT_STATUS_MATCHED = "matched"
SHELL_WAIT_STATUS_TIMED_OUT = "timed_out"
SHELL_WAIT_STATUS_CLOSED = "closed"
_WAIT_SLICE_MS = 1_000
_ALLOWED_KEYS = frozenset({"session_id", "timeout_ms", "pattern", "max_output_tokens", "limit"})


def _require_owned_session(
    utility_tools: MCPUtilityToolsProtocol,
    session_id: int,
) -> ShellSession:
    owner_key = utility_tools.runtime_sessions.current_owner_key()
    session = utility_tools.runtime_sessions.get_shell_session(session_id)
    if session is None or session.owner_key != owner_key:
        raise MCPToolError(-32602, f"Unknown session_id: {session_id}")
    return session


async def _wait_for_session_event(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    session_id: int,
    deadline: MonotonicDeadline,
    max_output_chars: int,
    matcher: ShellOutputLineMatcher | None,
    was_running: bool,
) -> int | None:
    observe = (
        partial(
            matcher.observe_retained,
            pool=utility_tools.file_content_pool,
            deadline=MonotonicDeadline(deadline.deadline_monotonic + ASYNC_POLL_SLICE_SEC),
        )
        if matcher is not None
        else None
    )
    while True:
        drain_result = await drain_shell_session_output_for_interval(
            runtime_sessions=utility_tools.runtime_sessions,
            event_bus=utility_tools.event_bus,
            identity=utility_tools.active_tool_call_context.get(None),
            tool_name=SHELL_WAIT_TOOL_NAME,
            shell_session_id=session_id,
            wait_ms=min(_WAIT_SLICE_MS, ceil(deadline.remaining_seconds() * 1_000)),
            max_return_chars=max_output_chars,
            output_observer=observe,
        )
        session = utility_tools.runtime_sessions.get_shell_session(session_id)
        if drain_result.exit_code is not None:
            if observe is not None and session is not None:
                await observe(session, finish=True, include_previous_tail=was_running)
            return int(drain_result.exit_code)
        if matcher is not None and matcher.matched_line is not None:
            return None
        if session is None:
            return None
        if deadline.expired():
            return None


def _resolve_status(
    *,
    exit_code: int | None,
    session_open: bool,
    matcher: ShellOutputLineMatcher | None,
) -> str:
    if matcher is not None and matcher.matched_line is not None:
        return SHELL_WAIT_STATUS_MATCHED
    if exit_code is not None:
        return SHELL_WAIT_STATUS_EXITED
    return SHELL_WAIT_STATUS_TIMED_OUT if session_open else SHELL_WAIT_STATUS_CLOSED


async def tool_shell_wait(
    utility_tools: MCPUtilityToolsProtocol,
    arguments: JSONDict,
) -> JSONDict:
    reject_unexpected_parameters(arguments, _ALLOWED_KEYS)
    session_id = parse_session_id(get_arg(arguments, "session_id"))
    await require_tool_action(
        utility_tools,
        action=AccessAction.TERMINAL_USE,
        tool_name=SHELL_WAIT_TOOL_NAME,
    )
    if not utility_tools.config.get_bool("TOOLS.MCP.SHELL.ENABLED"):
        raise MCPToolError(
            -32603,
            "shell_wait is disabled because shell sessions are disabled by configuration (TOOLS.MCP.SHELL.ENABLED=false). Set TOOLS.MCP.SHELL.ENABLED=true in config.yaml to enable it.",
        )
    timeout_ms = resolve_shell_wait_timeout_ms(
        utility_tools.config,
        arguments.get("timeout_ms"),
        build_error=build_invalid_params_error,
    )
    pattern = compile_shell_wait_pattern(arguments.get("pattern"))
    max_output_chars = resolve_max_output_chars(arguments.get("max_output_tokens"))
    output_limit = parse_shell_output_limit(arguments.get("limit"))
    session = _require_owned_session(utility_tools, session_id)
    matcher = (
        ShellOutputLineMatcher(pattern, offset=session.output_drain_offset_chars)
        if pattern is not None
        else None
    )
    matching_error = None
    try:
        exit_code = await _wait_for_session_event(
            utility_tools,
            session_id=session_id,
            deadline=deadline_after(timeout_ms / 1_000),
            max_output_chars=max_output_chars,
            matcher=matcher,
            was_running=session.exit_code is None,
        )
    except (MCPToolError, PayloadTooLargeError, StateError) as exception:
        matching_error = exception
        exit_code = session.exit_code
    session_after = utility_tools.runtime_sessions.get_shell_session(session_id)
    if session_after is session and exit_code is not None and not session.background_watch_started:
        await require_shell_terminal_session_finalized(
            ShellSessionCleanupDeps(
                runtime_sessions=utility_tools.runtime_sessions,
                terminal=utility_tools.terminal,
                logger=get_logger(LOGGER_NAME_MCP_TOOLS_SHELL_WAIT),
            ),
            operation=OPERATION_MCP_TOOLS_SHELL_WAIT_FINALIZE,
            shell_session_id=session.session_id,
            terminal_session_id=session.terminal_session_id,
            session=session,
        )
    if matching_error is not None:
        raise matching_error
    status = _resolve_status(
        exit_code=exit_code,
        session_open=session_after is not None,
        matcher=matcher,
    )
    if session_after is None:
        closed_payload: JSONDict = {"session_id": session_id, "status": status, "output": ""}
        if matcher is not None and matcher.matched_line is not None:
            closed_payload["matched_line"] = matcher.matched_line
        return closed_payload
    payload = await build_shell_incremental_output_payload(
        utility_tools,
        session_id=session_id,
        limit=output_limit,
        exit_code=exit_code,
        status=status,
        max_chars=max_output_chars,
    )
    if matcher is not None and matcher.matched_line is not None:
        payload["matched_line"] = matcher.matched_line
    return payload
