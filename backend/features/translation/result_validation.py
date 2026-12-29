"""SoAI - Strict translation output and lossless reconstruction [backend/features/translation/result_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re

from core.errors.exceptions import ValidationError
from core.errors.public_projection import project_public_exception
from core.serialization.json_parsing import parse_json_value
from core.translation.contracts import (
    MAX_VISIBLE_RESPONSE_BYTES,
    TranslationGlossaryEntry,
    TranslationSpan,
    utf8_size,
)
from core.translation.request_errors import build_translation_request_error
from core.translation.segments import (
    TranslationBatchResult,
    TranslationSegment,
    ValidatedTranslationSegment,
)
from features.translation.source_protection import (
    has_generated_structure,
    has_unprotected_numbers,
    literal_occurrences,
    prose_after_protected_text,
)

__all__ = ("validate_translation_batch",)


_TOKEN_PATTERN = r"__SOAI_[a-f0-9]{8}_[a-f0-9]{5}__"
_LAYOUT_CONTROL = r"[\x00-\x1f\x7f-\x9f\u2028\u2029]"


def _tokenize_exact_literals(source: TranslationSegment, translated: str) -> str:
    missing: dict[str, list[str]] = {}
    for entry in source.protection:
        if entry.token in translated:
            continue
        if entry.source not in missing:
            missing[entry.source] = []
        missing[entry.source].append(entry.token)
    for literal in sorted(missing, key=len, reverse=True):
        spans: list[TranslationSpan] = []
        start = 0
        for boundary in (
            *(match.span() for match in re.finditer(_TOKEN_PATTERN, translated)),
            (len(translated), len(translated)),
        ):
            spans.extend(literal_occurrences(translated, literal, start, boundary[0]))
            start = boundary[1]
        tokens = missing[literal]
        if len(spans) != len(tokens):
            continue
        for span, token in reversed(tuple(zip(spans, tokens, strict=True))):
            translated = f"{translated[: span.start]}{token}{translated[span.end :]}"
    return translated


def _restore_protected_text(
    source: TranslationSegment,
    translated: str,
    token_prefix: str,
    *,
    glossary: tuple[TranslationGlossaryEntry, ...],
) -> str:
    if translated != translated.strip() or re.search(_LAYOUT_CONTROL, translated):
        raise build_translation_request_error(
            ValidationError("Translated text added unexpected whitespace or layout controls.")
        )
    try:
        utf8_size(translated, field="Translated text")
    except ValidationError as exception:
        raise build_translation_request_error(
            ValidationError("Translated text must be valid UTF-8.")
        ) from exception
    translated = _tokenize_exact_literals(source, translated)
    tokens = tuple(re.finditer(_TOKEN_PATTERN, translated))
    expected = {entry.token: entry for entry in source.protection}
    observed = tuple(match.group(0) for match in tokens)
    if len(observed) != len(expected) or set(observed) != set(expected):
        raise build_translation_request_error(
            ValidationError("Translated text changed protected tokens.")
        )
    fixed = tuple(entry.token for entry in source.protection if entry.type == "fixed")
    if tuple(token for token in observed if expected[token].type == "fixed") != fixed:
        raise build_translation_request_error(
            ValidationError("Translated text reordered fixed tokens.")
        )
    regions: dict[str, int] = {}
    region = 0
    for entry in source.protection:
        regions[entry.token] = region
        if entry.type == "fixed":
            region += 1
    region = 0
    for token in observed:
        if expected[token].type == "fixed":
            region += 1
        elif regions[token] != region:
            raise build_translation_request_error(
                ValidationError("Translated text moved a number across fixed text.")
            )
    if source.protection:
        first = source.protection[0]
        last = source.protection[-1]
        if (
            first.type == "fixed"
            and source.text.startswith(first.token)
            and not translated.startswith(first.token)
        ):
            raise build_translation_request_error(
                ValidationError("Translated text moved a protected opening token.")
            )
        if (
            last.type == "fixed"
            and source.text.endswith(last.token)
            and not translated.endswith(last.token)
        ):
            raise build_translation_request_error(
                ValidationError("Translated text moved a protected closing token.")
            )
    output: list[str] = []
    prose: list[str] = []
    protected_spans: list[TranslationSpan] = []
    output_offset = 0
    start = 0
    preceding = ""
    for match in tokens:
        entry = expected[match.group(0)]
        fragment = prose_after_protected_text(preceding, translated[start : match.start()])
        prose.append(fragment)
        output.extend((fragment, entry.source))
        protected_start = output_offset + len(fragment)
        output_offset = protected_start + len(entry.source)
        protected_spans.append(TranslationSpan(protected_start, output_offset))
        start = match.end()
        preceding = entry.source
    prose.append(prose_after_protected_text(preceding, translated[start:]))
    output.append(prose[-1])
    if not any(fragment.strip() for fragment in prose):
        raise build_translation_request_error(
            ValidationError("Translation omitted the source prose.")
        )
    restored = "".join(output)
    if token_prefix in restored or has_generated_structure(restored, protected_spans):
        raise build_translation_request_error(
            ValidationError("Translated text added unexpected structure.")
        )
    if has_unprotected_numbers(
        restored,
        protected_spans,
        glossary_source="\0".join(re.split(_TOKEN_PATTERN, source.text)) if glossary else "",
        glossary=glossary,
    ):
        raise build_translation_request_error(
            ValidationError("Translated text added or changed a number.")
        )
    return restored


def validate_translation_batch(
    visible: str,
    segments: tuple[TranslationSegment, ...],
    *,
    token_prefix: str,
    glossary: tuple[TranslationGlossaryEntry, ...] = (),
) -> TranslationBatchResult:
    if utf8_size(visible, field="Translation response") > MAX_VISIBLE_RESPONSE_BYTES:
        raise ValidationError(
            "The translator returned too much text. Split the source and try again."
        )
    payload = parse_json_value(visible, max_depth=4, strict_utf8=True, reject_duplicate_keys=True)
    if not isinstance(payload, dict) or set(payload) != {"segments"}:
        raise ValidationError("The translator did not return the expected JSON object.")
    raw_segments = payload["segments"]
    if not isinstance(raw_segments, list) or len(raw_segments) != len(segments):
        raise ValidationError("The translator did not return every requested segment.")
    texts: list[str] = []
    for raw_segment, expected in zip(raw_segments, segments, strict=True):
        if (
            not isinstance(raw_segment, dict)
            or set(raw_segment) != {"id", "text"}
            or raw_segment["id"] != expected.id
            or not isinstance(raw_segment["text"], str)
        ):
            raise ValidationError("The translator returned an invalid or out-of-order segment.")
        texts.append(raw_segment["text"])

    translated: list[ValidatedTranslationSegment] = []
    failed_ids: list[str] = []
    failure_messages: list[str] = []
    for segment, text in zip(segments, texts, strict=True):
        try:
            restored = _restore_protected_text(segment, text, token_prefix, glossary=glossary)
        except ValidationError as exception:
            failed_ids.append(segment.id)
            public_message = project_public_exception(exception).message
            if public_message not in failure_messages:
                failure_messages.append(public_message)
        else:
            translated.append(ValidatedTranslationSegment(segment.id, restored))
    return TranslationBatchResult(
        tuple(translated),
        tuple(failed_ids),
        (
            " ".join(
                (*failure_messages, "Review failed segments or select another translation model.")
            )
            if failure_messages
            else None
        ),
    )
