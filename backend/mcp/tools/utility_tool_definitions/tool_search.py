"""SoAI - Tool schema discovery definition [backend/mcp/tools/utility_tool_definitions/tool_search.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.tool_schema_search import (
    TOOL_SCHEMA_SEARCH_DESCRIPTION,
    TOOL_SCHEMA_SEARCH_NAME,
    build_tool_schema_search_parameters,
)
from mcp.tools.icons import ICON_SEARCH
from mcp.tools.utility_tool_definitions.readonly_tool_definition import (
    build_readonly_tool_definition,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_tool_search_tool_definitions",)


def build_tool_search_tool_definitions() -> dict[str, JSONDict]:
    definition = build_readonly_tool_definition(
        title="Tool search",
        description=TOOL_SCHEMA_SEARCH_DESCRIPTION,
        icon_src=ICON_SEARCH,
        output_schema={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "loaded_tools": {"type": "array", "items": {"type": "string"}},
                "message": {"type": "string"},
            },
            "required": ["loaded_tools"],
        },
    )
    definition["input_schema"] = build_tool_schema_search_parameters()
    return {TOOL_SCHEMA_SEARCH_NAME: definition}
