"""SoAI - MCP utility tool definition: shell_wait [backend/mcp/tools/utility_tool_definitions/shell_wait.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from core.terminal.shell_output_policy import MAX_SHELL_OUTPUT_CHARS
from core.types.json_value import require_json_dict
from mcp.tools.icons import ICON_TERMINAL
from mcp.tools.shell_output_matching import MAX_SHELL_WAIT_PATTERN_CHARS
from mcp.tools.utility_tool_definitions.shell_output import build_shell_output_schema
from mcp.tools.utility_tool_definitions.terminal_session_schema import (
    build_shell_output_request_properties,
    build_terminal_session_input_properties,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_shell_wait_tool_definitions",)


def build_shell_wait_tool_definitions() -> dict[str, JSONDict]:
    output_schema = build_shell_output_schema()
    properties = require_json_dict(
        output_schema["properties"], label="Shell output schema properties"
    )
    properties["status"] = {"type": "string", "enum": ["exited", "matched", "timed_out", "closed"]}
    properties["matched_line"] = {"type": "string"}
    output_schema["properties"] = properties
    output_schema["required"] = ["session_id", "status", "output"]
    return {
        "shell_wait": {
            "title": "Wait For Shell",
            "description": (
                "Wait for a foreground or background shell process to exit, print a line "
                "matching a regex, or time out. Returns new output. After timed_out, poll the "
                "same session to continue observing it."
            ),
            "icons": [build_tool_icon_entry(ICON_TERMINAL)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    **build_terminal_session_input_properties(),
                    "timeout_ms": {
                        "type": "integer",
                        "description": (
                            "Maximum time to wait. Defaults to the configured wait timeout and is "
                            "capped by the configured maximum."
                        ),
                    },
                    "pattern": {
                        "type": "string",
                        "maxLength": MAX_SHELL_WAIT_PATTERN_CHARS,
                        "description": (
                            "Return the first matching output line as matched_line. Lines over "
                            f"{MAX_SHELL_OUTPUT_CHARS:,} characters exceed the matching limit."
                        ),
                    },
                    **build_shell_output_request_properties(),
                },
                "required": ["session_id"],
            },
            "output_schema": output_schema,
            "annotations": build_tool_annotation_flags(read_only=True, idempotent=True),
        },
    }
