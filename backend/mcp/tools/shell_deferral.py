"""SoAI - Shell background deferral handoff [backend/mcp/tools/shell_deferral.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.agent.subagent_child_tool_calls import resolve_subagent_child_tool_call_target
from core.concurrency.cancellation_cleanup import (
    cancellation_cleanup,
    uncancel_then_cleanup,
)
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.tool_calls.deferred_tool_call_signal import mark_result_deferred
from mcp.tools.internal_protocols import MCPUtilityToolsProtocol
from mcp.tools.shell_session_cleanup import (
    ShellSessionCleanupDeps,
    close_shell_session_resources,
)
from mcp.tools.tool_call_row_scope import active_tool_call_lacks_persisted_row

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "detach_running_shell_on_cancellation",
    "maybe_defer_background_shell",
)

OPERATION_SHELL_DETACH = "mcp.tools.shell_deferral.detach"


async def maybe_defer_background_shell(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    tty: bool,
    run_in_background: bool,
    shell_session_id: int,
    terminal_session_id: str,
    max_output_chars: int,
    output_limit: int,
    accepted_result: JSONDict,
) -> JSONDict | None:
    if not (tty or run_in_background):
        return None
    service = utility_tools.shell_background_service
    identity = utility_tools.active_tool_call_context.get(None)
    if service is None or identity is None:
        return None
    if identity.turn_id is None or identity.iteration_index is None:
        return None
    request_context = utility_tools.active_request_context.get(None)
    child_target = resolve_subagent_child_tool_call_target(request_context, identity)
    if child_target is None and active_tool_call_lacks_persisted_row(utility_tools):
        return None
    trace_id = request_context.trace_id if request_context is not None else ""
    start_result = await cancellation_cleanup(
        service.start_background_shell_watch(
            runtime_sessions=utility_tools.runtime_sessions,
            terminal=utility_tools.terminal,
            identity=identity,
            shell_session_id=shell_session_id,
            terminal_session_id=terminal_session_id,
            tty=tty,
            max_output_chars=max_output_chars,
            output_limit=output_limit,
            trace_id=trace_id,
            accepted_result=accepted_result,
            child_target=child_target,
        ),
        propagate_cancellation=True,
    )
    session = utility_tools.runtime_sessions.get_shell_session(shell_session_id)
    if session is not None:
        session.background_watch_started = True
    owner_task_id = str(start_result.get("owner_task_id") or "").strip()
    return mark_result_deferred(
        accepted_result,
        owner_task_id=owner_task_id,
        accepted_state_persisted=True,
    )


def _conversation_shell_teardown_active(utility_tools: MCPUtilityToolsProtocol) -> bool:
    service = utility_tools.shell_background_service
    identity = utility_tools.active_tool_call_context.get(None)
    return (
        service is not None
        and identity is not None
        and service.is_conversation_shell_teardown_active(identity.conv_id)
    )


async def _detach_or_close_shell(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    cleanup_deps: ShellSessionCleanupDeps,
    shell_session_id: int,
    terminal_session_id: str,
    tty: bool,
    max_output_chars: int,
    output_limit: int,
) -> None:
    session = utility_tools.runtime_sessions.get_shell_session(shell_session_id)
    if session is not None and session.background_watch_started:
        return
    detached = False
    if (
        session is not None
        and session.exit_code is None
        and not _conversation_shell_teardown_active(utility_tools)
    ):
        try:
            detached = (
                await maybe_defer_background_shell(
                    utility_tools,
                    accepted_result={"session_id": shell_session_id, "status": "running"},
                    run_in_background=True,
                    tty=tty,
                    terminal_session_id=terminal_session_id,
                    shell_session_id=shell_session_id,
                    output_limit=output_limit,
                    max_output_chars=max_output_chars,
                )
                is not None
            )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            log_exception(
                cleanup_deps.logger,
                exception,
                message="Failed to detach a running shell; closing it instead.",
                operation=OPERATION_SHELL_DETACH,
                details={"shell_session_id": shell_session_id},
            )
    if detached:
        return
    await close_shell_session_resources(
        cleanup_deps,
        operation=OPERATION_SHELL_DETACH,
        shell_session_id=shell_session_id,
        terminal_session_id=terminal_session_id,
    )


async def detach_running_shell_on_cancellation(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    cleanup_deps: ShellSessionCleanupDeps,
    shell_session_id: int,
    terminal_session_id: str,
    tty: bool,
    max_output_chars: int,
    output_limit: int,
) -> None:
    await uncancel_then_cleanup(
        _detach_or_close_shell(
            utility_tools,
            cleanup_deps=cleanup_deps,
            shell_session_id=shell_session_id,
            terminal_session_id=terminal_session_id,
            tty=tty,
            max_output_chars=max_output_chars,
            output_limit=output_limit,
        ),
    )
