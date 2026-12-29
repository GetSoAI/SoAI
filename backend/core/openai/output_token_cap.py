"""SoAI - Output token cap field family resolution and canonicalization [backend/core/openai/output_token_cap.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import SoAIError, StateError
from core.models.model_context import ModelContext
from core.openai.endpoint_request_contracts import is_chat_completions_request_payload
from core.openai.provider_error_explanations import (
    UpstreamFailureType,
    resolve_upstream_failure_type,
    resolve_upstream_rejected_parameter,
)
from core.openai.provider_transport import has_upstream_provider_marker
from core.openai.upstream_request_customization import (
    SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER,
    resolve_openai_upstream_request_customization,
)
from core.validation.integers import is_non_negative_strict_int

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "CANONICAL_OUTPUT_TOKEN_CAP_FIELD",
    "CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS",
    "OUTPUT_TOKEN_CAP_ALIAS_FIELDS",
    "OUTPUT_TOKEN_CAP_FIELDS",
    "canonicalize_model_settings_output_token_cap",
    "constrain_output_token_cap",
    "prepare_chat_with_output_token_cap",
    "resolve_alternate_output_token_cap_field",
    "resolve_output_token_cap",
    "resolve_rejected_output_token_cap_field",
    "with_output_token_cap_field",
)

CANONICAL_OUTPUT_TOKEN_CAP_FIELD = "max_completion_tokens"
OUTPUT_TOKEN_CAP_ALIAS_FIELDS: tuple[str, ...] = ("max_output_tokens", "max_tokens")
OUTPUT_TOKEN_CAP_FIELDS: tuple[str, ...] = (
    "max_output_tokens",
    "max_completion_tokens",
    "max_tokens",
)
CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS: tuple[str, ...] = ("max_completion_tokens", "max_tokens")
_PARAMETERS_FIELD = "parameters"


def _collect_output_token_caps(
    payload: Mapping[str, JSONValue],
    field_names: tuple[str, ...],
) -> list[int]:
    caps: list[int] = []
    for field_name in field_names:
        value = payload.get(field_name)
        if is_non_negative_strict_int(value):
            caps.append(value)
    return caps


def resolve_output_token_cap(payload: Mapping[str, JSONValue]) -> int | None:
    caps = _collect_output_token_caps(payload, OUTPUT_TOKEN_CAP_FIELDS)
    if not caps:
        return None
    return min(caps)


def constrain_output_token_cap(payload: JSONDict, maximum: int) -> JSONDict:
    constrained = {
        field: maximum
        for field in OUTPUT_TOKEN_CAP_FIELDS
        if is_non_negative_strict_int(value := payload.get(field)) and value > maximum
    }
    return {**payload, **constrained} if constrained else payload


def prepare_chat_with_output_token_cap(
    payload: JSONDict,
    model_context: ModelContext,
    maximum: int | None,
) -> tuple[JSONDict, ModelContext]:
    if maximum is None:
        return payload, model_context
    parameters = constrain_output_token_cap(model_context.parameters, maximum)
    custom_fields = parameters.get(SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER)
    if isinstance(custom_fields, dict):
        parameters[SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER] = constrain_output_token_cap(
            custom_fields, maximum
        )
    return constrain_output_token_cap(payload, maximum), replace(
        model_context, parameters=parameters
    )


def _has_output_token_cap_field(payload: Mapping[str, JSONValue]) -> bool:
    return any(field_name in payload for field_name in OUTPUT_TOKEN_CAP_FIELDS)


def _without_output_token_cap_fields(
    payload: Mapping[str, JSONValue],
    field_names: tuple[str, ...],
) -> JSONDict:
    return {key: value for key, value in payload.items() if key not in field_names}


def _resolve_canonical_cap_value(
    *,
    model_settings: Mapping[str, JSONValue],
    parameters: Mapping[str, JSONValue] | None,
) -> JSONValue:
    if parameters is not None and CANONICAL_OUTPUT_TOKEN_CAP_FIELD in parameters:
        return parameters[CANONICAL_OUTPUT_TOKEN_CAP_FIELD]
    if CANONICAL_OUTPUT_TOKEN_CAP_FIELD in model_settings:
        return model_settings[CANONICAL_OUTPUT_TOKEN_CAP_FIELD]
    alias_caps = _collect_output_token_caps(model_settings, OUTPUT_TOKEN_CAP_ALIAS_FIELDS)
    if parameters is not None:
        alias_caps.extend(_collect_output_token_caps(parameters, OUTPUT_TOKEN_CAP_ALIAS_FIELDS))
    if not alias_caps:
        return None
    return min(alias_caps)


def canonicalize_model_settings_output_token_cap(model_settings: JSONDict) -> JSONDict:
    parameters_value = model_settings.get(_PARAMETERS_FIELD)
    parameters = parameters_value if isinstance(parameters_value, dict) else None
    parameters_carry_cap = parameters is not None and _has_output_token_cap_field(parameters)
    if not _has_output_token_cap_field(model_settings) and not parameters_carry_cap:
        return model_settings
    canonical_cap = _resolve_canonical_cap_value(
        model_settings=model_settings,
        parameters=parameters,
    )
    canonicalized = _without_output_token_cap_fields(model_settings, OUTPUT_TOKEN_CAP_FIELDS)
    if parameters is None:
        canonicalized[CANONICAL_OUTPUT_TOKEN_CAP_FIELD] = canonical_cap
        return canonicalized
    canonicalized_parameters = _without_output_token_cap_fields(
        parameters,
        OUTPUT_TOKEN_CAP_FIELDS,
    )
    canonicalized_parameters[CANONICAL_OUTPUT_TOKEN_CAP_FIELD] = canonical_cap
    canonicalized[_PARAMETERS_FIELD] = canonicalized_parameters
    return canonicalized


def resolve_rejected_output_token_cap_field(exception: Exception) -> str | None:
    if not isinstance(exception, SoAIError) or not has_upstream_provider_marker(exception):
        return None
    details = exception.details or {}
    if resolve_upstream_failure_type(details) is not UpstreamFailureType.INVALID_PARAMETER:
        return None
    rejected_parameter = resolve_upstream_rejected_parameter(details)
    if rejected_parameter not in CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS:
        return None
    return rejected_parameter


def resolve_alternate_output_token_cap_field(field_name: str) -> str:
    alternate_fields = tuple(
        candidate
        for candidate in CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS
        if candidate != field_name
    )
    if len(alternate_fields) != 1:
        raise StateError(f"Unsupported output token cap field: {field_name!r}.")
    return alternate_fields[0]


def with_output_token_cap_field(
    request_payload: Mapping[str, JSONValue],
    parameters: Mapping[str, JSONValue],
    field_name: str,
) -> tuple[JSONDict, JSONDict] | None:
    if field_name not in CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS:
        raise StateError(f"Unsupported output token cap field: {field_name!r}.")
    if not is_chat_completions_request_payload(request_payload):
        return None
    customization = resolve_openai_upstream_request_customization(dict(parameters))
    if any(
        field in customization.excluded_fields for field in CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS
    ):
        return None
    custom_caps = {
        field: customization.custom_fields[field]
        for field in CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS
        if field in customization.custom_fields
    }
    if any(not is_non_negative_strict_int(value) for value in custom_caps.values()):
        return None
    caps = _collect_output_token_caps(
        {
            **{
                field: (
                    value
                    if (value := request_payload.get(field)) is not None
                    else parameters.get(field)
                )
                for field in CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS
            },
            **custom_caps,
        },
        CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS,
    )
    if not caps:
        return None
    rewritten_payload = _without_output_token_cap_fields(
        request_payload,
        CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS,
    )
    rewritten_payload[field_name] = min(caps)
    rewritten_parameters = _without_output_token_cap_fields(
        parameters,
        CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS,
    )
    if custom_caps:
        rewritten_parameters[SOAI_OPENAI_CUSTOM_REQUEST_FIELDS_PARAMETER] = (
            _without_output_token_cap_fields(
                customization.custom_fields, CHAT_COMPLETIONS_OUTPUT_TOKEN_CAP_FIELDS
            )
        )
    return (rewritten_payload, rewritten_parameters)
