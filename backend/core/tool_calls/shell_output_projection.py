"""SoAI - Shell response and retained activity reconciliation [backend/core/tool_calls/shell_output_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_value
from core.terminal.output_buffer import OUTPUT_RETAINED_CHARS
from core.tool_calls.tool_name_policy import tool_call_has_shell_session_output
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_non_negative_strict_int

__all__ = (
    "merge_shell_output_ranges",
    "merge_shell_tool_result_json",
    "project_shell_activity_result",
    "strip_shell_activity_output",
    "serialize_tool_result_for_storage",
)


@dataclass(frozen=True, slots=True)
class _OutputRange:
    output: str
    start: int
    end: int


def _read_output_range(value: JSONValue | None) -> _OutputRange | None:
    if not isinstance(value, dict):
        return None
    start = value.get("output_offset_chars")
    end = value.get("next_output_offset_chars")
    if start is None and end is None:
        return None
    output = value.get("output")
    if (
        not is_non_negative_strict_int(start)
        or not is_non_negative_strict_int(end)
        or not isinstance(output, str)
        or end < start
        or end - start != len(output)
    ):
        raise StateError("Shell output range does not match its text.")
    return _OutputRange(output, start, end)


def merge_shell_output_ranges(existing: JSONDict | None, incoming: JSONDict) -> JSONDict:
    current = _read_output_range(existing)
    update = _read_output_range(incoming)
    if update is None:
        raise StateError("Shell activity output requires explicit character offsets.")
    merged = dict(incoming)
    text, start, end = update.output, update.start, update.end
    if current is not None and existing is not None:
        if existing.get("session_id") != incoming.get("session_id"):
            raise StateError("Shell output source identity changed.")
        overlap_start = max(current.start, update.start)
        overlap_end = min(current.end, update.end)
        if overlap_start < overlap_end and (
            current.output[overlap_start - current.start : overlap_end - current.start]
            != update.output[overlap_start - update.start : overlap_end - update.start]
        ):
            raise StateError("Shell output ranges contain conflicting text.")
        if update.end < current.start:
            return dict(existing)
        if update.start > current.end:
            if incoming.get("output_is_snapshot") is not True:
                raise StateError(
                    "Shell output has a missing range; an authoritative snapshot is required."
                )
            merged["output_has_gap"] = True
        else:
            earlier, later = (
                (current, update) if current.start <= update.start else (update, current)
            )
            text = earlier.output + later.output[max(0, earlier.end - later.start) :]
            start, end = earlier.start, max(earlier.end, later.end)
    if len(text) > OUTPUT_RETAINED_CHARS:
        text = text[-OUTPUT_RETAINED_CHARS:]
        start = end - len(text)
    merged.update(
        {
            "output": text,
            "output_offset_chars": start,
            "next_output_offset_chars": end,
            "output_is_snapshot": True,
        }
    )
    return merged


def serialize_tool_result_for_storage(tool_name: str, result: JSONValue) -> str | None:
    if result is None:
        return None
    shell_activity = (
        tool_call_has_shell_session_output(tool_name)
        and isinstance(result, dict)
        and isinstance(result.get("activity_output"), dict)
    )
    return serialize_json_compact_stable_strict(result, ensure_ascii=not shell_activity)


def strip_shell_activity_output(tool_name: str, result: JSONValue) -> JSONValue:
    if not tool_call_has_shell_session_output(tool_name) or not isinstance(result, dict):
        return result
    return {key: value for key, value in result.items() if key != "activity_output"}


def project_shell_activity_result(tool_name: str, result: JSONValue) -> JSONValue:
    if not tool_call_has_shell_session_output(tool_name) or not isinstance(result, dict):
        return result
    activity = result.get("activity_output")
    if not isinstance(activity, dict):
        return result
    projected = dict(result)
    projected.pop("activity_output", None)
    projected.update(activity)
    return projected


def merge_shell_tool_result_json(
    *,
    tool_name: str,
    existing: str | None,
    incoming: str | None,
) -> str | None:
    if incoming is None or not tool_call_has_shell_session_output(tool_name):
        return incoming
    update = parse_json_value(incoming, field="shell tool result")
    if not isinstance(update, dict):
        return incoming
    previous = parse_json_value(existing, field="retained shell result") if existing else None
    previous_result = previous if isinstance(previous, dict) else {}
    activity = update.get("activity_output")
    if not isinstance(activity, dict):
        activity = dict(update) if _read_output_range(update) is not None else None
    retained = previous_result.get("activity_output")
    if not isinstance(retained, dict):
        retained = (
            dict(previous_result) if _read_output_range(previous_result) is not None else None
        )
    if activity is None and retained is None:
        return incoming
    result = {**previous_result, **update}
    if activity is not None:
        result["activity_output"] = merge_shell_output_ranges(retained, activity)
    elif retained is not None:
        result["activity_output"] = retained
    return serialize_tool_result_for_storage(tool_name, result)
