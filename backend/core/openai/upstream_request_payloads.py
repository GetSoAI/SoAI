"""SoAI - OpenAI upstream request payload shaping [backend/core/openai/upstream_request_payloads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace

from core.errors.exceptions import ValidationError
from core.logging.trace import get_logger
from core.openai.chat_responses_translation import (
    ChatResponsesTranslation,
    translate_effective_chat_body_to_responses,
)
from core.openai.endpoint_request_contracts import (
    OpenAIRequestBodyOperation,
    contract_for_openai_request_body_operation,
)
from core.openai.provider_replay import ProviderReplay
from core.openai.upstream_request_customization import (
    SOAI_INTERNAL_OPENAI_REQUEST_KEYS,
    resolve_openai_upstream_request_customization,
)
from core.types.json import JSONDict
from core.types.json_value import copy_json_value

__all__ = (
    "OpenAIRequestBodyOperation",
    "OpenAIUpstreamRequestBody",
    "build_openai_upstream_request_body_payload",
    "resolve_openai_upstream_custom_request_field_names",
    "shape_openai_upstream_request_body",
)

_LOGGER_NAME = "SoAI.plugin_sdk.contracts.openai_request_payloads"
_DROPPED_KEY_LOG_CAP = 25


@dataclass(frozen=True, slots=True)
class OpenAIUpstreamRequestBody:
    operation: OpenAIRequestBodyOperation
    payload: JSONDict
    excluded_fields: frozenset[str]
    dropped_model_parameters: frozenset[str]
    dropped_request_fields: frozenset[str]

    def translate_chat(
        self,
        request: JSONDict,
        parameters: JSONDict,
        provider_replays: dict[int, ProviderReplay] | None = None,
    ) -> ChatResponsesTranslation | None:
        if (
            request.get("chat_template_kwargs") is not None
            or parameters.get("chat_template_kwargs") is not None
            or any(parameters.get(name) is not None for name in self.dropped_model_parameters)
        ):
            return None
        translation = translate_effective_chat_body_to_responses(
            self.payload,
            provider_replays=provider_replays,
            for_token_count=self.operation == OpenAIRequestBodyOperation.RESPONSES_INPUT_TOKENS,
        )
        if translation is None or self.excluded_fields.intersection(translation.body):
            return None
        return translation

    def report_dropped_fields(self) -> None:
        if not self.dropped_model_parameters and not self.dropped_request_fields:
            return
        logger = get_logger(_LOGGER_NAME)
        ordered_all = sorted(self.dropped_model_parameters | self.dropped_request_fields)
        capped_all = ordered_all[:_DROPPED_KEY_LOG_CAP]
        extra_count = len(ordered_all) - len(capped_all)
        dropped_keys = ", ".join(capped_all) + (f", ... (+{extra_count})" if extra_count else "")
        sources: list[str] = []
        if self.dropped_request_fields:
            sources.append("request_json")
        if self.dropped_model_parameters:
            sources.append("model_parameters")
        logger.warning(
            "Dropped non-contract OpenAI request fields for operation '%s' from %s: %s",
            self.operation.value,
            "+".join(sources),
            dropped_keys,
        )


def shape_openai_upstream_request_body(
    *,
    operation: OpenAIRequestBodyOperation,
    source_model_id: str,
    request_json: JSONDict,
    model_parameters: JSONDict,
) -> OpenAIUpstreamRequestBody:
    count_chat = (
        operation == OpenAIRequestBodyOperation.RESPONSES_INPUT_TOKENS
        and "messages" in request_json
    )
    if count_chat and "input" in request_json:
        raise ValidationError("Token counting requires either Chat messages or Responses input.")
    effective_operation = (
        OpenAIRequestBodyOperation.CHAT_COMPLETIONS_CREATE if count_chat else operation
    )
    contract = contract_for_openai_request_body_operation(effective_operation)
    customization = resolve_openai_upstream_request_customization(model_parameters)
    payload: JSONDict = {"model": source_model_id}
    dropped_from_model_parameters: set[str] = set()
    dropped_from_request_json: set[str] = set()
    for source_name, source in (
        ("model_parameters", model_parameters),
        ("request_json", request_json),
    ):
        for key, value in source.items():
            if key == "model":
                continue
            if key in SOAI_INTERNAL_OPENAI_REQUEST_KEYS:
                continue
            if key in customization.excluded_fields:
                continue
            if key not in contract.official_fields:
                if source_name == "model_parameters":
                    dropped_from_model_parameters.add(key)
                else:
                    dropped_from_request_json.add(key)
                continue
            if value is None:
                continue
            payload[key] = copy_json_value(value)
    for key, value in customization.custom_fields.items():
        payload[key] = copy_json_value(value)
    for key in customization.excluded_fields:
        payload.pop(key, None)
    body = OpenAIUpstreamRequestBody(
        operation=operation,
        payload=payload,
        excluded_fields=customization.excluded_fields,
        dropped_model_parameters=frozenset(dropped_from_model_parameters),
        dropped_request_fields=frozenset(dropped_from_request_json),
    )
    if not count_chat:
        return body
    fields = contract_for_openai_request_body_operation(operation).official_fields
    translation = body.translate_chat(request_json, model_parameters)
    if translation is None or any(
        request_json[name] is not None for name in fields.intersection(body.dropped_request_fields)
    ):
        raise ValidationError("Cannot represent this Chat prompt as Responses input.")
    return replace(
        body,
        payload={name: value for name, value in translation.body.items() if name in fields},
    )


def build_openai_upstream_request_body_payload(
    *,
    operation: OpenAIRequestBodyOperation,
    source_model_id: str,
    request_json: JSONDict,
    model_parameters: JSONDict,
) -> JSONDict:
    body = shape_openai_upstream_request_body(
        operation=operation,
        source_model_id=source_model_id,
        request_json=request_json,
        model_parameters=model_parameters,
    )
    body.report_dropped_fields()
    return body.payload


def resolve_openai_upstream_custom_request_field_names(
    model_parameters: JSONDict,
) -> frozenset[str]:
    customization = resolve_openai_upstream_request_customization(model_parameters)
    return frozenset(customization.custom_fields)
