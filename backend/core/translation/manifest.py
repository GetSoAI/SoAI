"""SoAI - Accepted translation manifests and model binding [backend/core/translation/manifest.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.translation.checkpoint import TRANSLATION_RECORD_VERSION
from core.translation.contracts import (
    MAX_BATCH_OUTPUT_TOKENS,
    MAX_BATCH_SEGMENTS,
    MAX_PROTECTED_SPANS,
    MAX_SEGMENTS,
    MIN_BATCH_OUTPUT_TOKENS,
    TranslationRequest,
    TranslationSpan,
    decode_translation_request,
    encode_translation_request,
)
from core.translation.segments import TranslationProtection, TranslationSegment
from core.types.json import JSONDict, JSONValue
from core.types.json_value import require_json_dict, require_json_dict_list
from core.validation.strict_numbers import require_int_in_range_strict
from core.validation.strings import require_canonical_trimmed_json_text

__all__ = (
    "TranslationBatch",
    "TranslationBinding",
    "TranslationManifest",
    "translation_fingerprint",
)


@dataclass(frozen=True, slots=True)
class TranslationBinding:
    universal_id: str
    source_model_id: str
    plugin: str
    provider_id: str | None
    model_fingerprint: str
    parameter_fingerprint: str
    virtual_model_name: str | None = None

    def to_dict(self) -> JSONDict:
        return {
            "universal_id": self.universal_id,
            "source_model_id": self.source_model_id,
            "plugin": self.plugin,
            "provider_id": self.provider_id,
            "model_fingerprint": self.model_fingerprint,
            "parameter_fingerprint": self.parameter_fingerprint,
            "virtual_model_name": self.virtual_model_name,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> TranslationBinding:
        record = _require_fields(
            value,
            "translation model binding",
            {
                "universal_id",
                "source_model_id",
                "plugin",
                "provider_id",
                "model_fingerprint",
                "parameter_fingerprint",
                "virtual_model_name",
            },
        )
        provider = record["provider_id"]
        return cls(
            _label(record["universal_id"]),
            _label(record["source_model_id"]),
            _label(record["plugin"]),
            _label(provider) if provider is not None else None,
            _label(record["model_fingerprint"]),
            _label(record["parameter_fingerprint"]),
            (
                _label(record["virtual_model_name"])
                if record["virtual_model_name"] is not None
                else None
            ),
        )


@dataclass(frozen=True, slots=True)
class TranslationBatch:
    segments: tuple[TranslationSegment, ...]
    output_tokens: int
    prompt_tokens: int
    retry_prompt_tokens: int | None

    def to_dict(self) -> JSONDict:
        return {
            "segments": [segment.to_dict() for segment in self.segments],
            "output_tokens": self.output_tokens,
            "prompt_tokens": self.prompt_tokens,
            "retry_prompt_tokens": self.retry_prompt_tokens,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> TranslationBatch:
        record = _require_fields(
            value,
            "translation batch",
            {"segments", "output_tokens", "prompt_tokens", "retry_prompt_tokens"},
        )
        segments = require_json_dict_list(record["segments"], label="translation batch segments")
        if not 1 <= len(segments) <= MAX_BATCH_SEGMENTS:
            raise ValidationError("Translation batch has an invalid segment count.")
        retry_count = record["retry_prompt_tokens"]
        return cls(
            tuple(_decode_segment(segment) for segment in segments),
            _integer(record["output_tokens"], MIN_BATCH_OUTPUT_TOKENS, MAX_BATCH_OUTPUT_TOKENS),
            _integer(record["prompt_tokens"], 1, 2_147_483_647),
            _integer(retry_count, 1, 2_147_483_647) if retry_count is not None else None,
        )


@dataclass(frozen=True, slots=True)
class TranslationManifest:
    request: TranslationRequest
    binding: TranslationBinding
    token_prefix: str
    prompt: str
    batches: tuple[TranslationBatch, ...]
    reasoning_off: str | None
    reasoning_on: str | None
    native_thinking_toggle: bool
    structured_output: bool
    template_parameters: JSONDict | None = None

    def to_dict(self) -> JSONDict:
        return {
            "contract_version": TRANSLATION_RECORD_VERSION,
            "request": encode_translation_request(self.request),
            "binding": self.binding.to_dict(),
            "token_prefix": self.token_prefix,
            "prompt": self.prompt,
            "batches": [batch.to_dict() for batch in self.batches],
            "reasoning_off": self.reasoning_off,
            "reasoning_on": self.reasoning_on,
            "native_thinking_toggle": self.native_thinking_toggle,
            "structured_output": self.structured_output,
            "template_parameters": self.template_parameters,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> TranslationManifest:
        record = _require_fields(
            value,
            "translation manifest",
            {
                "contract_version",
                "request",
                "binding",
                "token_prefix",
                "prompt",
                "batches",
                "reasoning_off",
                "reasoning_on",
                "native_thinking_toggle",
                "structured_output",
                "template_parameters",
            },
        )
        _integer(record["contract_version"], TRANSLATION_RECORD_VERSION, TRANSLATION_RECORD_VERSION)
        raw_batches = require_json_dict_list(record["batches"], label="translation batches")
        if len(raw_batches) > MAX_SEGMENTS:
            raise ValidationError("Translation manifest has too many batches.")
        request = decode_translation_request(
            require_json_dict(record["request"], label="translation request")
        )
        batches = tuple(TranslationBatch.from_dict(batch) for batch in raw_batches)
        token_prefix = _label(record["token_prefix"])
        _validate_segment_order(request, batches, token_prefix)
        reasoning_off = record["reasoning_off"]
        reasoning_on = record["reasoning_on"]
        native_toggle = record["native_thinking_toggle"]
        structured = record["structured_output"]
        if not isinstance(native_toggle, bool) or not isinstance(structured, bool):
            raise ValidationError("Translation manifest has invalid capability flags.")
        return cls(
            request,
            TranslationBinding.from_dict(record["binding"]),
            token_prefix,
            _label(record["prompt"]),
            batches,
            _label(reasoning_off) if reasoning_off is not None else None,
            _label(reasoning_on) if reasoning_on is not None else None,
            native_toggle,
            structured,
            (
                require_json_dict(
                    record["template_parameters"], label="translation template parameters"
                )
                if record["template_parameters"] is not None
                else None
            ),
        )


def translation_fingerprint(value: JSONValue) -> str:
    return hashlib.sha256(serialize_json_compact_stable_strict(value).encode("utf-8")).hexdigest()


def _require_fields(value: JSONValue, label: str, fields: set[str]) -> JSONDict:
    record = require_json_dict(value, label=label)
    if set(record) != fields:
        raise ValidationError(f"Invalid fields in {label}.")
    return record


def _label(value: JSONValue) -> str:
    return require_canonical_trimmed_json_text(
        value, error_message="Invalid translation record label."
    )


def _integer(value: JSONValue, minimum: int, maximum: int) -> int:
    return require_int_in_range_strict(
        value, minimum=minimum, maximum=maximum, error_message="Invalid translation record counter."
    )


def _decode_segment(value: JSONValue) -> TranslationSegment:
    record = _require_fields(
        value, "translation segment", {"id", "item_id", "start", "end", "text", "protection"}
    )
    start = _integer(record["start"], 0, 256 * 1024)
    end = _integer(record["end"], start + 1, 256 * 1024)
    text = record["text"]
    item_id = record["item_id"]
    if not isinstance(text, str) or not isinstance(item_id, str):
        raise ValidationError("Invalid translation segment text or item identity.")
    protection = require_json_dict_list(record["protection"], label="translation protection")
    if len(protection) > MAX_PROTECTED_SPANS:
        raise ValidationError("Translation segment has too many protection records.")
    protected: list[TranslationProtection] = []
    for entry in protection:
        if set(entry) != {"token", "source", "type"} or not isinstance(entry["source"], str):
            raise ValidationError("Invalid translation segment protection.")
        protection_type = entry["type"]
        if protection_type not in ("fixed", "number"):
            raise ValidationError("Invalid translation protection type.")
        protected.append(
            TranslationProtection(
                _label(entry["token"]),
                entry["source"],
                "number" if protection_type == "number" else "fixed",
            )
        )
    return TranslationSegment(
        _label(record["id"]), item_id, TranslationSpan(start, end), text, tuple(protected)
    )


def _validate_segment_order(
    request: TranslationRequest, batches: tuple[TranslationBatch, ...], token_prefix: str
) -> None:
    item_order = {item.id: index for index, item in enumerate(request.items)}
    last_item = -1
    last_end = 0
    count = 0
    for batch in batches:
        for segment in batch.segments:
            position = item_order.get(segment.item_id)
            if position is None or position < last_item or segment.id != str(count):
                raise ValidationError("Translation manifest segments are out of order.")
            if position != last_item:
                last_end = 0
            if segment.span.start < last_end or segment.span.end > len(
                request.items[position].text
            ):
                raise ValidationError("Translation manifest segments have invalid source coverage.")
            restored = segment.text
            for index, protection in enumerate(segment.protection):
                expected = f"{token_prefix}{count:02x}{index:03x}__"
                if (
                    protection.token != expected
                    or restored.count(expected) != 1
                    or not protection.source
                ):
                    raise ValidationError("Translation manifest protection is inconsistent.")
                restored = restored.replace(expected, protection.source, 1)
            if (
                token_prefix in restored
                or restored != request.items[position].text[segment.span.start : segment.span.end]
            ):
                raise ValidationError("Translation manifest text differs from its accepted source.")
            last_end = segment.span.end
            last_item = position
            count += 1
    if count > MAX_SEGMENTS:
        raise ValidationError("Translation manifest exceeds its segment limit.")
