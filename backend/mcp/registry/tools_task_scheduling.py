"""SoAI - Ownership of accepted MCP tool tasks until execution starts [backend/mcp/registry/tools_task_scheduling.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.payload import ErrorPublicPayload
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.metrics.keyspace_paths_mcp_server import MCP_SERVER_COUNTER_TOOLS_CALLS_FAILED
from core.tasks.asyncio_task_spawner import create_tracked_and_track_task
from mcp.protocol.types import MCPJSONRPCError
from mcp.registry.internal_protocols import MCPRegistryManagerProtocol
from mcp.registry.tools_task_execution import execute_tool_as_task
from mcp.server.handlers.task_payloads import build_task_response

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("schedule_tool_task",)

LOGGER_NAME = "SoAI.mcp.registry.tools_task_scheduling"
OPERATION_MCP_REGISTRY_TOOLS_CALL_BIND_TASK = "mcp.registry.tools_call.bind_task"
OPERATION_MCP_REGISTRY_TOOLS_CALL_FAIL_TASK_AFTER_BIND_ERROR = (
    "mcp.registry.tools_call.fail_task_after_bind_error"
)
_CANCELLED_BEFORE_START = "Cancelled before tool execution started"


async def schedule_tool_task(
    manager: MCPRegistryManagerProtocol,
    *,
    client_id: str,
    name: str,
    arguments: JSONDict,
    parameters: JSONDict,
    ttl_ms: int | None,
) -> JSONDict:
    logger = get_logger(LOGGER_NAME)
    creation = create_ephemeral_task(
        manager.task.create_task(client_id, f"tools/call:{name}", parameters, ttl_ms=ttl_ms),
        name=f"mcp-tool-admission-{name}",
        log_exceptions=False,
    )
    try:
        task = await asyncio.shield(creation)
    except asyncio.CancelledError:
        await wait_for_task_completion(creation, retain_resources_until_complete=True)
        if not creation.cancelled() and creation.exception() is None:
            await manager.task.cancel_task(creation.result().task_id, _CANCELLED_BEFORE_START)
        raise
    execution_started = False
    start_resolved = asyncio.Event()
    tool_task: asyncio.Task[None] | None = None

    async def execute_owned_tool() -> None:
        nonlocal execution_started
        execution_started = True
        start_resolved.set()
        await execute_tool_as_task(manager, task.task_id, name, arguments, client_id)

    def release_completed(completed: asyncio.Task[None]) -> None:
        if manager.state.task.task_coroutines.get(task.task_id) is completed:
            del manager.state.task.task_coroutines[task.task_id]
        start_resolved.set()

    try:
        tool_task = await create_tracked_and_track_task(
            execute_owned_tool(),
            cancellation_binder=manager.cancellation_binder,
            cancellation_id=task.cancellation_id,
            owner="mcp_client",
            track_task=manager.track_background_task,
            name=f"mcp-tool-{name}-{task.task_id}",
            logger=logger,
            done_callback=release_completed,
            metadata={"task_id": task.task_id},
        )
        if not tool_task.done():
            manager.state.task.task_coroutines[task.task_id] = tool_task
        await start_resolved.wait()
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="Failed to bind tool task to cancellation registry. Cancelling task.",
            operation=OPERATION_MCP_REGISTRY_TOOLS_CALL_BIND_TASK,
            details={"task_id": task.task_id, "tool": name, "client_id": client_id},
            level="warning",
        )
        manager.metrics_manager.increment_counter(*MCP_SERVER_COUNTER_TOOLS_CALLS_FAILED)
        try:
            await manager.task.fail_task(
                task.task_id,
                -32603,
                "Failed to schedule tool task.",
                public_error=ErrorPublicPayload(
                    code=-32603, message="Failed to schedule tool task."
                ),
            )
        except HANDLED_RUNTIME_EXCEPTIONS as fail_exception:
            log_handled_exception(
                logger,
                fail_exception,
                message="Failed to mark tool task as failed after bind failure (non-critical).",
                operation=OPERATION_MCP_REGISTRY_TOOLS_CALL_FAIL_TASK_AFTER_BIND_ERROR,
                details={"task_id": task.task_id, "tool": name, "client_id": client_id},
                level="debug",
            )
        raise MCPJSONRPCError(-32603, "Failed to schedule tool task.") from exception
    finally:
        if not execution_started:
            if tool_task is not None and not tool_task.done():
                tool_task.cancel()
                await wait_for_task_completion(tool_task, retain_resources_until_complete=True)
            await manager.task.cancel_task(task.task_id, _CANCELLED_BEFORE_START)
    if not execution_started:
        cancelled = await manager.task.get_task(task.task_id)
        if cancelled is None:
            raise MCPJSONRPCError(-32603, "Task is unavailable after cancellation.")
        return {"task": build_task_response(cancelled)}
    return {"task": build_task_response(task)}
