"""SoAI - Responses result projection into Chat results [backend/core/openai/responses_chat_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ModelOutputContractError
from core.openai.response_terminal_policy import is_successful_response_status
from core.openai.responses_chat_text import iter_responses_chat_text
from core.openai.stream_transcript.result_payloads import (
    OpenAIStreamChoicePayload,
    OpenAIStreamResultPayloadInputs,
    build_openai_stream_result_payload,
)
from core.openai.usage.resolution import normalize_provider_usage
from core.openai.usage.serialization import (
    build_internal_usage_payload,
    extract_public_usage_payload,
)
from core.types.json import JSONDict
from core.types.json_value import require_json_dict_list
from core.validation.integers import is_strict_int

__all__ = ("project_responses_result_to_chat",)


def project_responses_result_to_chat(
    response: JSONDict, *, commentary_positions: frozenset[int] = frozenset()
) -> JSONDict:
    status = response.get("status")
    if not isinstance(status, str) or not is_successful_response_status(status):
        raise ModelOutputContractError("Responses provider did not complete successfully.")
    text_fields: dict[str, list[str]] = {}
    tools: list[JSONDict] = []
    call_ids: set[str] = set()
    incomplete = status == "incomplete"
    for position, item in enumerate(
        require_json_dict_list(response.get("output"), label="Responses output")
    ):
        item_status = item.get("status")
        if item_status is not None and item_status not in (
            "completed",
            "incomplete",
            "in_progress",
        ):
            raise ModelOutputContractError("Responses output item has an invalid status.")
        incomplete = incomplete or item_status in ("incomplete", "in_progress")
        item_type = item.get("type")
        if item_type not in ("message", "reasoning", "function_call"):
            raise ModelOutputContractError("Responses output contains an unsupported item type.")
        if item_type == "function_call":
            call_id, name, arguments = item.get("call_id"), item.get("name"), item.get("arguments")
            if not isinstance(call_id, str) or not call_id or not isinstance(name, str) or not name:
                raise ModelOutputContractError("Responses function call has an invalid identity.")
            if call_id in call_ids:
                raise ModelOutputContractError("Responses function call identity is duplicated.")
            call_ids.add(call_id)
            if not isinstance(arguments, str):
                raise ModelOutputContractError("Responses function call has invalid arguments.")
            tools.append(
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            )
            continue
        for (_, _, field_name), text in iter_responses_chat_text(item):
            if field_name == "content" and position in commentary_positions:
                continue
            if field_name not in text_fields:
                text_fields[field_name] = []
            text_fields[field_name].append(text)
    normalized = normalize_provider_usage(
        usage_payload=response.get("usage"), prompt_tokens_hint=None
    )
    usage = None
    if normalized.usage is not None:
        usage_payload = build_internal_usage_payload(normalized.usage)
        provider_usage = response.get("usage")
        if isinstance(provider_usage, dict):
            usage_payload["prompt_tokens_details"] = provider_usage.get("input_tokens_details")
            usage_payload["completion_tokens_details"] = provider_usage.get("output_tokens_details")
        usage = extract_public_usage_payload(usage_payload)
    response_id = response.get("id")
    created = response.get("created_at")
    model = response.get("model")
    finish_reason = "length" if incomplete else "tool_calls" if tools else "stop"
    details = response.get("incomplete_details")
    if (
        status == "incomplete"
        and isinstance(details, dict)
        and details.get("reason") == "content_filter"
    ):
        finish_reason = "content_filter"
    result = build_openai_stream_result_payload(
        OpenAIStreamResultPayloadInputs(
            result_format="chat",
            result_id=response_id if isinstance(response_id, str) else None,
            result_created_at=created if is_strict_int(created) else None,
            model=model if isinstance(model, str) else None,
            choices=[
                OpenAIStreamChoicePayload(
                    index=0,
                    finish_reason=finish_reason,
                    content="".join(text_fields.get("content", ())),
                    reasoning_content="".join(text_fields.get("reasoning_content", ())),
                    tool_calls=tools,
                )
            ],
            stored_usage=usage,
            override_usage=None,
        )
    ).payload
    if refusals := text_fields.get("refusal"):
        choices = result["choices"]
        if isinstance(choices, list) and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                message["refusal"] = "".join(refusals)
    return result
