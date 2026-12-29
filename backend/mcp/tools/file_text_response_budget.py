"""SoAI - MCP read_file text response budget [backend/mcp/tools/file_text_response_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.serialization.json import serialize_json_compact_stable_strict

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.types.json import JSONDict

__all__ = ("build_prompt_safe_line_payload",)

_MAX_SERIALIZED_RESPONSE_CHARS: int = 20_000


def _build_line_payload(
    *,
    path: str,
    mode: str,
    offset: int,
    limit: int,
    total_lines: int,
    selected: list[str],
    start_line: int | None,
    line_limit_truncated: bool,
    truncation_reason: str | None,
    content_truncated: bool,
    indentation: JSONDict | None,
    additional_fields: JSONDict | None = None,
) -> JSONDict:
    returned_lines = len(selected)
    end_line = (
        None if start_line is None or returned_lines == 0 else start_line + returned_lines - 1
    )
    if returned_lines == 0 or end_line is None:
        next_offset = None
    elif (mode == "slice" and end_line < total_lines) or (
        line_limit_truncated and end_line < total_lines
    ):
        next_offset = end_line + 1
    else:
        next_offset = None
    payload: JSONDict = {
        **(additional_fields or {}),
        "path": path,
        "mode": mode,
        "offset": offset,
        "limit": limit,
        "total_lines": total_lines,
        "returned_lines": returned_lines,
        "start_line": start_line,
        "end_line": end_line,
        "next_offset": next_offset,
        "truncated": line_limit_truncated or next_offset is not None or content_truncated,
        "truncation_reason": truncation_reason,
        "content_truncated": content_truncated,
        "max_serialized_response_chars": _MAX_SERIALIZED_RESPONSE_CHARS,
        "serialized_response_chars": 0,
        "content": "\n".join(selected),
    }
    if indentation is not None:
        payload["indentation"] = indentation
    serialized_chars = len(serialize_json_compact_stable_strict(payload, ensure_ascii=False))
    chars_without_size = serialized_chars - len(str(payload["serialized_response_chars"]))
    while (adjusted := chars_without_size + len(str(serialized_chars))) != serialized_chars:
        serialized_chars = adjusted
    payload["serialized_response_chars"] = serialized_chars
    return payload


def _payload_exceeds_budget(payload: JSONDict) -> bool:
    serialized_chars = payload.get("serialized_response_chars")
    return isinstance(serialized_chars, int) and serialized_chars > _MAX_SERIALIZED_RESPONSE_CHARS


def build_prompt_safe_line_payload(
    *,
    path: str,
    mode: str,
    offset: int,
    limit: int,
    total_lines: int,
    selected: list[str],
    start_line: int | None,
    render: str,
    line_limit_truncated: bool,
    indentation: JSONDict | None,
    additional_fields: JSONDict | None = None,
    continuation_call: str,
    character_offset: int | None = None,
    character_limit: int | None = None,
) -> JSONDict:
    first_line = start_line or offset

    def line_prefix(index: int) -> str:
        return "" if render == "raw" else f"{first_line + index}: "

    rendered: list[str] = []
    remaining = _MAX_SERIALIZED_RESPONSE_CHARS
    for index, line in enumerate(selected):
        prefix = line_prefix(index)
        remaining -= len(prefix) + len(line) + (2 if index else 0)
        if remaining < 0:
            break
        rendered.append(f"{prefix}{line}")

    def page(lines: list[str], reason: str | None, partial_chars: int | None = None) -> JSONDict:
        fields = additional_fields
        if character_offset is not None or partial_chars is not None:
            position = character_offset or 0
            fields = {
                **(fields or {}),
                "character_offset": position,
                "next_character_offset": (
                    None if partial_chars is None else position + partial_chars
                ),
            }
            if partial_chars is not None:
                fields["continuation"] = (
                    f"Use {continuation_call}, offset=start_line, limit=1 and character_offset=next_character_offset before advancing lines."
                )
        return _build_line_payload(
            path=path,
            mode=mode,
            offset=offset,
            limit=limit,
            total_lines=total_lines,
            selected=lines,
            start_line=start_line,
            line_limit_truncated=line_limit_truncated or reason == "serialized_size",
            truncation_reason=reason,
            content_truncated=partial_chars is not None,
            indentation=indentation,
            additional_fields=fields,
        )

    if not selected or character_limit is None or len(selected[0]) <= character_limit:
        if len(rendered) == len(selected):
            full = page(rendered, "line_limit" if line_limit_truncated else None)
            if not _payload_exceeds_budget(full):
                return full
        complete = _largest_fitting_prefix(
            min(len(rendered), len(selected) - 1),
            lambda count: page(rendered[:count], "serialized_size"),
        )
        if complete is not None:
            return complete
    if selected:
        prefix = line_prefix(0)
        maximum = min(len(selected[0]) - 1, _MAX_SERIALIZED_RESPONSE_CHARS - len(prefix))
        if character_limit is not None:
            maximum = min(maximum, character_limit)

        def character_page(count: int) -> JSONDict:
            reason = "character_limit" if count == character_limit else "serialized_size"
            return page([f"{prefix}{selected[0][:count]}"], reason, count)

        partial = _largest_fitting_prefix(maximum, character_page)
        if partial is not None:
            return partial
    raise ValidationError("File response metadata exceeds the response budget.")


def _largest_fitting_prefix(maximum: int, build: Callable[[int], JSONDict]) -> JSONDict | None:
    best = None
    minimum = 1
    count = maximum
    while minimum <= maximum:
        candidate = build(count)
        if _payload_exceeds_budget(candidate):
            maximum = count - 1
        else:
            best = candidate
            minimum = count + 1
        count = (minimum + maximum) // 2
    return best
