"""SoAI - MCP task payload builders and parameter extraction [backend/mcp/server/handlers/task_payloads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.payload import ErrorPublicPayload
from core.tasks.enums import TaskStatus
from core.tasks.task import Task
from core.tasks.task_public_fields import resolve_public_task_terminal_fields
from core.tasks.task_serialization import project_public_task_result
from core.timing.formatting import timestamp_ms_to_utc_iso
from core.validation.integers import is_strict_int
from mcp.protocol.types import MCPJSONRPCError

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "build_task_entry",
    "build_task_response",
    "build_task_result",
    "extract_task_id_parameter",
)


def build_task_response(task: Task) -> JSONDict:
    response: JSONDict = {
        "taskId": task.task_id,
        "status": task.status.value,
        "createdAt": timestamp_ms_to_utc_iso(task.created_at_ms),
        "lastUpdatedAt": timestamp_ms_to_utc_iso(task.updated_at_ms),
        "ttl": task.ttl_ms,
    }
    if task.status_message and task.status not in (TaskStatus.FAILED, TaskStatus.COMPLETED):
        response["statusMessage"] = task.status_message
    if task.poll_interval_ms:
        response["pollInterval"] = task.poll_interval_ms
    if task.progress_current is not None and task.progress_total is not None:
        response["progress"] = {
            "current": task.progress_current,
            "total": task.progress_total,
        }
    if task.status == TaskStatus.COMPLETED and task.result:
        response["result"] = project_public_task_result(task, task.result)
    elif task.status == TaskStatus.FAILED:
        public_fields = resolve_public_task_terminal_fields(task)
        response["statusMessage"] = public_fields.error_message or "Task failed."
        response["error"] = {
            "code": task.error_code if task.error_code is not None else -32603,
            "message": public_fields.error_message or "Task failed.",
        }
    return response


def build_task_result(task: Task) -> JSONDict:
    if task.status == TaskStatus.CANCELLED:
        raise MCPJSONRPCError(-32602, "Request cancelled")
    if task.status == TaskStatus.FAILED and (
        task.result is None or task.result.get("isError") is not True
    ):
        stored_error = task.result.get("error") if task.result is not None else None
        public_fields = resolve_public_task_terminal_fields(task)
        code = task.error_code if task.error_code is not None else -32603
        message = public_fields.error_message or "Task failed."
        data = stored_error.get("data") if isinstance(stored_error, dict) else None
        failure = MCPJSONRPCError(code, message, data)
        if not isinstance(data, dict) or data.get("message") != message:
            raise failure
        public_code = data.get("code")
        param = data.get("param")
        details = data.get("details")
        trace_id = data.get("trace_id")
        if not (isinstance(public_code, str) or is_strict_int(public_code)):
            raise failure
        if (param is not None and not isinstance(param, str)) or (
            details is not None and not isinstance(details, dict)
        ):
            raise failure
        if trace_id is not None and not isinstance(trace_id, str):
            raise failure
        payload = ErrorPublicPayload(
            code=public_code, message=message, param=param, details=details, trace_id=trace_id
        )
        if payload.to_dict() == data:
            failure.public_error = payload
        raise failure
    if task.status not in (TaskStatus.COMPLETED, TaskStatus.FAILED) or task.result is None:
        raise MCPJSONRPCError(-32603, "Task result is unavailable.")
    result = project_public_task_result(task, task.result)
    metadata = result.get("_meta")
    result["_meta"] = {
        **(metadata if isinstance(metadata, dict) else {}),
        "io.modelcontextprotocol/related-task": {"taskId": task.task_id},
    }
    return result


def build_task_entry(task: Task) -> JSONDict:
    metadata = task.metadata
    return {
        **{
            key: value
            for key, value in build_task_response(task).items()
            if key not in {"result", "error"}
        },
        "method": (method_value if isinstance(method_value := metadata.get("method"), str) else ""),
    }


def extract_task_id_parameter(parameters: JSONDict) -> str | None:
    task_id_value = parameters.get("taskId")
    if isinstance(task_id_value, str):
        return task_id_value
    id_value = parameters.get("id")
    if isinstance(id_value, str):
        return id_value
    return None
