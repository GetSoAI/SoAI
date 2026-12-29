"""SoAI - Background shell-session watch service [backend/mcp/tools/shell_background/service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from typing import TYPE_CHECKING, override

from core.concurrency.task_groups import (
    DEFAULT_CANCELLATION_TIMEOUT_SEC,
    cancel_and_await,
)
from core.errors.exceptions import StateError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.execution.owned_execution_tasks import (
    create_owned_execution_task,
)
from core.mcp.protocols_main import ShellBackgroundServiceProtocol
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tool_calls.deferred_tool_call_acceptance import (
    persist_deferred_tool_call_accepted_state,
)
from core.tool_calls.deferred_tool_call_streamer import DeferredToolCallStreamer
from core.tool_calls.subagent_background_child_updates import (
    SubagentBackgroundChildResultWriter,
    accept_subagent_background_child,
)
from mcp.tools.shell_background.dependencies import ShellBackgroundServiceDependencies
from mcp.tools.shell_background.owned_task_status import (
    run_owned_shell_watch,
)
from mcp.tools.shell_background.start_failure import (
    cleanup_cancelled_shell_background_start,
    cleanup_failed_shell_background_start,
)
from mcp.tools.shell_background.watch_factories import (
    build_shell_background_owned_task_metadata,
    build_shell_background_streamer_dependencies,
)
from mcp.tools.shell_background.watcher import (
    ShellBackgroundWatch,
)
from mcp.tools.shell_session_cleanup import (
    ShellSessionCleanupDeps,
    close_shell_session_resources,
)

if TYPE_CHECKING:
    from core.agent.subagent_child_tool_calls import SubagentChildToolCallTarget
    from core.terminal.protocols import TerminalServiceProtocol
    from core.tool_calls.current_tool_call import CurrentToolCallIdentity
    from core.tool_calls.protocols import DeferredToolCallResultSinkProtocol
    from core.types.json import JSONDict, JSONValue
    from mcp.tools.internal_protocols import MCPToolRuntimeSessionStoreProtocol

__all__ = (
    "ShellBackgroundService",
    "ShellBackgroundServiceDependencies",
)

OWNER = "mcp.shell"
OPERATION_SHELL_BACKGROUND_TEARDOWN = "mcp.tools.shell_background.service.conversation_teardown"


class ShellBackgroundService(ShellBackgroundServiceProtocol):
    def __init__(self, deps: ShellBackgroundServiceDependencies) -> None:
        self._database_tool_calls = deps.database_tool_calls
        self._task_registry = deps.task_registry
        self._event_bus = deps.event_bus
        self._task_cancellation_binder = deps.task_cancellation_binder
        self._task_finalizer_tracker = deps.task_finalizer_tracker
        self._subagent_background_children = deps.subagent_background_children
        self._logger = deps.logger
        self._active_watch_tasks: set[asyncio.Task[None]] = set()
        self._conversation_shell_teardowns: Counter[str] = Counter()
        self._shutting_down: bool = False

    def _discard_watch_task(self, task: asyncio.Task[None]) -> None:
        self._active_watch_tasks.discard(task)

    @override
    async def shutdown(self) -> None:
        self._shutting_down = True
        pending = [task for task in self._active_watch_tasks if not task.done()]
        if not pending:
            return
        await cancel_and_await(
            pending,
            logger=self._logger,
            task_label="shell background watch task(s)",
            timeout_sec=DEFAULT_CANCELLATION_TIMEOUT_SEC,
        )

    @override
    def begin_conversation_shell_teardown(self, conv_ids: tuple[str, ...]) -> None:
        self._conversation_shell_teardowns.update(conv_ids)

    @override
    def end_conversation_shell_teardown(self, conv_ids: tuple[str, ...]) -> None:
        self._conversation_shell_teardowns.subtract(conv_ids)
        self._conversation_shell_teardowns += Counter()

    @override
    def is_conversation_shell_teardown_active(self, conv_id: str) -> bool:
        return self._conversation_shell_teardowns[conv_id] > 0

    @override
    async def close_conversation_shell_sessions(
        self,
        *,
        runtime_sessions: MCPToolRuntimeSessionStoreProtocol,
        terminal: TerminalServiceProtocol,
        owner_key: str,
        include_watched_sessions: bool,
    ) -> None:
        cleanup_deps = ShellSessionCleanupDeps(
            runtime_sessions=runtime_sessions,
            terminal=terminal,
            logger=self._logger,
        )
        failures: list[tuple[int, Exception]] = []
        for session in runtime_sessions.list_shell_sessions_for_owner(owner_key):
            if session.background_watch_started and not include_watched_sessions:
                continue
            try:
                await close_shell_session_resources(
                    cleanup_deps,
                    operation=OPERATION_SHELL_BACKGROUND_TEARDOWN,
                    shell_session_id=session.session_id,
                    terminal_session_id=session.terminal_session_id,
                )
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                failures.append((session.session_id, exception))
        if failures:
            raise StateError(
                "Some conversation shell sessions could not be closed; retry deletion.",
                cause=failures[0][1],
                details={"failed_shell_session_ids": [session_id for session_id, _ in failures]},
            )

    def _build_child_result_sink(
        self,
        *,
        child_target: SubagentChildToolCallTarget | None,
        owner_task_id: str,
        trace_id: str,
    ) -> SubagentBackgroundChildResultWriter | None:
        if child_target is None:
            return None
        return SubagentBackgroundChildResultWriter(
            registry=self._subagent_background_children,
            database_tool_calls=self._database_tool_calls,
            event_bus=self._event_bus,
            logger=self._logger,
            trace_id=trace_id,
            target=child_target,
            owner_task_id=owner_task_id,
        )

    def _build_visible_row_result_sink(
        self,
        *,
        identity: CurrentToolCallIdentity,
        trace_id: str,
    ) -> DeferredToolCallResultSinkProtocol:
        return DeferredToolCallStreamer(
            deps=build_shell_background_streamer_dependencies(
                database_tool_calls=self._database_tool_calls,
                event_bus=self._event_bus,
                identity=identity,
                logger=self._logger,
                trace_id=trace_id,
            ),
        )

    async def _accept_background_shell(
        self,
        *,
        identity: CurrentToolCallIdentity,
        child_target: SubagentChildToolCallTarget | None,
        owner_task_id: str,
        accepted_result: JSONValue,
    ) -> None:
        if child_target is None:
            await persist_deferred_tool_call_accepted_state(
                database_tool_calls=self._database_tool_calls,
                storage_call_id=identity.storage_call_id,
                owner_task_id=owner_task_id,
                accepted_result=accepted_result,
            )
            return
        await accept_subagent_background_child(
            registry=self._subagent_background_children,
            target=child_target,
            owner_task_id=owner_task_id,
            accepted_result=accepted_result,
        )

    @override
    async def start_background_shell_watch(
        self,
        *,
        runtime_sessions: MCPToolRuntimeSessionStoreProtocol,
        terminal: TerminalServiceProtocol,
        identity: CurrentToolCallIdentity,
        shell_session_id: int,
        terminal_session_id: str,
        tty: bool,
        max_output_chars: int,
        output_limit: int,
        trace_id: str,
        accepted_result: JSONValue,
        child_target: SubagentChildToolCallTarget | None,
    ) -> JSONDict:
        if self._shutting_down:
            raise StateError("Shell background service is shutting down.")
        cleanup_deps = ShellSessionCleanupDeps(
            runtime_sessions=runtime_sessions,
            terminal=terminal,
            logger=self._logger,
        )
        cancellation_id = f"shell-watch-{uuid.uuid4().hex}"
        owned_task = await create_owned_execution_task(
            self._task_registry,
            user_id=identity.user_id,
            owner_id=identity.conv_id,
            owner_type="conversation",
            cancellation_id=cancellation_id,
            owner_task_id=None,
            initial_status="queued",
            status_message="Accepted",
            metadata=build_shell_background_owned_task_metadata(
                identity=identity,
                shell_session_id=shell_session_id,
            ),
        )
        owned_task_finalized = False
        child_result_sink = self._build_child_result_sink(
            child_target=child_target,
            owner_task_id=owned_task.task_id,
            trace_id=trace_id,
        )
        try:
            await self._accept_background_shell(
                identity=identity,
                child_target=child_target,
                owner_task_id=owned_task.task_id,
                accepted_result=accepted_result,
            )
            session = runtime_sessions.get_shell_session(shell_session_id)
            if session is None:
                raise StateError("Shell background session disappeared before watcher start.")
            session.background_watch_started = True
            watch = ShellBackgroundWatch(
                task_registry=self._task_registry,
                owner_task_id=owned_task.task_id,
                result_sink=(
                    child_result_sink
                    if child_result_sink is not None
                    else self._build_visible_row_result_sink(
                        identity=identity,
                        trace_id=trace_id,
                    )
                ),
                logger=self._logger,
                runtime_sessions=runtime_sessions,
                terminal=terminal,
                identity=identity,
                shell_session_id=shell_session_id,
                terminal_session_id=terminal_session_id,
                tty=tty,
                max_output_chars=max_output_chars,
                output_limit=output_limit,
                started_ms=session.started_monotonic_ms,
            )
            if self._shutting_down:
                await cleanup_cancelled_shell_background_start(
                    task_registry=self._task_registry,
                    database_tool_calls=self._database_tool_calls,
                    identity=identity,
                    child_result_sink=child_result_sink,
                    cleanup_deps=cleanup_deps,
                    owner_task_id=owned_task.task_id,
                    shell_session_id=shell_session_id,
                    terminal_session_id=terminal_session_id,
                    error_message="Shell background service is shutting down.",
                )
                owned_task_finalized = True
                raise StateError("Shell background service is shutting down.")
            watch_task = spawn_tracked_task(
                run_owned_shell_watch(
                    watch=watch,
                    owner_task_id=owned_task.task_id,
                    task_registry=self._task_registry,
                    logger=self._logger,
                ),
                name=f"shell-watch-{cancellation_id}",
                logger=self._logger,
                done_callback=self._discard_watch_task,
                cancellation_binder=self._task_cancellation_binder,
                cancellation_id=cancellation_id,
                owner=OWNER,
                metadata={"conv_id": identity.conv_id, "call_id": identity.call_id},
                finalizer_tracker=self._task_finalizer_tracker,
            )
        except asyncio.CancelledError:
            if not owned_task_finalized:
                await cleanup_cancelled_shell_background_start(
                    task_registry=self._task_registry,
                    database_tool_calls=self._database_tool_calls,
                    identity=identity,
                    child_result_sink=child_result_sink,
                    cleanup_deps=cleanup_deps,
                    owner_task_id=owned_task.task_id,
                    shell_session_id=shell_session_id,
                    terminal_session_id=terminal_session_id,
                    error_message="Shell background watch start was cancelled.",
                )
            raise
        except HANDLED_RUNTIME_EXCEPTIONS:
            if not owned_task_finalized:
                await cleanup_failed_shell_background_start(
                    task_registry=self._task_registry,
                    database_tool_calls=self._database_tool_calls,
                    identity=identity,
                    child_result_sink=child_result_sink,
                    cleanup_deps=cleanup_deps,
                    owner_task_id=owned_task.task_id,
                    shell_session_id=shell_session_id,
                    terminal_session_id=terminal_session_id,
                )
            raise
        self._active_watch_tasks.add(watch_task)
        if watch_task.done():
            self._discard_watch_task(watch_task)
        return {
            "owner_task_id": owned_task.task_id,
            "cancellation_id": cancellation_id,
        }
