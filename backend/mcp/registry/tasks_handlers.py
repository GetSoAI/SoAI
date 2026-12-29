"""SoAI - MCP task method handlers [backend/mcp/registry/tasks_handlers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, wait_for_task_completion
from core.logging.trace import get_logger
from core.tasks.enums import TaskStatus
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task import Task
from core.tasks.task_cancellation import cancel
from mcp.protocol.types import MCPJSONRPCError
from mcp.registry.internal_protocols import MCPTaskHandlerManagerProtocol
from mcp.server.handlers.task_payloads import (
    build_task_entry,
    build_task_response,
    build_task_result,
    extract_task_id_parameter,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "handle_tasks_cancel",
    "handle_tasks_get",
    "handle_tasks_list",
    "handle_tasks_result",
)

LOGGER_NAME = "SoAI.mcp.registry.tasks_handlers"


async def _require_task_registry_and_task_for_client(
    manager: MCPTaskHandlerManagerProtocol,
    parameters: JSONDict,
    client_id: str,
) -> tuple[str, TaskRegistryProtocol, Task]:
    if not manager.tasks_enabled:
        raise MCPJSONRPCError(-32601, "Tasks feature is not enabled")
    task_id = extract_task_id_parameter(parameters)
    if not task_id:
        raise MCPJSONRPCError(-32602, "Missing required parameter: taskId")
    task_registry = manager.task.require_task_registry()
    task = await manager.task.require_task_for_client(task_id, client_id)
    return (task_id, task_registry, task)


async def handle_tasks_get(
    manager: MCPTaskHandlerManagerProtocol,
    parameters: JSONDict,
    client_id: str,
) -> JSONDict:
    if not manager.tasks_enabled:
        raise MCPJSONRPCError(-32601, "Tasks feature is not enabled")
    task_id = extract_task_id_parameter(parameters)
    if not task_id:
        raise MCPJSONRPCError(-32602, "Missing required parameter: taskId")
    return build_task_response(await manager.task.require_task_for_client(task_id, client_id))


async def handle_tasks_result(
    manager: MCPTaskHandlerManagerProtocol,
    parameters: JSONDict,
    client_id: str,
) -> JSONDict:
    task_id, task_registry, task = await _require_task_registry_and_task_for_client(
        manager,
        parameters,
        client_id,
    )
    if not task.status.is_terminal():
        await task_registry.wait_for_completion(task_id)
        task = await manager.task.require_task_for_client(task_id, client_id)
    return build_task_result(task)


async def handle_tasks_list(
    manager: MCPTaskHandlerManagerProtocol,
    parameters: JSONDict,
    client_id: str,
) -> JSONDict:
    if not manager.tasks_enabled:
        raise MCPJSONRPCError(-32601, "Tasks feature is not enabled")
    task_registry_queries = manager.task.require_task_registry_queries()
    tasks_for_client = await task_registry_queries.query_by_owner("mcp_client", client_id)
    tasks = [
        build_task_entry(task_entry)
        for task_entry in tasks_for_client
        if not task_entry.is_expired()
    ]
    cursor_value = parameters.get("cursor")
    cursor = cursor_value if isinstance(cursor_value, str) else None
    page, next_cursor = manager.pagination.paginate_list(tasks, cursor)
    return {"tasks": page, **({"nextCursor": next_cursor} if next_cursor else {})}


async def handle_tasks_cancel(
    manager: MCPTaskHandlerManagerProtocol,
    parameters: JSONDict,
    client_id: str,
) -> JSONDict:
    logger = get_logger(LOGGER_NAME)
    task_id, task_registry, task = await _require_task_registry_and_task_for_client(
        manager,
        parameters,
        client_id,
    )
    if task.status.is_terminal():
        raise MCPJSONRPCError(-32602, f"Cannot cancel terminal task: {task_id}")
    result = await cancellation_cleanup(
        _cancel_owned_task(manager, task_registry, task_id),
        propagate_cancellation=True,
        retain_resources_until_complete=True,
    )
    logger.debug("Task %s cancelled by client %s", task_id, client_id)
    return result


async def _cancel_owned_task(
    manager: MCPTaskHandlerManagerProtocol,
    task_registry: TaskRegistryProtocol,
    task_id: str,
) -> JSONDict:
    coro = manager.state.task.task_coroutines.get(task_id)
    if coro is not None and not coro.done():
        if not coro.cancelling():
            coro.cancel()
        await wait_for_task_completion(coro, retain_resources_until_complete=True)
    task = await manager.task.get_task(task_id)
    if task is None:
        raise MCPJSONRPCError(-32602, "Task not found")
    if not task.status.is_terminal():
        await cancel(task_registry, task_id, reason="Client cancelled task")
        task = await manager.task.get_task(task_id)
        if task is None:
            raise MCPJSONRPCError(-32602, "Task not found")
        await manager.task.send_task_status_notification(task)
    if task.status != TaskStatus.CANCELLED:
        raise MCPJSONRPCError(-32602, f"Task could not be cancelled: {task_id}")
    return build_task_response(task)
