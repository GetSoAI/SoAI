"""SoAI - Local edit and upscale tool execution [backend/mcp/tools/image_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.types.json import JSONDict
from mcp.tools.error import MCPToolError
from mcp.tools.generate_image import require_image_execute_mode
from mcp.tools.generate_image_soai import generate_with_soai
from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("execute_image_operation",)


async def execute_image_operation(
    utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict, *, tool_name: str
) -> JSONDict:
    if not utility_tools.config.get_bool("TOOLS.MCP.GENERATE_IMAGE.ENABLED"):
        raise MCPToolError(-32603, "Local image tools are disabled by configuration.")
    require_image_execute_mode(utility_tools)
    return await generate_with_soai(utility_tools, arguments, tool_name=tool_name)
