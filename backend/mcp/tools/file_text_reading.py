"""SoAI - MCP read_file text mode selection [backend/mcp/tools/file_text_reading.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import codecs
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.files.text_decoding import (
    BinaryContentError,
    UnsupportedTextEncodingError,
    decode_text_preview,
)
from core.serialization.json import serialize_json_compact_stable_strict
from core.validation.booleans import parse_bool_flag_with_default
from mcp.tools.argument_scalars import parse_int, parse_optional_int_strict
from mcp.tools.error import MCPToolError
from mcp.tools.file_content_classification import classify_read_file_content
from mcp.tools.file_indentation_ranges import select_indentation_range
from mcp.tools.file_read_omission_payloads import build_binary_omitted_payload
from mcp.tools.file_text_response_budget import build_prompt_safe_line_payload

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "ReadFileTextOptions",
    "parse_character_paging",
    "build_text_slice_payload",
    "read_text_file_for_tool",
    "require_raw_mode_arguments",
)


_FILE_CONTINUATION = "read_file with the same file_path, mode=slice, render=raw"


@dataclass(frozen=True, slots=True)
class ReadFileTextOptions:
    mode: str
    render: str
    offset: int
    limit: int
    indentation: JSONValue
    character_offset: int | None = None
    character_limit: int | None = None


def parse_character_paging(arguments: JSONDict, *, maximum: int) -> tuple[int | None, int | None]:
    character_offset = parse_optional_int_strict(
        arguments.get("character_offset"),
        field_name="character_offset",
        min_value=0,
        max_value=maximum,
    )
    character_limit = parse_optional_int_strict(
        arguments.get("character_limit"),
        field_name="character_limit",
        min_value=1,
        max_value=maximum,
    )
    if character_limit is not None and character_offset is None:
        character_offset = 0
    return character_offset, character_limit


def require_raw_mode_arguments(arguments: JSONDict) -> None:
    forbidden_keys = ("offset", "limit", "render", "indentation")
    present = [key for key in forbidden_keys if key in arguments and arguments[key] is not None]
    if present:
        raise MCPToolError(
            -32602,
            f"read_file mode=raw reads the full file only and does not accept: {', '.join(present)}. Use mode=slice with render=raw for chunked raw reads.",
        )


def _format_raw_lines(lines: list[str]) -> str:
    return "\n".join(lines)


def _split_lines(decoded: str) -> list[str]:
    if not decoded:
        return []
    lines = decoded.split("\n")
    if decoded.endswith("\n"):
        lines.pop()
    return lines


def _read_raw_file(path: str, lines: list[str]) -> JSONDict:
    total_lines = len(lines)
    content = _format_raw_lines(lines)
    payload: JSONDict = {
        "path": path,
        "mode": "raw",
        "offset": 1,
        "limit": total_lines,
        "total_lines": total_lines,
        "returned_lines": total_lines,
        "start_line": 1 if total_lines > 0 else None,
        "end_line": total_lines if total_lines > 0 else None,
        "next_offset": None,
        "truncated": False,
        "truncation_reason": None,
        "content_truncated": False,
        "serialized_response_chars": 0,
        "max_serialized_response_chars": None,
        "content": content,
    }
    payload["serialized_response_chars"] = len(
        serialize_json_compact_stable_strict(payload, ensure_ascii=False),
    )
    return payload


def build_text_slice_payload(
    path: str,
    options: ReadFileTextOptions,
    lines: list[str],
    *,
    additional_fields: JSONDict | None = None,
    continuation_call: str,
) -> JSONDict:
    total_lines = len(lines)
    start_index = max(0, options.offset - 1)
    selected = lines[start_index : start_index + options.limit]
    start_line = start_index + 1 if selected else None
    if options.character_offset is not None:
        if not selected or options.character_offset > len(selected[0]):
            raise MCPToolError(
                -32602, "Character offset outside the selected line. Restart the line read."
            )
        selected = [selected[0][options.character_offset :]]
    return build_prompt_safe_line_payload(
        path=path,
        mode="slice",
        additional_fields=additional_fields,
        continuation_call=continuation_call,
        character_offset=options.character_offset,
        character_limit=options.character_limit,
        offset=options.offset,
        limit=options.limit,
        total_lines=total_lines,
        selected=selected,
        start_line=start_line,
        render=options.render,
        line_limit_truncated=total_lines > start_index + options.limit,
        indentation=None,
    )


def _read_indentation_file(path: str, options: ReadFileTextOptions, lines: list[str]) -> JSONDict:
    total_lines = len(lines)
    indentation_obj: dict[str, JSONValue] = {}
    if options.indentation is not None and not isinstance(options.indentation, dict):
        raise MCPToolError(-32602, "Indentation must be an object")
    if isinstance(options.indentation, dict):
        indentation_obj = {
            str(key): value for key, value in options.indentation.items() if isinstance(key, str)
        }
    anchor = parse_int(
        indentation_obj.get("anchor_line"),
        default=options.offset,
        min_value=1,
        max_value=max(total_lines, 1),
    )
    max_levels = parse_int(
        indentation_obj.get("max_levels"),
        default=0,
        min_value=0,
        max_value=1000,
    )
    include_siblings = parse_bool_flag_with_default(
        indentation_obj.get("include_siblings"),
        default=False,
    )
    include_header = parse_bool_flag_with_default(
        indentation_obj.get("include_header"),
        default=True,
    )
    max_lines = parse_int(
        indentation_obj.get("max_lines"),
        default=options.limit,
        min_value=1,
        max_value=options.limit,
    )
    indentation_payload: JSONDict = {
        "anchor_line": anchor,
        "max_levels": max_levels,
        "include_siblings": include_siblings,
        "include_header": include_header,
        "max_lines": max_lines,
    }
    if total_lines == 0:
        return build_prompt_safe_line_payload(
            path=path,
            mode="indentation",
            continuation_call=_FILE_CONTINUATION,
            offset=options.offset,
            limit=options.limit,
            total_lines=total_lines,
            selected=[],
            start_line=None,
            render=options.render,
            line_limit_truncated=False,
            indentation=indentation_payload,
        )
    try:
        start_index, end_index, truncated = select_indentation_range(
            lines,
            anchor_line=anchor,
            max_levels=max_levels,
            include_siblings=include_siblings,
            include_header=include_header,
            max_lines=max_lines,
        )
    except ValidationError as exception:
        raise MCPToolError(-32602, str(exception)) from exception
    selected = lines[start_index : end_index + 1]
    return build_prompt_safe_line_payload(
        path=path,
        mode="indentation",
        continuation_call=_FILE_CONTINUATION,
        offset=options.offset,
        limit=options.limit,
        total_lines=total_lines,
        selected=selected,
        start_line=start_index + 1 if selected else None,
        render=options.render,
        line_limit_truncated=truncated,
        indentation=indentation_payload,
    )


def read_text_file_for_tool(path: str, options: ReadFileTextOptions, data: bytes) -> JSONDict:
    classification = classify_read_file_content(path, data)
    decoded: str | None = None
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) and not data.startswith(
        codecs.BOM_UTF32_LE
    ):
        try:
            decoded = decode_text_preview(data, truncated=False).content
        except (BinaryContentError, UnsupportedTextEncodingError) as exception:
            if classification.text_safe:
                raise MCPToolError(
                    -32602, "Cannot safely read this file as UTF-16 text."
                ) from exception
        if decoded is not None and options.mode == "raw":
            decoded = f"\ufeff{decoded}"
    elif classification.text_safe:
        decoded = data.decode("utf-8" if options.mode == "raw" else "utf-8-sig", errors="replace")
    if decoded is None:
        return build_binary_omitted_payload(
            path=path,
            mode=options.mode,
            offset=options.offset,
            limit=options.limit,
            classification=classification,
        )
    lines = _split_lines(decoded)
    if options.mode == "raw":
        return _read_raw_file(path, lines)
    if options.mode == "slice":
        return build_text_slice_payload(path, options, lines, continuation_call=_FILE_CONTINUATION)
    return _read_indentation_file(path, options, lines)
