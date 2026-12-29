"""SoAI - MCP HTTP request target policy [backend/mcp/tools/http_request_target_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from mcp.tools.error import MCPToolError
from mcp.tools.private_egress import resolve_outbound_tool_request_extensions

if TYPE_CHECKING:
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("resolve_http_request_target_extensions",)


async def resolve_http_request_target_extensions(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    url: str,
) -> dict[str, str] | None:
    try:
        return await resolve_outbound_tool_request_extensions(
            utility_tools.runtime_flags,
            url=url,
            tool_name="http_request",
            capability="http_request outbound HTTP",
            egress_blocking_enabled=utility_tools.config.get_bool(
                "TOOLS.MCP.HTTP_REQUEST.BLOCK_PRIVATE_NETWORK_EGRESS"
            ),
            dns_timeout_value=utility_tools.config.get("TOOLS.MCP.HTTP_REQUEST.DNS_TIMEOUT_SEC"),
            source="MCP http_request",
        )
    except ValidationError as exception:
        raise MCPToolError(-32602, str(exception)) from exception
