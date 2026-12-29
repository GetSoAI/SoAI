"""SoAI - MCP content envelope builders [backend/core/mcp/content_envelopes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.math.symbolic_response_validation import is_valid_symbolic_projection
from core.serialization.json import (
    serialize_json_compact_stable_strict,
    serialize_json_pretty_sorted_strict,
)
from core.types.json import JSONDict, JSONValue

__all__ = (
    "calculator_result_content",
    "build_json_resource_content",
    "build_inline_tool_result",
    "build_resource_contents_result",
    "build_text_prompt_result",
    "read_calculator_result_content",
)


def build_inline_tool_result(result_payload: JSONValue) -> JSONDict:
    return {
        "content": [{"type": "text", "text": serialize_json_compact_stable_strict(result_payload)}],
        "structuredContent": result_payload,
        "isError": False,
    }


def read_calculator_result_content(result: JSONDict) -> JSONDict | None:
    if result.get("isError") is not False:
        return None
    return calculator_result_content(result.get("structuredContent"))


def calculator_result_content(content: JSONValue) -> JSONDict | None:
    if not isinstance(content, dict) or not isinstance(content.get("expression"), str):
        return None
    projection = {key: value for key, value in content.items() if key != "expression"}
    return content if is_valid_symbolic_projection(projection) else None


def build_json_resource_content(*, uri: str, payload: JSONValue) -> JSONDict:
    return {
        "uri": uri,
        "mimeType": "application/json",
        "text": serialize_json_pretty_sorted_strict(payload),
    }


def build_resource_contents_result(*contents: JSONDict) -> JSONDict:
    return {"contents": list(contents)}


def build_text_prompt_result(*, description: str, text: str) -> JSONDict:
    return {
        "description": description,
        "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
    }
