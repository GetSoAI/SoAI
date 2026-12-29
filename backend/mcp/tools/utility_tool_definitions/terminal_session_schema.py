"""SoAI - MCP utility tool definition fragments for terminal sessions [backend/mcp/tools/utility_tool_definitions/terminal_session_schema.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.terminal.shell_output_policy import (
    DEFAULT_SHELL_OUTPUT_CHARS,
    DEFAULT_SHELL_OUTPUT_PAGE_LINES,
    MAX_SHELL_OUTPUT_CHARS,
    MAX_SHELL_OUTPUT_PAGE_LINES,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "build_shell_output_request_properties",
    "build_terminal_session_input_properties",
    "build_terminal_session_output_properties",
)


def build_shell_output_request_properties() -> JSONDict:
    return {
        "max_output_tokens": {
            "type": "integer",
            "description": (
                "Output character budget is four times this approximate token allowance "
                f"(default {DEFAULT_SHELL_OUTPUT_CHARS} characters; maximum {MAX_SHELL_OUTPUT_CHARS})."
            ),
        },
        "limit": {
            "type": "integer",
            "default": DEFAULT_SHELL_OUTPUT_PAGE_LINES,
            "description": f"Maximum transcript lines or search matches (max {MAX_SHELL_OUTPUT_PAGE_LINES}).",
        },
    }


def build_terminal_session_input_properties() -> JSONDict:
    return {
        "session_id": {
            "type": "integer",
            "description": "Session identifier returned by a previous shell call.",
        },
    }


def build_terminal_session_output_properties() -> JSONDict:
    return {
        "output": {"type": "string"},
        "session_id": {"type": "integer"},
        "exit_code": {"type": "integer"},
        "status": {"type": "string", "enum": ["running"]},
    }
