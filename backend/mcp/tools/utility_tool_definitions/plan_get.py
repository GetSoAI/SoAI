"""SoAI - MCP utility tool definition: plan_get [backend/mcp/tools/utility_tool_definitions/plan_get.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.agent.plan_validation import MAX_AGENT_PLAN_MARKDOWN_LENGTH
from mcp.tools.icons import ICON_PLAN
from mcp.tools.utility_tool_definitions.readonly_tool_definition import (
    build_readonly_tool_definition,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_plan_get_tool_definitions",)


def build_plan_get_tool_definitions() -> dict[str, JSONDict]:
    return {
        "plan_get": {
            **build_readonly_tool_definition(
                title="Plan Get",
                description="Read the saved Markdown plan. Continue with offset=next_offset and the same revision. Offsets and limits count Unicode characters from zero.",
                icon_src=ICON_PLAN,
                output_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "revision": {"type": "integer"},
                        "updated_at_ms": {"type": ["integer", "null"]},
                        "offset": {"type": "integer"},
                        "next_offset": {"type": ["integer", "null"]},
                        "title": {"type": ["string", "null"]},
                        "markdown": {"type": ["string", "null"]},
                    },
                },
            ),
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "offset": {"type": "integer", "minimum": 0},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": MAX_AGENT_PLAN_MARKDOWN_LENGTH,
                    },
                    "revision": {"type": "integer", "minimum": 0},
                },
            },
        },
    }
