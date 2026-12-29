"""SoAI - MCP server connection failure classification [backend/mcp/protocol/connection_failures.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.external_service_exception import ExternalServiceError
from mcp.protocol.connection_state import MCPServerConnection
from mcp.protocol.types import MCPConnectionFailure, MCPJSONRPCError

__all__ = (
    "build_connection_failure_error",
    "build_unanswered_request_error",
    "record_connection_failure",
)


def build_connection_failure_error(
    failure: MCPConnectionFailure,
    *,
    cause: Exception | None = None,
) -> ExternalServiceError:
    message = _describe_connection_failure(failure)
    error = ExternalServiceError(message, cause=cause)
    error.code = failure.value
    error.public_message = message
    return error


def build_unanswered_request_error(connection: MCPServerConnection) -> MCPJSONRPCError:
    return MCPJSONRPCError(
        -32603,
        (
            f"The MCP server '{connection.config.name}' did not answer. "
            "It may be stopped, or the request took longer than its time limit."
        ),
    )


def record_connection_failure(
    connection: MCPServerConnection,
    failure: MCPConnectionFailure,
) -> None:
    connection.failure = failure
    connection.last_error = _describe_connection_failure(failure)


def _describe_connection_failure(failure: MCPConnectionFailure) -> str:
    match failure:
        case MCPConnectionFailure.AUTHORIZATION_UNAVAILABLE:
            return (
                "SoAI could not renew the sign-in for this MCP server because the sign-in service "
                "is not available. Your sign-in is kept. Try again later."
            )
        case MCPConnectionFailure.COMMAND_UNAVAILABLE:
            return (
                "The MCP server command could not be started. Check that it exists and can be run."
            )
        case MCPConnectionFailure.INCOMPATIBLE:
            return "The endpoint answered, but not as a compatible MCP server. Check the address."
        case MCPConnectionFailure.OFFLINE:
            return "Offline mode prevents SoAI from reaching this MCP server."
        case MCPConnectionFailure.PROCESS_ENDED:
            return (
                "The MCP server process ended. "
                "Check its command, arguments and environment variables."
            )
        case MCPConnectionFailure.TIMEOUT:
            return (
                "The MCP server did not answer in time. Check its address and that it is running."
            )
        case MCPConnectionFailure.UNREACHABLE:
            return "SoAI could not reach the MCP server. Check its address and that it is running."
