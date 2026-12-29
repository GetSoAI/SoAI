"""SoAI - Responses function history validation [backend/core/openai/responses_function_sequence.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.openai.chat_messages_contracts import validate_internal_chat_messages_contracts
from core.types.json import JSONDict, JSONValue
from core.validation.strings import coerce_optional_trimmed_str

__all__ = ("validate_responses_function_sequence",)


def _project_messages(items: tuple[JSONDict, ...]) -> list[JSONValue]:
    messages: list[JSONValue] = []
    calls: list[JSONValue] = []
    call_ids: set[str] = set()
    references: set[str] = set()
    pending_references: set[str] = set()
    matched_reference_count = 0
    results_started = False
    for item in items:
        item_type = item.get("type")
        if item_type == "item_reference":
            reference_id = coerce_optional_trimmed_str(item.get("id"))
            if reference_id is not None:
                pending_references.add(reference_id)
            continue
        if item_type == "function_call":
            if results_started:
                calls = []
                call_ids.clear()
                references.clear()
                matched_reference_count = 0
                results_started = False
            call_id = coerce_optional_trimmed_str(item.get("call_id"))
            calls.append({"id": call_id})
            if call_id is not None:
                call_ids.add(call_id)
            continue
        if item_type == "function_call_output":
            call_id = coerce_optional_trimmed_str(item.get("call_id"))
            references.update(pending_references)
            pending_references.clear()
            if (
                call_id is not None
                and call_id not in call_ids
                and matched_reference_count < len(references)
            ):
                matched_reference_count += 1
                call_ids.add(call_id)
                calls.append({"id": call_id})
            if calls and not results_started:
                messages.append({"role": "assistant", "tool_calls": calls})
            messages.append({"role": "tool", "tool_call_id": call_id})
            results_started = True
            continue
        if item.get("role") is None:
            continue
        if calls and not results_started:
            messages.append({"role": "assistant", "tool_calls": calls})
        messages.append({"role": "user"})
        calls = []
        call_ids.clear()
        references.clear()
        pending_references.clear()
        matched_reference_count = 0
        results_started = False
    if calls and not results_started:
        messages.append({"role": "assistant", "tool_calls": calls})
    return messages


def validate_responses_function_sequence(items: tuple[JSONDict, ...]) -> None:
    try:
        validate_internal_chat_messages_contracts({"messages": _project_messages(items)})
    except ValidationError as error:
        error.public_param = "input"
        if error.public_message is None:
            error.public_message = (
                "Function-call history is invalid. Supply unique, non-empty call IDs and "
                "exactly one matching result for each call, then retry."
            )
        raise
