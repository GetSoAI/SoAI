"""SoAI - Shared text translation request contracts [backend/core/translation/contracts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.types.json import JSONDict, JSONValue
from core.types.json_value import require_json_dict
from core.validation.strict_numbers import require_finite_float_strict, require_int_in_range_strict
from core.validation.strings import require_bounded_trimmed_text

__all__ = (
    "MIN_BATCH_OUTPUT_TOKENS",
    "MAX_BATCH_OUTPUT_TOKENS",
    "MAX_BATCH_SEGMENTS",
    "MAX_BATCH_SOURCE_TOKENS",
    "MAX_CONTEXT_BYTES",
    "MAX_GLOSSARY_BYTES",
    "MAX_GLOSSARY_ENTRIES",
    "MAX_ITEMS",
    "MAX_LABEL_CHARACTERS",
    "MAX_PROTECTED_SPANS",
    "MAX_RAW_RESPONSE_BYTES",
    "MAX_REQUEST_BYTES",
    "MAX_RESULT_BYTES",
    "MAX_RESULT_STORAGE_BYTES",
    "MAX_SEGMENTS",
    "MAX_SOURCE_BYTES",
    "MAX_VISIBLE_RESPONSE_BYTES",
    "TRANSLATION_CAPABILITY",
    "TRANSLATION_TTL_MS",
    "TranslationGlossaryEntry",
    "TranslationItem",
    "TranslationRequest",
    "TranslationSpan",
    "decode_translation_request",
    "encode_translation_request",
    "translation_limits",
    "utf8_size",
)


MIN_BATCH_OUTPUT_TOKENS = 256
MAX_BATCH_OUTPUT_TOKENS = 2048
MAX_ITEMS = 16
TRANSLATION_CAPABILITY = "text_translation"

MAX_SOURCE_BYTES = 256 * 1024
MAX_SEGMENTS = 256
MAX_PROTECTED_SPANS = 1024
MAX_GLOSSARY_ENTRIES = 64
MAX_CONTEXT_BYTES = 4 * 1024
MAX_GLOSSARY_BYTES = 8 * 1024
MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_RESULT_BYTES = 2 * 1024 * 1024
MAX_RESULT_STORAGE_BYTES = MAX_RESULT_BYTES * 3
MAX_RAW_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_VISIBLE_RESPONSE_BYTES = 64 * 1024
MAX_LABEL_CHARACTERS = 80
MAX_BATCH_SEGMENTS = 8
MAX_BATCH_SOURCE_TOKENS = 512
TRANSLATION_TTL_MS = 3_600_000


@dataclass(frozen=True, slots=True, order=True)
class TranslationSpan:
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class TranslationItem:
    id: str
    text: str
    protected_literals: tuple[str, ...]
    protected_spans: tuple[TranslationSpan, ...]


@dataclass(frozen=True, slots=True)
class TranslationGlossaryEntry:
    source: str
    target: str


@dataclass(frozen=True, slots=True)
class TranslationRequest:
    model: str
    source_language: str
    target_language: str
    items: tuple[TranslationItem, ...]
    register: str | None
    context: str | None
    glossary: tuple[TranslationGlossaryEntry, ...]
    timeout_seconds: float | None


def utf8_size(text: str, *, field: str) -> int:
    try:
        return len(text.encode("utf-8", errors="strict"))
    except UnicodeEncodeError as exception:
        raise ValidationError(f"{field} must be valid UTF-8.") from exception


def _bounded_text(
    value: JSONValue,
    field: str,
    maximum: int,
    *,
    exact: bool = False,
    allow_blank: bool = False,
) -> str:
    result = require_bounded_trimmed_text(
        value,
        type_message=f"{field} must be text.",
        empty_message=f"{field} must be nonempty.",
        nul_message=f"{field} cannot contain NUL characters.",
        max_length=maximum,
        max_length_message=f"{field} exceeds its size limit.",
        preserve_whitespace=exact,
        allow_blank=allow_blank,
    )
    utf8_size(result, field=field)
    return result


def _bounded_array(
    value: JSONValue, field: str, *, maximum: int, minimum: int = 0
) -> list[JSONValue]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValidationError(f"{field} requires an array with {minimum} to {maximum} entries.")
    return value


def _decode_span(value: JSONValue, text_length: int) -> TranslationSpan:
    span = require_json_dict(value, label="protected span")
    if set(span) != {"start", "end"}:
        raise ValidationError("A protected span requires start and end offsets.")
    start = require_int_in_range_strict(
        span["start"],
        minimum=0,
        maximum=text_length - 1,
        error_message="Protected span start is outside the source text.",
    )
    end = require_int_in_range_strict(
        span["end"],
        minimum=start + 1,
        maximum=text_length,
        error_message="Protected span end must follow its start within the source text.",
    )
    return TranslationSpan(start, end)


def _decode_item(value: JSONValue) -> TranslationItem:
    item = require_json_dict(value, label="translation item")
    if set(item) - {"id", "text", "protected_literals", "protected_spans"}:
        raise ValidationError("A translation item contains unsupported fields.")
    text = _bounded_text(
        item.get("text"), "Item text", MAX_SOURCE_BYTES, exact=True, allow_blank=True
    )
    literals = _bounded_array(
        item.get("protected_literals", []), "Protected literals", maximum=MAX_PROTECTED_SPANS
    )
    spans = _bounded_array(
        item.get("protected_spans", []), "Protected spans", maximum=MAX_PROTECTED_SPANS
    )
    return TranslationItem(
        _bounded_text(item.get("id"), "Item ID", MAX_LABEL_CHARACTERS, exact=True),
        text,
        tuple(
            _bounded_text(literal, "Protected literal", MAX_SOURCE_BYTES, exact=True)
            for literal in literals
        ),
        tuple(_decode_span(span, len(text)) for span in spans),
    )


def _decode_glossary(value: JSONValue) -> tuple[TranslationGlossaryEntry, ...]:
    mappings: dict[str, str] = {}
    for raw_entry in _bounded_array(value, "Glossary", maximum=MAX_GLOSSARY_ENTRIES):
        entry = require_json_dict(raw_entry, label="glossary entry")
        if set(entry) != {"source", "target"}:
            raise ValidationError("A glossary entry requires source and target text.")
        source = _bounded_text(entry["source"], "Glossary source", MAX_GLOSSARY_BYTES, exact=True)
        target = _bounded_text(entry["target"], "Glossary target", MAX_GLOSSARY_BYTES, exact=True)
        if source in mappings and mappings[source] != target:
            raise ValidationError("Glossary entries disagree on the translation of a source term.")
        mappings[source] = target
    if (
        sum(utf8_size(source + target, field="Glossary") for source, target in mappings.items())
        > MAX_GLOSSARY_BYTES
    ):
        raise ValidationError("The combined glossary exceeds its UTF-8 size limit.")
    return tuple(TranslationGlossaryEntry(source, target) for source, target in mappings.items())


def decode_translation_request(value: JSONDict) -> TranslationRequest:
    if value.get("type") != "text" or set(value) - {
        "type",
        "model",
        "source_language",
        "target_language",
        "items",
        "register",
        "context",
        "glossary",
        "timeout_seconds",
    }:
        raise ValidationError("A text translation request contains an unsupported type or field.")
    target = _bounded_text(value.get("target_language"), "Target language", MAX_LABEL_CHARACTERS)
    if target.casefold() == "auto":
        raise ValidationError("Choose an explicit target language.")
    items = tuple(
        _decode_item(item)
        for item in _bounded_array(
            value.get("items"), "Translation items", minimum=1, maximum=MAX_ITEMS
        )
    )
    if len({item.id for item in items}) != len(items):
        raise ValidationError("Translation item IDs must be unique.")
    if sum(utf8_size(item.text, field="Item text") for item in items) > MAX_SOURCE_BYTES:
        raise ValidationError("The combined source text exceeds its UTF-8 size limit.")
    if (
        sum(len(item.protected_literals) + len(item.protected_spans) for item in items)
        > MAX_PROTECTED_SPANS
    ):
        raise ValidationError("The combined protected literal and span count exceeds its limit.")
    timeout = None
    if "timeout_seconds" in value:
        timeout = require_finite_float_strict(
            value["timeout_seconds"],
            error_message="Translation timeout must be a positive finite number.",
        )
        if timeout <= 0:
            raise ValidationError("Translation timeout must be a positive finite number.")
    context = (
        _bounded_text(value["context"], "Context", MAX_CONTEXT_BYTES, exact=True, allow_blank=True)
        if "context" in value
        else None
    )
    if context is not None and utf8_size(context, field="Context") > MAX_CONTEXT_BYTES:
        raise ValidationError("Context exceeds its UTF-8 size limit.")
    return TranslationRequest(
        model=_bounded_text(value.get("model"), "Translation model", 1024),
        source_language=_bounded_text(
            value.get("source_language", "auto"), "Source language", MAX_LABEL_CHARACTERS
        ),
        target_language=target,
        items=items,
        register=(
            _bounded_text(value["register"], "Register", MAX_LABEL_CHARACTERS)
            if "register" in value
            else None
        ),
        context=context,
        glossary=_decode_glossary(value.get("glossary", [])),
        timeout_seconds=timeout,
    )


def encode_translation_request(request: TranslationRequest) -> JSONDict:
    encoded: JSONDict = {
        "type": "text",
        "model": request.model,
        "source_language": request.source_language,
        "target_language": request.target_language,
        "items": [
            {
                "id": item.id,
                "text": item.text,
                "protected_literals": list(item.protected_literals),
                "protected_spans": [
                    {"start": span.start, "end": span.end} for span in item.protected_spans
                ],
            }
            for item in request.items
        ],
        "glossary": [
            {"source": entry.source, "target": entry.target} for entry in request.glossary
        ],
    }
    if request.register is not None:
        encoded["register"] = request.register
    if request.context is not None:
        encoded["context"] = request.context
    if request.timeout_seconds is not None:
        encoded["timeout_seconds"] = request.timeout_seconds
    return encoded


def translation_limits() -> JSONDict:
    return {
        "items": MAX_ITEMS,
        "source_bytes": MAX_SOURCE_BYTES,
        "segments": MAX_SEGMENTS,
        "protected_spans": MAX_PROTECTED_SPANS,
        "glossary_entries": MAX_GLOSSARY_ENTRIES,
        "context_bytes": MAX_CONTEXT_BYTES,
        "glossary_bytes": MAX_GLOSSARY_BYTES,
        "request_bytes": MAX_REQUEST_BYTES,
        "result_bytes": MAX_RESULT_BYTES,
        "visible_response_bytes": MAX_VISIBLE_RESPONSE_BYTES,
        "label_characters": MAX_LABEL_CHARACTERS,
        "batch_segments": MAX_BATCH_SEGMENTS,
        "batch_source_tokens": MAX_BATCH_SOURCE_TOKENS,
        "retention_ms": TRANSLATION_TTL_MS,
    }
