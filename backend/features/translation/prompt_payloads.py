"""SoAI - Translation model request construction [backend/features/translation/prompt_payloads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.models.provider_backing import is_provider_backed_model
from core.openai.internal_retry_prompt import build_internal_retry_user_message
from core.openai.output_token_cap import CANONICAL_OUTPUT_TOKEN_CAP_FIELD
from core.openai.reasoning_effort_sanitization import read_supported_reasoning_levels
from core.openai.upstream_request_customization import resolve_openai_upstream_request_customization
from core.prompts.system_prompts import get_text_prompt_v1
from core.serialization.json import serialize_json_compact_stable_strict
from core.translation.contracts import TranslationItem, TranslationRequest
from core.translation.manifest import TranslationBatch, TranslationManifest
from core.translation.segments import TranslationSegment
from core.types.json import JSONDict, JSONValue

__all__ = (
    "TRANSLATION_PROMPT_ID",
    "build_translation_messages",
    "build_translation_output_format",
    "build_translation_payload",
    "build_translation_prompt",
    "translation_reasoning_controls",
    "validate_translation_settings",
)


TRANSLATION_PROMPT_ID = "translation.text.v1"


def build_translation_prompt() -> str:
    return get_text_prompt_v1(TRANSLATION_PROMPT_ID)


def _tokenized_item_text(
    item: TranslationItem,
    segments: tuple[TranslationSegment, ...],
    *,
    requested_only: bool,
) -> str:
    requested = tuple(segment for segment in segments if segment.item_id == item.id)
    parts: list[str] = []
    cursor = requested[0].span.start if requested_only and requested else 0
    for segment in requested:
        parts.extend((item.text[cursor : segment.span.start], segment.text))
        cursor = segment.span.end
    if not requested_only:
        parts.append(item.text[cursor:])
    return "".join(parts)


def build_translation_messages(
    request: TranslationRequest,
    segments: tuple[TranslationSegment, ...],
    *,
    prompt: str,
    token_prefix: str,
    formatting_retry: bool,
) -> list[JSONValue]:
    source: JSONDict = {
        "source_language": request.source_language,
        "target_language": request.target_language,
        "protected_token_prefix": token_prefix,
        "source_items": [
            {
                "id": item.id,
                "text": _tokenized_item_text(item, segments, requested_only=formatting_retry),
            }
            for item in request.items
            if not formatting_retry or any(segment.item_id == item.id for segment in segments)
        ],
        "segments": [
            {
                "id": segment.id,
                "item_id": segment.item_id,
                "protection": [
                    {"token": entry.token, "source": entry.source, "type": entry.type}
                    for entry in segment.protection
                ],
                "text": segment.text,
            }
            for segment in segments
        ],
    }
    if request.register is not None:
        source["register"] = request.register
    if request.context is not None:
        source["context"] = request.context
    if request.glossary:
        source["glossary"] = [
            {"source": entry.source, "target": entry.target} for entry in request.glossary
        ]
    messages: list[JSONValue] = [
        {"role": "system", "content": prompt},
        {
            "role": "user",
            "content": serialize_json_compact_stable_strict(source, ensure_ascii=False),
        },
    ]
    if formatting_retry:
        messages.append(
            build_internal_retry_user_message(
                'Return the complete visible JSON object {"segments":[{"id":"...","text":"..."}]} with each original ID in order.'
            )
        )
    return messages


def build_translation_output_format() -> JSONDict:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "translation_segments",
            "strict": True,
            "schema": {
                "type": "object",
                "additionalProperties": False,
                "required": ["segments"],
                "properties": {
                    "segments": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["id", "text"],
                            "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                        },
                    }
                },
            },
        },
    }


_CONTROLLED_FIELDS = frozenset(
    {
        "model",
        "messages",
        "input",
        "instructions",
        "tools",
        "tool_choice",
        "parallel_tool_calls",
        "n",
        "stop",
        "stream",
        "timeout",
        "stream_options",
        "response_format",
        "text",
        "json_schema",
        "max_completion_tokens",
        "max_tokens",
        "max_output_tokens",
        "reasoning_effort",
        "reasoning",
        "chat_template_kwargs",
        "previous_response_id",
        "truncation",
        "prompt",
        "suffix",
        "soai_chat_template_max_role",
        "continue_final_message",
    }
)
_CONFLICTING_PARAMETERS = frozenset(
    {
        "tools",
        "tool_choice",
        "parallel_tool_calls",
        "stop",
        "response_format",
        "json_schema",
        "grammar",
        "grammar_lazy",
        "reasoning",
        "previous_response_id",
        "truncation",
        "continue_final_message",
    }
)


def validate_translation_settings(parameters: JSONDict) -> None:
    template = parameters.get("chat_template_kwargs")
    if (
        isinstance(template, dict)
        and isinstance(template.get("enable_thinking"), bool)
        and parameters.get("reasoning_effort") is not None
    ):
        raise ValidationError(
            "Saved reasoning controls conflict. Keep one supported reasoning control for this model."
        )
    customization = resolve_openai_upstream_request_customization(parameters)
    if _CONTROLLED_FIELDS.intersection(
        customization.custom_fields
    ) or _CONTROLLED_FIELDS.intersection(customization.excluded_fields):
        raise ValidationError(
            "Saved request customization conflicts with translation. Remove overrides for the translation request fields."
        )
    if any(parameters.get(key) not in (None, False, [], {}) for key in _CONFLICTING_PARAMETERS):
        raise ValidationError(
            "Saved model settings conflict with translation. Clear tools, stop sequences, or output format."
        )
    choices = parameters.get("n")
    if choices is not None and (isinstance(choices, bool) or choices != 1):
        raise ValidationError("Translation requires a model configured to return one choice.")


def translation_reasoning_controls(
    model: JSONDict, parameters: JSONDict
) -> tuple[str | None, str | None, bool]:
    template = parameters.get("chat_template_kwargs")
    native = isinstance(template, dict) and isinstance(template.get("enable_thinking"), bool)
    if native:
        return (None, None, True)
    levels = read_supported_reasoning_levels(model)
    if levels is None:
        effort = None if is_provider_backed_model(model) else "none"
        return (effort, effort, False)
    enabled = next(
        (
            level
            for level in ("minimal", "low", "medium", "high", "xhigh", "max")
            if level in levels
        ),
        None,
    )
    return ("none" if "none" in levels else None, enabled, False)


def build_translation_payload(
    manifest: TranslationManifest,
    batch: TranslationBatch,
    *,
    repair: bool,
    omit_reasoning_effort: bool = False,
) -> JSONDict:
    payload: JSONDict = {
        "model": manifest.binding.source_model_id,
        "messages": build_translation_messages(
            manifest.request,
            batch.segments,
            prompt=manifest.prompt,
            token_prefix=manifest.token_prefix,
            formatting_retry=repair,
        ),
        "stream": True,
        "stream_options": {"include_usage": True},
        CANONICAL_OUTPUT_TOKEN_CAP_FIELD: batch.output_tokens,
    }
    if manifest.request.timeout_seconds is not None:
        payload["timeout"] = manifest.request.timeout_seconds
    if manifest.structured_output:
        payload["response_format"] = build_translation_output_format()
    if manifest.native_thinking_toggle:
        payload["chat_template_kwargs"] = {
            **(manifest.template_parameters or {}),
            "enable_thinking": repair,
        }
    elif not omit_reasoning_effort:
        effort = manifest.reasoning_on if repair else manifest.reasoning_off
        if effort is not None:
            payload["reasoning_effort"] = effort
    return payload
