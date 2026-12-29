"""SoAI - MCP utility tool definition: shell_write_stdin [backend/mcp/tools/utility_tool_definitions/shell_write_stdin.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from mcp.tools.icons import ICON_TERMINAL
from mcp.tools.utility_tool_definitions.shell_output import (
    build_shell_output_schema,
)
from mcp.tools.utility_tool_definitions.terminal_session_schema import (
    build_shell_output_request_properties,
    build_terminal_session_input_properties,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_shell_write_stdin_tool_definitions",)


def build_shell_write_stdin_tool_definitions() -> dict[str, JSONDict]:
    return {
        "shell_write_stdin": {
            "title": "Write StdIn",
            "description": (
                "Send text or keys to a running host shell session and read new output. Omit "
                "input to poll, or supply cols and rows together to resize the terminal."
            ),
            "icons": [build_tool_icon_entry(ICON_TERMINAL)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    **build_terminal_session_input_properties(),
                    "chars": {
                        "type": "string",
                        "default": "",
                        "description": "Characters to send to the session's stdin. Empty string (default) just reads new output without sending input.",
                    },
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Special key presses to send after chars (e.g. ArrowUp, Enter, Escape, Ctrl+C).",
                    },
                    "cols": {
                        "type": "integer",
                        "description": "Resize terminal columns before sending input (1-500). Must be paired with rows.",
                    },
                    "rows": {
                        "type": "integer",
                        "description": "Resize terminal rows before sending input (1-200). Must be paired with cols.",
                    },
                    "yield_time_ms": {
                        "type": "integer",
                        "default": 250,
                        "description": "Milliseconds to wait for output after sending input (default 250).",
                    },
                    **build_shell_output_request_properties(),
                },
                "required": ["session_id"],
            },
            "output_schema": build_shell_output_schema(),
            "annotations": build_tool_annotation_flags(destructive=True),
        },
    }
