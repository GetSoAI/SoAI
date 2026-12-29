"""SoAI - MCP utility tool: plan_get [backend/mcp/tools/plan_get_tools.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.agent.plan_validation import MAX_AGENT_PLAN_MARKDOWN_LENGTH
from core.validation.integers import is_non_negative_strict_int
from mcp.tools.agent_state_payloads import read_plan_payload
from mcp.tools.argument_fields import reject_unexpected_parameters
from mcp.tools.error import MCPToolError
from mcp.tools.internal_protocols import MCPUtilityToolsProtocol
from mcp.tools.openai_owner_context import require_openai_conversation_owner

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("tool_plan_get",)


async def tool_plan_get(utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict) -> JSONDict:
    reject_unexpected_parameters(arguments, ("offset", "limit", "revision"))
    owner_key = utility_tools.runtime_sessions.current_owner_key()
    user_id, conv_id = require_openai_conversation_owner(owner_key, tool_name="plan_get")
    payload = await read_plan_payload(utility_tools, conv_id=conv_id, user_id=user_id)
    revision_value = payload.get("revision")
    result: JSONDict = {
        "revision": int(revision_value) if isinstance(revision_value, int) else 0,
        "updated_at_ms": payload.get("updated_at_ms"),
        "title": payload.get("title"),
        "markdown": payload.get("markdown"),
    }
    if not arguments:
        return result
    offset = arguments.get("offset", 0)
    limit = arguments.get("limit", MAX_AGENT_PLAN_MARKDOWN_LENGTH)
    revision = arguments.get("revision", result["revision"])
    if not is_non_negative_strict_int(revision) or revision != result["revision"]:
        raise MCPToolError(-32602, "Plan revision mismatch. Restart plan_get without a revision.")
    markdown = result["markdown"]
    length = len(markdown) if isinstance(markdown, str) else 0
    if not is_non_negative_strict_int(offset) or offset > length:
        raise MCPToolError(-32602, "Invalid plan offset. Use the previous next_offset.")
    if offset and "revision" not in arguments:
        raise MCPToolError(-32602, "Include the plan revision when continuing a read.")
    if not is_non_negative_strict_int(limit) or not 1 <= limit <= MAX_AGENT_PLAN_MARKDOWN_LENGTH:
        raise MCPToolError(-32602, "Invalid plan page limit.")
    end = offset + limit
    if isinstance(markdown, str):
        result["markdown"] = markdown[offset:end]
    result["offset"] = offset
    result["next_offset"] = end if end < length else None
    return result
