"""SoAI - Shared OpenAI streaming tool-call rewriting [backend/core/openai/streaming_tool_calls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable

from core.openai.sse_rewrite import rewrite_openai_sse_json_payload_frame
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.tool_calls.chronology import offset_required_chronology_anchor
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_strict_int
from core.validation.strict_numbers import coerce_optional_non_negative_int_strict

__all__ = (
    "inject_collected_tool_calls_into_payload",
    "rewrite_agentic_tool_call_chronology_in_frame",
    "rewrite_missing_tool_call_ids_in_sse_frame",
)


def inject_collected_tool_calls_into_payload(
    payload: JSONDict,
    tool_calls: list[JSONDict],
) -> None:
    choices_value = payload.get("choices")
    if not isinstance(choices_value, list) or not choices_value:
        return
    first_choice = choices_value[0]
    if not isinstance(first_choice, dict):
        return
    message_value = first_choice.get("message")
    if not isinstance(message_value, dict):
        return
    message_value["tool_calls"] = [dict(tool_call) for tool_call in tool_calls]


def _rewrite_tool_call_offsets(
    tool_calls_value: JSONValue,
    *,
    tool_sequence_offset: int,
    content_index_offset: int,
    thinking_index_offset: int,
) -> bool:
    if not isinstance(tool_calls_value, list) or not tool_calls_value:
        return False
    any_updated = False
    for tool_call in tool_calls_value:
        if not isinstance(tool_call, dict):
            continue
        index_value = coerce_optional_non_negative_int_strict(tool_call.get("index"))
        if index_value is not None and tool_sequence_offset:
            tool_call["index"] = index_value + tool_sequence_offset
            any_updated = True
        sequence_index_value = coerce_optional_non_negative_int_strict(
            tool_call.get("sequence_index"),
        )
        if sequence_index_value is not None and tool_sequence_offset:
            tool_call["sequence_index"] = sequence_index_value + tool_sequence_offset
            any_updated = True
        rewritten_index = coerce_optional_non_negative_int_strict(tool_call.get("index"))
        if rewritten_index is None:
            rewritten_index = coerce_optional_non_negative_int_strict(
                tool_call.get("sequence_index"),
            )
            if rewritten_index is not None:
                tool_call["index"] = rewritten_index
                any_updated = True
        content_index_before_value = coerce_optional_non_negative_int_strict(
            tool_call.get("content_index_before"),
        )
        if content_index_before_value is not None and content_index_offset:
            tool_call["content_index_before"] = offset_required_chronology_anchor(
                content_index_before_value,
                "content_index_before",
                offset=content_index_offset,
            )
            any_updated = True
        thinking_index_before_value = coerce_optional_non_negative_int_strict(
            tool_call.get("thinking_index_before"),
        )
        if thinking_index_before_value is not None and thinking_index_offset:
            tool_call["thinking_index_before"] = offset_required_chronology_anchor(
                thinking_index_before_value,
                "thinking_index_before",
                offset=thinking_index_offset,
            )
            any_updated = True
        call_id_value = tool_call.get("id")
        call_id = call_id_value.strip() if isinstance(call_id_value, str) and call_id_value else ""
        if not call_id and rewritten_index is not None:
            tool_call["id"] = f"call_{rewritten_index}"
            any_updated = True
    return any_updated


def _rewrite_tool_calls_in_choices(
    payload: JSONDict,
    callback: Callable[[JSONValue, int, bool], bool],
) -> bool:
    changed = False
    choices_value = payload.get("choices")
    if not isinstance(choices_value, list):
        return False
    for choice_ordinal, choice_value in enumerate(choices_value):
        if not isinstance(choice_value, dict):
            continue
        index_value = choice_value.get("index")
        choice_index = (
            index_value if is_strict_int(index_value) and index_value >= 0 else choice_ordinal
        )
        delta_value = choice_value.get("delta")
        if isinstance(delta_value, dict):
            changed = callback(delta_value.get("tool_calls"), choice_index, True) or changed
        message_value = choice_value.get("message")
        if isinstance(message_value, dict):
            changed = callback(message_value.get("tool_calls"), choice_index, False) or changed
    return changed


def rewrite_agentic_tool_call_chronology_in_frame(
    frame: bytes,
    *,
    tool_sequence_offset: int,
    content_index_offset: int,
    thinking_index_offset: int,
) -> bytes:
    def rewrite_payload(payload: JSONDict) -> bool:
        return _rewrite_tool_calls_in_choices(
            payload,
            lambda tool_calls, choice_index, is_delta: _rewrite_tool_call_offsets(
                tool_calls,
                tool_sequence_offset=tool_sequence_offset,
                content_index_offset=content_index_offset,
                thinking_index_offset=thinking_index_offset,
            ),
        )

    return rewrite_openai_sse_json_payload_frame(
        frame,
        rewrite_payload=rewrite_payload,
    )


def _ensure_tool_call_ids(
    tool_calls_value: JSONValue,
    *,
    choice_index: int,
    is_delta: bool,
    tool_call_ids_by_index: dict[tuple[int, int], str],
    tool_call_ids_by_ordinal: dict[tuple[int, int], tuple[int, str]],
) -> bool:
    if not isinstance(tool_calls_value, list) or not tool_calls_value:
        return False
    changed = False
    for ordinal, call_value in enumerate(tool_calls_value):
        if not isinstance(call_value, dict):
            continue
        ordinal_key = (choice_index, ordinal)
        ordinal_identity = tool_call_ids_by_ordinal.get(ordinal_key)
        index_value = call_value.get("index")
        index = (
            index_value
            if is_strict_int(index_value) and index_value >= 0
            else ordinal_identity[0] if ordinal_identity is not None else ordinal
        )
        if is_delta and index_value is None:
            call_value["index"] = index
            changed = True
        index_key = (choice_index, index)
        known_id = tool_call_ids_by_index.get(index_key)
        existing_id = call_value.get("id")
        provider_id = existing_id.strip() if isinstance(existing_id, str) else ""
        if provider_id:
            if known_id is None:
                tool_call_ids_by_index[index_key] = provider_id
                if ordinal_key not in tool_call_ids_by_ordinal:
                    tool_call_ids_by_ordinal[ordinal_key] = (index, provider_id)
            elif is_delta and known_id == provider_id:
                del call_value["id"]
                changed = True
            continue
        if known_id is None:
            known_id = create_prefixed_hex_id("call")
            tool_call_ids_by_index[index_key] = known_id
            if ordinal_key not in tool_call_ids_by_ordinal:
                tool_call_ids_by_ordinal[ordinal_key] = (index, known_id)
            call_value["id"] = known_id
            changed = True
        elif not is_delta:
            call_value["id"] = known_id
            changed = True
        elif "id" in call_value:
            del call_value["id"]
            changed = True
    return changed


def rewrite_missing_tool_call_ids_in_sse_frame(
    frame_text: str,
    *,
    tool_call_ids_by_index: dict[tuple[int, int], str],
    tool_call_ids_by_ordinal: dict[tuple[int, int], tuple[int, str]],
) -> str:
    if "tool_calls" not in frame_text:
        return frame_text
    original = frame_text.encode("utf-8")

    def rewrite_payload(payload: JSONDict) -> bool:
        return _rewrite_tool_calls_in_choices(
            payload,
            lambda tool_calls, choice_index, is_delta: _ensure_tool_call_ids(
                tool_calls,
                choice_index=choice_index,
                is_delta=is_delta,
                tool_call_ids_by_index=tool_call_ids_by_index,
                tool_call_ids_by_ordinal=tool_call_ids_by_ordinal,
            ),
        )

    rewritten = rewrite_openai_sse_json_payload_frame(
        original,
        rewrite_payload=rewrite_payload,
    )
    if rewritten == original:
        return frame_text
    return rewritten.decode("utf-8")
