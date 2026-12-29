"""SoAI - Tool result prompt shaping for agent context [backend/core/tool_calls/tool_result_prompt_shaping.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.logging.trace import get_logger
from core.mcp.content_envelopes import (
    build_inline_tool_result,
    calculator_result_content,
    read_calculator_result_content,
)
from core.openai.truncation import build_marker_truncation_text
from core.tool_calls.tool_result_omission import shell_read_coordinates, text_page_keys
from core.tool_calls.tool_result_prompt_primitives import (
    MAX_EMERGENCY_PASSES,
    TRUNCATED_KEY,
    ToolResultPromptShapingStats,
    depth_truncation_payload,
    omit_items_payload,
    redaction_payload,
    safe_json_dumps,
)
from core.tool_calls.tool_result_prompt_settings import DEFAULT_TOOL_RESULT_PROMPT_MAX_DEPTH
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_non_negative_strict_int

__all__ = (
    "ToolResultPromptShapingStats",
    "shape_tool_result_json_for_prompt",
    "serialize_retained_prompt_result",
)

_CALCULATOR_PROJECTION_DEPTH = 2 * DEFAULT_TOOL_RESULT_PROMPT_MAX_DEPTH
LOGGER_NAME = "SoAI.core.tool_calls.tool_result_prompt_shaping"


def _truncate_string(value: str, *, max_chars: int, stats: ToolResultPromptShapingStats) -> str:
    if len(value) <= max_chars:
        return value
    stats.truncated_strings += 1
    return build_marker_truncation_text(original=value, max_total_chars=max_chars)


def _shape_value(
    value: JSONValue,
    *,
    depth: int,
    max_depth: int,
    per_string_cap: int,
    max_items: int,
    max_keys: int,
    stats: ToolResultPromptShapingStats,
    priority_keys: tuple[str, ...] = (),
) -> JSONValue:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return _truncate_string(value, max_chars=per_string_cap, stats=stats)
    if depth > max_depth:
        stats.max_depth_truncations += 1
        return depth_truncation_payload()
    if isinstance(value, list):
        items = value[:max_items]
        omitted = max(0, len(value) - len(items))
        shaped_list: list[JSONValue] = [
            _shape_value(
                item,
                depth=depth + 1,
                max_depth=max_depth,
                per_string_cap=per_string_cap,
                max_items=max_items,
                max_keys=max_keys,
                stats=stats,
            )
            for item in items
        ]
        if omitted:
            stats.omitted_items += omitted
            shaped_list.append(omit_items_payload(omitted_items=omitted))
        return shaped_list
    if isinstance(value, dict):
        keys = [key for key in value if isinstance(key, str)]
        if priority_keys:
            keys = list(priority_keys) + sorted(key for key in keys if key not in priority_keys)
        else:
            keys.sort()
        kept_keys = keys[:max_keys]
        omitted = max(0, len(keys) - len(kept_keys))
        shaped_dict: JSONDict = {}
        for key in kept_keys:
            raw_item = value.get(key)
            if key.endswith("_base64"):
                original_text = raw_item if isinstance(raw_item, str) else str(raw_item)
                stats.redacted_binary_base64 += 1
                shaped_dict[key] = redaction_payload(
                    reason=f"{key}_redacted_for_prompt",
                    original_chars=len(original_text),
                )
                continue
            shaped_dict[key] = _shape_value(
                raw_item,
                depth=depth + 1,
                max_depth=max_depth,
                per_string_cap=per_string_cap,
                max_items=max_items,
                max_keys=max_keys,
                stats=stats,
            )
        if omitted:
            stats.omitted_keys += omitted
            shaped_dict[TRUNCATED_KEY] = {"omitted_keys": int(omitted)}
        return shaped_dict
    return _truncate_string(str(value), max_chars=per_string_cap, stats=stats)


def serialize_retained_prompt_result(result: JSONValue) -> str:
    size = len(safe_json_dumps(result))
    projected = _shape_value(
        result,
        depth=0,
        max_depth=size,
        per_string_cap=size,
        max_items=size,
        max_keys=size,
        stats=ToolResultPromptShapingStats(
            tool_name="memory_conversation_history", original_chars=size, shaped_chars=0
        ),
    )
    return safe_json_dumps(projected)


def _drop_large_fields(value: JSONValue, stats: ToolResultPromptShapingStats) -> JSONValue:
    if isinstance(value, list):
        return [_drop_large_fields(item, stats) for item in value]
    if not isinstance(value, dict):
        return value
    drop_keys = frozenset(
        {
            "content",
            "snapshot",
            "html",
            "markdown",
            "text",
            "output",
            "stdout",
            "stderr",
            "page_source",
            "body",
            "response",
        },
    )
    shaped: JSONDict = {}
    for key, raw_item in value.items():
        if not isinstance(key, str):
            continue
        if key in drop_keys and raw_item is not None:
            raw_text = raw_item if isinstance(raw_item, str) else safe_json_dumps(raw_item)
            stats.emergency_drops += 1
            shaped[key] = redaction_payload(
                reason="tool_result_field_dropped_for_prompt",
                original_chars=len(raw_text),
            )
            continue
        shaped[key] = _drop_large_fields(raw_item, stats)
    return shaped


def _plan_prompt_page(result: JSONDict, budget: int) -> str | None:
    markdown = result.get("markdown")
    revision = result.get("revision")
    offset = result.get("offset", 0)
    if not (
        isinstance(markdown, str)
        and is_non_negative_strict_int(revision)
        and is_non_negative_strict_int(offset)
    ):
        return None
    if any(
        key.endswith("_base64") or isinstance(value, dict | list) for key, value in result.items()
    ):
        return None
    page = dict(result)
    if page.get("next_offset") is not None:
        page["continuation"] = "Call plan_get with offset=next_offset and this revision."
    serialized = safe_json_dumps(page)
    if len(serialized) <= budget:
        return serialized
    page["continuation"] = "Call plan_get with offset=next_offset and this revision."
    length = min(len(markdown), budget)
    while length:
        page["markdown"] = markdown[:length]
        page["next_offset"] = offset + length
        serialized = safe_json_dumps(page)
        if len(serialized) <= budget:
            return serialized
        length = min(length - 1, length * budget // len(serialized))
    return None


def shape_tool_result_json_for_prompt(
    *,
    tool_name: str,
    tool_result: JSONValue,
    max_chars: int,
    max_depth: int,
    max_items: int,
    max_keys: int,
    continuation: str = "",
) -> tuple[str, ToolResultPromptShapingStats]:
    resolved_tool_name = str(tool_name or "").strip()
    if resolved_tool_name == "calculator" and isinstance(tool_result, dict):
        content = read_calculator_result_content(tool_result)
        if content is not None and tool_result == build_inline_tool_result(content):
            tool_result = content
        elif content is None and "expression" in tool_result:
            content = calculator_result_content(tool_result)
        if (
            content is tool_result
            and content is not None
            and max_depth >= DEFAULT_TOOL_RESULT_PROMPT_MAX_DEPTH
        ):
            max_depth = max(max_depth, _CALCULATOR_PROJECTION_DEPTH)
    resolved_max_chars = max(1000, int(max_chars))
    per_string_cap = max(64, min(resolved_max_chars, int(resolved_max_chars * 0.9)))
    if resolved_tool_name in ("read_file", "skill_read"):
        per_string_cap = resolved_max_chars
    current_max_items = max(1, int(max_items))
    current_max_keys = max(1, int(max_keys))
    current_max_depth = max(1, int(max_depth))
    stats = ToolResultPromptShapingStats(
        tool_name=resolved_tool_name or "unknown",
        original_chars=len(safe_json_dumps(tool_result)),
        shaped_chars=0,
    )
    if resolved_tool_name in ("plan_get", "plan_write") and isinstance(tool_result, dict):
        plan_page = _plan_prompt_page(tool_result, resolved_max_chars)
        if plan_page is not None:
            stats.shaped_chars = len(plan_page)
            if stats.original_chars > resolved_max_chars:
                stats.truncated_strings = 1
            return plan_page, stats
    priority_keys = text_page_keys(resolved_tool_name, tool_result)[:current_max_keys]
    coordinates = shell_read_coordinates(resolved_tool_name, tool_result)
    logger = get_logger(LOGGER_NAME)
    attempt = 0
    while attempt < MAX_EMERGENCY_PASSES:
        attempt += 1
        if attempt >= 7:
            per_string_cap = min(int(per_string_cap), 256)
            current_max_items = min(int(current_max_items), 25)
            current_max_keys = min(int(current_max_keys), 75)
            current_max_depth = min(int(current_max_depth), 4)
        if attempt >= 8:
            per_string_cap = min(int(per_string_cap), 128)
            current_max_items = min(int(current_max_items), 5)
            current_max_keys = min(int(current_max_keys), 30)
            current_max_depth = min(int(current_max_depth), 3)
        stats.redacted_binary_base64 = 0
        stats.truncated_strings = 0
        stats.omitted_keys = 0
        stats.omitted_items = 0
        stats.max_depth_truncations = 0
        stats.emergency_drops = 0
        shaped_value = _shape_value(
            tool_result,
            depth=0,
            max_depth=int(current_max_depth),
            per_string_cap=int(per_string_cap),
            max_items=int(current_max_items),
            max_keys=max(len(priority_keys), current_max_keys),
            priority_keys=priority_keys,
            stats=stats,
        )
        if continuation and (
            stats.truncated_strings
            or stats.omitted_items
            or stats.omitted_keys
            or stats.max_depth_truncations
        ):
            if isinstance(shaped_value, dict):
                shaped_value.update(coordinates)
                shaped_value["__soai_continuation__"] = continuation
            else:
                shaped_value = {
                    "partial_result": shaped_value,
                    "__soai_continuation__": continuation,
                }
        shaped_json = safe_json_dumps(shaped_value)
        shaped_len = len(shaped_json)
        if shaped_len <= resolved_max_chars:
            stats.shaped_chars = len(shaped_json)
            if stats.changed:
                logger.trace(
                    "Shaped tool result for prompt (tool=%s, original_chars=%s, shaped_chars=%s, redacted_binary_base64=%s, truncated_strings=%s, omitted_keys=%s, omitted_items=%s, max_depth=%s, emergency_drops=%s).",
                    stats.tool_name,
                    stats.original_chars,
                    len(shaped_json),
                    stats.redacted_binary_base64,
                    stats.truncated_strings,
                    stats.omitted_keys,
                    stats.omitted_items,
                    stats.max_depth_truncations,
                    stats.emergency_drops,
                )
            return shaped_json, stats
        if attempt >= 3:
            reduced = _drop_large_fields(shaped_value, stats)
            if continuation and isinstance(reduced, dict) and stats.emergency_drops:
                reduced["__soai_continuation__"] = continuation
            reduced_json = safe_json_dumps(reduced)
            if len(reduced_json) <= resolved_max_chars:
                stats.shaped_chars = len(reduced_json)
                logger.debug(
                    "Shaped tool result for prompt after field drops (tool=%s, original_chars=%s, shaped_chars=%s, emergency_drops=%s).",
                    stats.tool_name,
                    stats.original_chars,
                    len(reduced_json),
                    stats.emergency_drops,
                )
                return reduced_json, stats
        ratio = float(shaped_len) / float(resolved_max_chars)
        scale = min(0.75, 1.0 / max(1.0, ratio))
        per_string_cap = max(64, int(per_string_cap * scale))
        if current_max_items > 1:
            current_max_items = max(1, int(current_max_items * scale))
        if current_max_keys > 1:
            current_max_keys = max(1, int(current_max_keys * scale))
        if attempt >= 4 and current_max_depth > 1:
            current_max_depth = max(1, int(current_max_depth) - 1)
    stub_payload: JSONDict = {
        TRUNCATED_KEY: {
            "reason": "tool_result_too_large_for_prompt",
            "tool": stats.tool_name,
            "original_chars": stats.original_chars,
        },
    }
    if continuation:
        stub_payload.update(coordinates)
        stub_payload["__soai_continuation__"] = continuation
    stub_json = safe_json_dumps(stub_payload)
    stats.shaped_chars = len(stub_json)
    logger.warning(
        "Tool result exceeded prompt shaping budget; replaced with stub (tool=%s, original_chars=%s, shaped_chars=%s).",
        stats.tool_name,
        stats.original_chars,
        stats.shaped_chars,
    )
    return stub_json, stats
