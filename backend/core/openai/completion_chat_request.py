"""SoAI - Plain-text Chat request projection [backend/core/openai/completion_chat_request.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.errors.exceptions import ValidationError
from core.models.model_context import ModelContext
from core.openai.chat_message_validation import validate_chat_message_dict
from core.openai.chat_template_role_policy import (
    prepare_openai_request_for_chat_template_role_policy,
)
from core.openai.endpoint_request_contracts import (
    OpenAIRequestBodyOperation,
    contract_for_openai_request_body_operation,
)
from core.openai.message_sequence_normalization import coerce_openai_message_content_to_text
from core.openai.openai_current import COMPLETIONS_CREATE_FIELDS
from core.openai.output_token_cap import OUTPUT_TOKEN_CAP_FIELDS, resolve_output_token_cap
from core.openai.request_features import request_includes_tool_calling
from core.openai.upstream_request_customization import (
    SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER,
    resolve_openai_upstream_request_customization,
)
from core.openai.upstream_request_payloads import shape_openai_upstream_request_body
from core.types.json import JSONDict
from core.types.json_value import copy_json_dict

__all__ = (
    "has_explicit_chat_template",
    "prepare_completion_chat_request",
    "project_chat_payload_to_completion",
)


def project_chat_payload_to_completion(request_payload: JSONDict) -> JSONDict:
    effective_payload = dict(request_payload)
    tools = effective_payload.get("tools")
    tool_choice = effective_payload.get("tool_choice")
    parallel_tool_calls = effective_payload.get("parallel_tool_calls")
    has_only_inert_tool_controls = (
        ("tools" not in effective_payload or tools is None or tools == [])
        and (
            "tool_choice" not in effective_payload
            or tool_choice is None
            or (
                isinstance(tool_choice, str)
                and tool_choice.strip().casefold() in {"", "auto", "none"}
            )
        )
        and (
            "parallel_tool_calls" not in effective_payload
            or parallel_tool_calls is None
            or parallel_tool_calls is False
        )
    )
    if has_only_inert_tool_controls and not request_includes_tool_calling(effective_payload)[0]:
        effective_payload.pop("tools", None)
        effective_payload.pop("tool_choice", None)
        effective_payload.pop("parallel_tool_calls", None)

    messages = effective_payload.get("messages")
    if not isinstance(messages, list):
        raise ValidationError("Completion fallback requires Chat messages.")
    lines: list[str] = []
    for index, value in enumerate(messages):
        if not isinstance(value, dict):
            raise ValidationError("Chat messages must be objects.")
        validate_chat_message_dict(value, message_index=index)
        role = value.get("role")
        content = value.get("content")
        if isinstance(content, list) and all(
            isinstance(part, dict) and part.get("type") == "text" for part in content
        ):
            content = coerce_openai_message_content_to_text(content)
        if (
            role not in ("system", "developer", "user", "assistant")
            or not isinstance(content, str)
            or set(value) != {"role", "content"}
        ):
            raise ValidationError(
                "This model accepts plain text only. Remove tools, attachments, and unsupported message fields, then retry."
            )
        lines.extend((f"{role.title()}: {content}", ""))
    lines.append("Assistant:")
    result: JSONDict = {
        "model": effective_payload.get("model"),
        "prompt": "\n".join(lines),
    }
    completion_fields = (
        COMPLETIONS_CREATE_FIELDS - {"prompt", "echo", "suffix", "best_of", "logprobs"}
    ) | frozenset(OUTPUT_TOKEN_CAP_FIELDS)
    unsupported = sorted(set(effective_payload) - completion_fields - {"model", "messages"})
    if unsupported:
        raise ValidationError(
            "This model accepts plain text generation only. Remove unsupported request options, then retry.",
            details={"unsupported_fields": unsupported},
        )
    for field_name in completion_fields:
        if field_name in effective_payload:
            result[field_name] = effective_payload[field_name]
    output_cap = resolve_output_token_cap(effective_payload)
    if output_cap is not None:
        for field_name in OUTPUT_TOKEN_CAP_FIELDS:
            result.pop(field_name, None)
        result["max_tokens"] = output_cap
    return result


def has_explicit_chat_template(payload: JSONDict, parameters: JSONDict) -> bool:
    customization = resolve_openai_upstream_request_customization(parameters)
    return any(
        source.get(name) is not None
        for source in (payload, parameters, customization.custom_fields)
        for name in ("chat_template", "chat_template_kwargs")
        if name not in customization.excluded_fields
    )


def prepare_completion_chat_request(
    request_payload: JSONDict, model_context: ModelContext
) -> tuple[JSONDict, ModelContext]:
    request, parameters = prepare_openai_request_for_chat_template_role_policy(
        request_json=request_payload, model_parameters=model_context.parameters
    )
    output_cap = resolve_output_token_cap(request)
    if output_cap is not None:
        for field_name in OUTPUT_TOKEN_CAP_FIELDS:
            request.pop(field_name, None)
        request["max_completion_tokens"] = output_cap
    customization = resolve_openai_upstream_request_customization(parameters)
    body = shape_openai_upstream_request_body(
        operation=OpenAIRequestBodyOperation.CHAT_COMPLETIONS_CREATE,
        source_model_id=model_context.source_model_id,
        request_json=request,
        model_parameters=parameters,
    )
    contract = contract_for_openai_request_body_operation(
        OpenAIRequestBodyOperation.CHAT_COMPLETIONS_CREATE
    )
    extensions = {
        name: value for name, value in body.payload.items() if name not in contract.official_fields
    }
    projected = project_chat_payload_to_completion(
        {name: value for name, value in body.payload.items() if name not in extensions}
    )
    if set(projected) & customization.excluded_fields:
        raise ValidationError(
            "Completion adaptation requires an excluded request field. Review the model's excluded request fields before retrying."
        )
    projected.update({name: request[name] for name in body.dropped_request_fields})
    projected.update(extensions)
    retained_parameters = {name: parameters[name] for name in body.dropped_model_parameters}
    if extensions:
        retained_parameters[SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER] = copy_json_dict(
            extensions
        )
    return projected, replace(model_context, parameters=retained_parameters)
