"""SoAI - MCP utility tool definition: random_generate [backend/mcp/tools/utility_tool_definitions/random_generate.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from mcp.tools.icons import ICON_DICE
from mcp.tools.random_tools import (
    CHOICE_BUDGET_MIB,
    DEFAULT_CHARSET,
    DEFAULT_COUNT,
    DEFAULT_FLOAT_MAXIMUM,
    DEFAULT_INTEGER_MAXIMUM,
    DEFAULT_LENGTH,
    DEFAULT_MINIMUM,
    MAX_COUNT,
    MAX_LENGTH,
    RANDOM_CHARSETS,
    RANDOM_TYPES,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_random_generate_tool_definitions",)


def build_random_generate_tool_definitions() -> dict[str, JSONDict]:
    return {
        "random_generate": {
            "title": "Random Generator",
            "description": "Generate OS-backed random numbers, UUIDs, strings, or selections",
            "icons": [build_tool_icon_entry(ICON_DICE)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "type": {
                        "type": "string",
                        "description": "Type of random value to generate",
                        "enum": list(RANDOM_TYPES),
                    },
                    "min": {
                        "type": "number",
                        "description": f"Lower bound (default {DEFAULT_MINIMUM}). Integer mode requires a whole number.",
                    },
                    "max": {
                        "type": "number",
                        "description": (
                            f"Upper bound (default {DEFAULT_INTEGER_MAXIMUM} for integer, "
                            f"{DEFAULT_FLOAT_MAXIMUM} for float). Integer mode requires a whole number."
                        ),
                    },
                    "length": {
                        "type": "integer",
                        "description": f"String length (default {DEFAULT_LENGTH}, clamped to 1–{MAX_LENGTH})",
                    },
                    "charset": {
                        "type": "string",
                        "description": (
                            f"String alphabet (default {DEFAULT_CHARSET}): "
                            f"{', '.join(name for name, _ in RANDOM_CHARSETS)}. "
                            "Password strings are ordinary tool results visible to the model."
                        ),
                    },
                    "choices": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Nonempty array of strings for choice. The encoded input and "
                            f"largest possible output array must each fit within {CHOICE_BUDGET_MIB} MiB."
                        ),
                    },
                    "replacement": {
                        "type": "boolean",
                        "description": (
                            "Choice only. Defaults to true for independent draws. Use false to "
                            "sample separate input positions. Draw every position to shuffle."
                        ),
                    },
                    "count": {
                        "type": "integer",
                        "description": (
                            f"Number of values (default {DEFAULT_COUNT}, clamped to 1–{MAX_COUNT}). "
                            "Without replacement, count must be within those limits and no larger "
                            "than the number of choices."
                        ),
                    },
                },
                "required": ["type"],
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "values": {
                        "type": "array",
                        "description": "Array of generated values",
                    },
                    "type": {"type": "string"},
                    "count": {"type": "integer"},
                },
            },
            "annotations": build_tool_annotation_flags(read_only=True),
        },
    }
