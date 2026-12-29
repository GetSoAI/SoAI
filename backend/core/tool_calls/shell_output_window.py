"""SoAI - Bounded shell activity window projection [backend/core/tool_calls/shell_output_window.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.mcp.argument_validation import require_no_unknown_keys
from core.terminal.shell_output_policy import (
    SHELL_ACTIVITY_LONG_LINE_CHARS,
    SHELL_ACTIVITY_WINDOW_CHARS,
    SHELL_ACTIVITY_WINDOW_LINES,
)
from core.tool_calls.shell_output_projection import project_shell_activity_result
from core.tool_calls.tool_name_policy import tool_call_has_shell_session_output
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_non_negative_strict_int

__all__ = ("project_tool_call_output_window",)


def _read_cursor(request: JSONDict, field: str) -> int | None:
    value = request.get(field)
    if value is None:
        return None
    if not is_non_negative_strict_int(value):
        raise ValidationError(f"{field} must be a non-negative integer.")
    return value


def _bounded_text(text: str, *, tail: bool, max_chars: int = SHELL_ACTIVITY_WINDOW_CHARS) -> str:
    if tail:
        text = text[-max_chars:]
        segments = SHELL_ACTIVITY_WINDOW_LINES + int(text.endswith("\n"))
        parts = text.rsplit("\n", segments)
        return "\n".join(parts[-segments:]) if len(parts) > segments else text
    text = text[:max_chars]
    parts = text.split("\n", SHELL_ACTIVITY_WINDOW_LINES)
    if len(parts) > SHELL_ACTIVITY_WINDOW_LINES:
        prefix = "\n".join(parts[:-1])
        return f"{prefix}\n"
    return text


def project_tool_call_output_window(tool_call: JSONDict, request: JSONValue) -> JSONDict:
    tool_name = tool_call.get("tool_name")
    result = project_shell_activity_result(str(tool_name or ""), tool_call.get("result"))
    projected = dict(tool_call)
    if "result" in tool_call:
        projected["result"] = result
    if request is None or not tool_call_has_shell_session_output(str(tool_name or "")):
        return projected
    if not isinstance(request, dict):
        raise ValidationError("output_window must be an object.")
    require_no_unknown_keys(
        request,
        frozenset({"after_chars", "before_chars", "source_id"}),
        build_error=ValidationError,
        message=lambda fields: f"Unknown output_window fields: {', '.join(fields)}",
    )
    after = _read_cursor(request, "after_chars")
    before = _read_cursor(request, "before_chars")
    if after is not None and before is not None:
        raise ValidationError("after_chars and before_chars cannot be combined.")
    if not isinstance(result, dict) or not isinstance(result.get("output"), str):
        return projected
    text = result["output"]
    if not isinstance(text, str):
        raise ValidationError("Shell output must be text.")
    source_start = result.get("output_offset_chars")
    source_end = result.get("next_output_offset_chars")
    ranged = is_non_negative_strict_int(source_start) and is_non_negative_strict_int(source_end)
    start = source_start if is_non_negative_strict_int(source_start) else 0
    end = start + len(text)
    if ranged and source_end != end:
        raise ValidationError("Shell output character range does not match retained text.")
    source_id = (
        f"{tool_call.get('id')}:session:{result.get('session_id')}"
        if ranged
        else f"{tool_call.get('id')}:snapshot:{tool_call.get('live_revision')}"
    )
    requested_source = request.get("source_id")
    if requested_source is not None and not isinstance(requested_source, str):
        raise ValidationError("output_window.source_id must be a string.")
    if (after is not None or before is not None) and requested_source is None:
        raise ValidationError("Output cursors require output_window.source_id.")
    reset = requested_source != source_id
    if after is not None and (after < start or after > end):
        reset = True
    if before is not None and (before < start or before > end):
        reset = True
    if reset:
        after = before = None
    window_start = max(start, after) if after is not None else start
    window_end = min(end, before) if before is not None else end
    selected = _bounded_text(text[window_start - start : window_end - start], tail=after is None)
    if after is None:
        window_start = window_end - len(selected)
    else:
        window_end = window_start + len(selected)
    context = text[
        max(0, window_start - start - SHELL_ACTIVITY_LONG_LINE_CHARS) : min(
            len(text), window_end - start + SHELL_ACTIVITY_LONG_LINE_CHARS
        )
    ]
    max_chars = SHELL_ACTIVITY_WINDOW_CHARS
    if any(len(line) > SHELL_ACTIVITY_LONG_LINE_CHARS for line in context.split("\n")):
        max_chars = SHELL_ACTIVITY_LONG_LINE_CHARS
        selected = _bounded_text(selected, tail=after is None, max_chars=max_chars)
        if after is None:
            window_start = window_end - len(selected)
        else:
            window_end = window_start + len(selected)
    projected["result"] = {
        **result,
        "output": selected,
        "output_is_truncated": window_start > 0 or window_end < end,
        "output_total_chars": end,
        "output_truncated_chars": end - len(selected),
        "output_offset_chars": window_start,
        "next_output_offset_chars": window_end,
        "output_window": {
            "source_id": source_id,
            "start_chars": window_start,
            "end_chars": window_end,
            "retained_start_chars": start,
            "retained_end_chars": end,
            "has_older": window_start > start,
            "has_newer": window_end < end,
            "reset": reset,
            "revision": tool_call.get("live_revision", 0),
            "max_chars": max_chars,
            "max_lines": SHELL_ACTIVITY_WINDOW_LINES,
        },
    }
    return projected
