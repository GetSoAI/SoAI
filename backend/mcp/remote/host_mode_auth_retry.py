"""SoAI - MCP remote host-mode calls with authorization renewal [backend/mcp/remote/host_mode_auth_retry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable

from mcp.protocol.connection_state import MCPServerConnection
from mcp.protocol.streamable_http_response import (
    MCPStreamAccessError,
    MCPStreamAuthorizationError,
)
from mcp.remote.internal_protocols import MCPConnectionManagerProtocol

__all__ = (
    "call_with_authorization_renewal",
    "send_with_authorization_renewal",
)


async def call_with_authorization_renewal[Result](
    connection: MCPServerConnection,
    call: Callable[[], Awaitable[Result]],
    *,
    connection_manager: MCPConnectionManagerProtocol,
) -> Result:
    await connection_manager.refresh_expiring_authorization(connection)
    try:
        return await call()
    except MCPStreamAuthorizationError:
        if not await connection_manager.renew_rejected_authorization(connection):
            raise
    return await call()


async def send_with_authorization_renewal[Result](
    connection: MCPServerConnection,
    send: Callable[[], Awaitable[Result]],
    *,
    connection_manager: MCPConnectionManagerProtocol,
) -> Result:
    try:
        return await call_with_authorization_renewal(
            connection,
            send,
            connection_manager=connection_manager,
        )
    except MCPStreamAccessError as exception:
        await connection_manager.record_authorization_failure(connection, exception)
        raise
