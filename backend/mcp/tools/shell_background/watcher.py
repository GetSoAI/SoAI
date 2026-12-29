"""SoAI - Background shell-session watch loop and finalization [backend/mcp/tools/shell_background/watcher.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.public_projection import project_public_error
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.execution.owned_execution_tasks import mark_owned_execution_running
from core.logging.rate_limited_logger import RateLimitedLogger
from core.terminal.shell_output_policy import SHELL_OUTPUT_FLUSH_INTERVAL_MS
from core.timing.monotonic import monotonic_ms
from core.timing.retry_backoff import compute_exponential_backoff_milliseconds
from core.tool_calls.status_values import (
    TOOL_CALL_STATUS_CANCELLED,
    TOOL_CALL_STATUS_COMPLETED,
    TOOL_CALL_STATUS_ERROR,
    TOOL_CALL_STATUS_RUNNING,
)
from mcp.tools.shell_output_payloads import (
    build_shell_activity_output_payload,
    build_shell_snapshot_output_payload,
)
from mcp.tools.shell_session_cleanup import (
    ShellSessionCleanupDeps,
    close_shell_session_resources,
    require_shell_terminal_session_finalized,
)

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from core.terminal.protocols import TerminalServiceProtocol
    from core.tool_calls.current_tool_call import CurrentToolCallIdentity
    from core.tool_calls.protocols import DeferredToolCallResultSinkProtocol
    from core.types.json import JSONValue
    from mcp.tools.internal_protocols import MCPToolRuntimeSessionStoreProtocol

__all__ = (
    "ShellBackgroundWatch",
    "run_background_shell_watch",
)

OPERATION_SHELL_BACKGROUND_WATCH = "mcp.tools.shell_background.watch"


@dataclass(frozen=True, slots=True)
class ShellBackgroundWatch:
    task_registry: TaskRegistryProtocol
    owner_task_id: str
    result_sink: DeferredToolCallResultSinkProtocol
    logger: LoggerProtocol
    runtime_sessions: MCPToolRuntimeSessionStoreProtocol
    terminal: TerminalServiceProtocol
    identity: CurrentToolCallIdentity
    shell_session_id: int
    terminal_session_id: str
    tty: bool
    max_output_chars: int
    output_limit: int
    started_ms: int


def _elapsed_ms(started_ms: int) -> int:
    return max(0, monotonic_ms() - started_ms)


async def _snapshot_result(watch: ShellBackgroundWatch, exit_code: int | None) -> JSONValue:
    transcript = watch.runtime_sessions.get_shell_transcript(watch.shell_session_id)
    if transcript is None:
        raise StateError("Shell transcript is no longer retained.")
    with transcript.retain():
        return await uncancel_then_cleanup(
            asyncio.to_thread(
                build_shell_snapshot_output_payload,
                transcript,
                session_id=watch.shell_session_id,
                limit=watch.output_limit,
                exit_code=exit_code,
                status=None,
                max_chars=watch.max_output_chars,
            ),
            propagate_cancellation=True,
            retain_resources_until_complete=True,
        )


async def _cleanup_watch_session(
    watch: ShellBackgroundWatch,
    *,
    retain_runtime_session: bool,
) -> None:
    cleanup_deps = ShellSessionCleanupDeps(
        runtime_sessions=watch.runtime_sessions,
        terminal=watch.terminal,
        logger=watch.logger,
    )
    if retain_runtime_session:
        await require_shell_terminal_session_finalized(
            cleanup_deps,
            operation=OPERATION_SHELL_BACKGROUND_WATCH,
            shell_session_id=watch.shell_session_id,
            terminal_session_id=watch.terminal_session_id,
        )
        return
    await close_shell_session_resources(
        cleanup_deps,
        operation=OPERATION_SHELL_BACKGROUND_WATCH,
        shell_session_id=watch.shell_session_id,
        terminal_session_id=watch.terminal_session_id,
    )


async def _wait_for_exit(watch: ShellBackgroundWatch) -> int | None:
    exit_code: int | None = None
    previous_result: JSONValue = None
    previous_output_end = -1
    retry_attempt = 0
    retry_at_ms = 0
    healthy_since_ms: int | None = None
    diagnostics = RateLimitedLogger(interval_seconds=60.0)
    while True:
        exists, exit_code = watch.runtime_sessions.peek_shell_session_exit(watch.shell_session_id)
        if not exists or exit_code is not None:
            return exit_code
        now_ms = monotonic_ms()
        if now_ms >= retry_at_ms:
            try:
                result = await _snapshot_result(watch, None)
                session = watch.runtime_sessions.get_shell_session(watch.shell_session_id)
                output_end = session.output_text.end if session is not None else 0
                if (
                    result != previous_result
                    or output_end != previous_output_end
                    or session is not None
                    and session.output_delivery_stale
                ):
                    await watch.result_sink.update(
                        status=TOOL_CALL_STATUS_RUNNING,
                        duration_ms=_elapsed_ms(watch.started_ms),
                        error_message=None,
                        result_payload=result,
                        activity_output=build_shell_activity_output_payload(
                            watch.runtime_sessions,
                            session_id=watch.shell_session_id,
                        ),
                    )
                    previous_output_end = output_end
                    if session is not None and session.output_text.end == output_end:
                        session.output_delivery_stale = False
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                healthy_since_ms = None
                retry_at_ms = now_ms + compute_exponential_backoff_milliseconds(
                    retry_attempt,
                    base_milliseconds=1000,
                    maximum_milliseconds=30000,
                    jitter_milliseconds=250,
                )
                retry_attempt = min(5, retry_attempt + 1)
                emit, _ = diagnostics.should_emit()
                if emit:
                    log_exception(
                        watch.logger,
                        coerce_to_soai_error(exception, operation=OPERATION_SHELL_BACKGROUND_WATCH),
                        message="Background shell output updates are unavailable; the shell continues running.",
                        operation=OPERATION_SHELL_BACKGROUND_WATCH,
                        level="warning",
                        details={"session_id": watch.shell_session_id},
                    )
            else:
                previous_result = result
                retry_at_ms = 0
                if healthy_since_ms is None:
                    healthy_since_ms = now_ms
                if now_ms - healthy_since_ms >= 30000:
                    retry_attempt = 0
        await asyncio.sleep(SHELL_OUTPUT_FLUSH_INTERVAL_MS / 1000)


async def _finalize_watch(
    watch: ShellBackgroundWatch,
    *,
    status: str,
    error_message: str | None,
    exit_code: int | None,
) -> None:
    try:
        result_payload = await _snapshot_result(watch, exit_code)
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        if status == TOOL_CALL_STATUS_COMPLETED:
            raise
        result_payload = None
        if status == TOOL_CALL_STATUS_CANCELLED:
            log_exception(
                watch.logger,
                coerce_to_soai_error(exception, operation=OPERATION_SHELL_BACKGROUND_WATCH),
                message="Cancelled shell output could not be read.",
                operation=OPERATION_SHELL_BACKGROUND_WATCH,
                level="warning",
                details={"session_id": watch.shell_session_id},
            )
    await watch.result_sink.update(
        status=status,
        duration_ms=_elapsed_ms(watch.started_ms),
        error_message=error_message,
        result_payload=result_payload,
        activity_output=build_shell_activity_output_payload(
            watch.runtime_sessions,
            session_id=watch.shell_session_id,
        ),
    )


async def run_background_shell_watch(watch: ShellBackgroundWatch) -> str:
    retain_runtime_session = False
    exit_code: int | None = None
    try:
        await mark_owned_execution_running(
            watch.task_registry,
            owner_task_id=watch.owner_task_id,
            status_message="Running shell",
        )
        exit_code = await _wait_for_exit(watch)
        await _finalize_watch(
            watch,
            status=TOOL_CALL_STATUS_COMPLETED,
            error_message=None,
            exit_code=exit_code,
        )
        retain_runtime_session = True
        return TOOL_CALL_STATUS_COMPLETED
    except asyncio.CancelledError:
        await uncancel_then_cleanup(
            _finalize_watch(
                watch,
                status=TOOL_CALL_STATUS_CANCELLED,
                error_message="Shell cancelled.",
                exit_code=None,
            ),
        )
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        retain_runtime_session = exit_code is not None
        coerced = coerce_to_soai_error(
            exception,
            operation=OPERATION_SHELL_BACKGROUND_WATCH,
        )
        log_exception(
            watch.logger,
            coerced,
            message="Background shell session watch failed.",
            operation=OPERATION_SHELL_BACKGROUND_WATCH,
            details={"session_id": watch.shell_session_id},
        )
        await _finalize_watch(
            watch,
            status=TOOL_CALL_STATUS_ERROR,
            error_message=project_public_error(coerced).message,
            exit_code=None,
        )
        return TOOL_CALL_STATUS_ERROR
    finally:
        await uncancel_then_cleanup(
            _cleanup_watch_session(watch, retain_runtime_session=retain_runtime_session),
        )
