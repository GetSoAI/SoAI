"""SoAI - MCP remote host-mode messaging operations [backend/mcp/remote/service_host_mode_messaging_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import StateError
from core.types.json import JSONDict, JSONValue
from mcp.protocol.connection_state import MCPServerConnection
from mcp.remote.host_mode_auth_retry import send_with_authorization_renewal
from mcp.remote.internal_protocols import MCPRemoteHostModeMessagingSurface
from mcp.remote.messaging import send_host_mode_message, send_host_mode_request

__all__ = (
    "send_host_mode_message_for_connection_method",
    "send_host_mode_message_method",
    "send_host_mode_request_for_connection_method",
    "send_host_mode_request_method",
)


async def send_host_mode_message_for_connection_method(
    self: MCPRemoteHostModeMessagingSurface,
    connection: MCPServerConnection,
    message: JSONDict,
) -> None:
    if connection is None:
        raise StateError("MCP connection is required.")
    connection_manager = self.connection_manager
    await send_with_authorization_renewal(
        connection,
        lambda: send_host_mode_message(
            self.http_client,
            connection,
            message,
            connection_manager.build_http_headers,
        ),
        connection_manager=connection_manager,
    )


async def send_host_mode_request_for_connection_method(
    self: MCPRemoteHostModeMessagingSurface,
    connection: MCPServerConnection,
    method: str,
    parameters: JSONDict,
) -> JSONValue | None:
    if connection is None:
        raise StateError("MCP connection is required.")
    connection_manager = self.connection_manager
    return await send_with_authorization_renewal(
        connection,
        lambda: send_host_mode_request(
            self.http_client,
            connection,
            method,
            parameters,
            connection_manager.build_http_headers,
        ),
        connection_manager=connection_manager,
    )


async def send_host_mode_message_method(
    self: MCPRemoteHostModeMessagingSurface,
    server_id: str,
    message: JSONDict,
) -> None:
    connection = await self.get_connected_server(server_id)
    await self.send_host_mode_message_for_connection(connection, message)


async def send_host_mode_request_method(
    self: MCPRemoteHostModeMessagingSurface,
    server_id: str,
    method: str,
    parameters: JSONDict,
) -> JSONValue:
    connection = await self.get_connected_server(server_id)
    result = await self.send_host_mode_request_for_connection(connection, method, parameters)
    return result if result is not None else {}
