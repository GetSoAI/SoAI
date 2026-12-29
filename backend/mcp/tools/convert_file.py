"""SoAI - Local agent file conversion [backend/mcp/tools/convert_file.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.config.upload_limits import UploadLimitType, resolve_upload_limit_bytes
from core.errors.exceptions import SecurityError, SoAIError
from core.state.access import AccessAction
from core.timing.constants import SETUP_TIMEOUT_SEC
from core.tool_calls.active_owned_tool_call import FILE_CONVERSION_TOOL_NAME
from mcp.config import read_mcp_tool_timeout_sec
from mcp.tools.access_control import require_tool_action
from mcp.tools.error import MCPToolError, tool_error_from_soai_error
from mcp.tools.files_access import get_workspace_context
from mcp.tools.read_image import read_saved_image

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("tool_convert_file",)

_NAME = FILE_CONVERSION_TOOL_NAME


async def tool_convert_file(
    utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict
) -> JSONDict:
    context = utility_tools.active_request_context.get(None)
    caller = utility_tools.active_tool_call_context.get(None)
    if context is None or caller is None or caller.tool_name != _NAME:
        raise MCPToolError(-32603, "File conversion requires a SoAI agent tool call.")
    if context.agent_mode not in ("chat", "execute"):
        raise MCPToolError(-32603, "File conversion requires Chat or Execute mode.")
    tool_context = context.mcp_tool_context
    selected = tool_context.tool_map.get(_NAME) if tool_context is not None else None
    if selected is None or selected.get("server_id") is not None:
        raise MCPToolError(-32603, "Enable the local Convert File tool for this agent mode.")
    user_id = await require_tool_action(
        utility_tools, action=AccessAction.FILE_EXPLORER_READ, tool_name=_NAME
    )
    if (
        tool_context is None
        or user_id != context.user_id
        or user_id != caller.user_id
        or (user_id != tool_context.user_id)
    ):
        raise SecurityError("The file conversion identities differ.")
    if arguments.get("action", "convert") in ("convert", "register"):
        await require_tool_action(
            utility_tools, action=AccessAction.FILE_EXPLORER_WRITE, tool_name=_NAME
        )
    service = utility_tools.file_conversion
    if service is None:
        raise MCPToolError(-32603, "Local file conversion is unavailable.")
    _, _, workspace = get_workspace_context(utility_tools)
    deadline = deadline_after(
        min(read_mcp_tool_timeout_sec(utility_tools.config), SETUP_TIMEOUT_SEC)
    )
    try:
        artifact = None
        if "studio_task" in arguments:
            if arguments.get("action") != "register" or set(arguments) != {"action", "studio_task"}:
                raise MCPToolError(-32602, "Use studio_task alone with action=register.")
            artifact = await read_saved_image(
                utility_tools,
                arguments["studio_task"],
                tool_name=_NAME,
                user_id=user_id,
                maximum_bytes=resolve_upload_limit_bytes(
                    utility_tools.config, UploadLimitType.FILE
                ),
                timeout=deadline.remaining_seconds(),
            )
        return await service.execute(
            artifact or arguments,
            workspace=workspace,
            caller=caller,
            context=context,
            deadline=deadline,
        )
    except SoAIError as exception:
        raise tool_error_from_soai_error(exception, redact_unclassified=True) from exception
