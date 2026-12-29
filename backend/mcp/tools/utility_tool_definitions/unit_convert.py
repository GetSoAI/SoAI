"""SoAI - MCP utility tool definition: unit_convert [backend/mcp/tools/utility_tool_definitions/unit_convert.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from mcp.tools.icons import ICON_CONVERT
from mcp.tools.unit_conversion_units import MAX_UNIT_LENGTH, UNIT_CATEGORIES

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_unit_convert_tool_definitions",)


def build_unit_convert_tool_definitions() -> dict[str, JSONDict]:
    return {
        "unit_convert": {
            "title": "Unit Converter",
            "description": (
                "Convert between units of the same category. Symbols are case-sensitive. Use kB "
                "for 1000 bytes, KiB for 1024, qualified regional units, and Δ units for "
                "temperature differences. Read result_text for the exact value."
            ),
            "icons": [build_tool_icon_entry(ICON_CONVERT)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "value": {
                        "type": "number",
                        "description": (
                            "Finite number within the float range. "
                            "Absolute temperatures cannot be below absolute zero."
                        ),
                    },
                    "from_unit": {
                        "type": "string",
                        "maxLength": MAX_UNIT_LENGTH,
                        "description": (
                            "Case-sensitive symbol or case-insensitive full name. Use B for bytes, b for bits, "
                            "SI or IEC prefixes (kB through QB, KiB through QiB), and /s, /min or /h for data rates."
                        ),
                    },
                    "to_unit": {
                        "type": "string",
                        "maxLength": MAX_UNIT_LENGTH,
                        "description": "Target symbol or full name in the same category.",
                    },
                    "category": {
                        "type": "string",
                        "description": "Unit category (auto-detected from the units when omitted)",
                        "enum": list(UNIT_CATEGORIES),
                    },
                },
                "required": ["value", "from_unit", "to_unit"],
            },
            "output_schema": {
                "type": "object",
                "properties": {
                    "result": {
                        "type": "number",
                        "description": (
                            "Converted value rounded to binary64. Overflow and underflow to zero "
                            "are rejected. Use result_text for the exact result."
                        ),
                    },
                    "result_text": {
                        "type": "string",
                        "description": "Exact decimal or reduced fraction",
                    },
                    "from_value_text": {"type": "string", "description": "Exact source value"},
                    "from_value": {
                        "type": "number",
                        "description": (
                            "Source integer or rounded fractional value. JSON clients may round "
                            "large integers. Use from_value_text for the exact input."
                        ),
                    },
                    "from_unit": {"type": "string", "description": "Canonical unit symbol"},
                    "to_unit": {"type": "string", "description": "Canonical unit symbol"},
                    "category": {"type": "string"},
                    "expression": {
                        "type": "string",
                        "description": "Conversion using exact source and result text",
                    },
                },
            },
            "annotations": build_tool_annotation_flags(
                read_only=True,
                destructive=False,
                idempotent=True,
                open_world=False,
            ),
        },
    }
