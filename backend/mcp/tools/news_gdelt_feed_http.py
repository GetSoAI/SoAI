"""SoAI - GDELT downloadable feed HTTP access [backend/mcp/tools/news_gdelt_feed_http.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from mcp.tools.error import MCPToolError
from mcp.tools.private_egress import resolve_outbound_tool_request_extensions
from mcp.tools.provider_http import read_provider_response_bytes

if TYPE_CHECKING:
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("read_gdelt_feed_response",)


async def _resolve_feed_extensions(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    url: str,
) -> dict[str, str] | None:
    try:
        return await resolve_outbound_tool_request_extensions(
            utility_tools.runtime_flags,
            url=url,
            tool_name="news",
            capability="GDELT downloadable news feed access",
            egress_blocking_enabled=bool(
                utility_tools.config.get_bool("TOOLS.MCP.NEWS.BLOCK_PRIVATE_NETWORK_EGRESS"),
            ),
            dns_timeout_value=utility_tools.config.get("TOOLS.MCP.NEWS.DNS_TIMEOUT_SEC"),
            source="MCP news GDELT downloadable feed",
        )
    except ValidationError as exception:
        raise MCPToolError(-32602, "News provider network policy blocked access.") from exception


async def read_gdelt_feed_response(
    utility_tools: MCPUtilityToolsProtocol,
    *,
    url: str,
    timeout_sec: float,
    max_response_bytes: int,
) -> tuple[bytes, int]:
    extensions = await _resolve_feed_extensions(utility_tools, url=url)
    body, status_code, _ = await read_provider_response_bytes(
        utility_tools,
        url=url,
        extensions=extensions,
        timeout_sec=timeout_sec,
        max_response_bytes=max_response_bytes,
        exceeded_size_message="News provider response exceeded size limit.",
        headers={"User-Agent": "SoAI/1.0 news tool"},
    )
    return body, status_code
