"""SoAI - Lossless translation source segmentation [backend/features/translation/segmentation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator

from core.errors.exceptions import StateError, ValidationError
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.translation.contracts import (
    MAX_PROTECTED_SPANS,
    MAX_SEGMENTS,
    TranslationRequest,
    TranslationSpan,
)
from core.translation.segments import (
    TranslationProtection,
    TranslationSegment,
    TranslationSourcePlan,
    TranslationSourceProtection,
    TranslationSourceUnit,
)
from features.translation.source_protection import find_protected_spans, source_grapheme_boundaries

__all__ = (
    "materialize_translation_segment",
    "plan_translation_source",
    "split_translation_source_unit",
)


_LAYOUT_BREAK = r"[\r\n\t\v\f\x1c-\x1e\x85\u2028\u2029]+"
_NATURAL_BREAK = r"\s+|(?<=[。！？])"
_SENTENCE_PUNCTUATION = ".!?。！？؟"


def _choose_token_prefix(request: TranslationRequest) -> str:
    source_data = (
        request.model,
        request.source_language,
        request.target_language,
        request.register or "",
        request.context or "",
        *(
            field
            for item in request.items
            for field in (item.id, item.text, *item.protected_literals)
        ),
        *(field for entry in request.glossary for field in (entry.source, entry.target)),
    )
    for _attempt in range(4):
        prefix = f"__{create_prefixed_hex_id('SOAI', length=8)}_"
        if not any(prefix in field for field in source_data):
            return prefix
    raise StateError("Could not reserve translation protection tokens. Submit the request again.")


def _prose_ranges(
    span: TranslationSpan, protected: tuple[TranslationSourceProtection, ...]
) -> Iterator[TranslationSpan]:
    cursor = span.start
    for literal in protected:
        if cursor < literal.span.start:
            yield TranslationSpan(cursor, literal.span.start)
        cursor = literal.span.end
    if cursor < span.end:
        yield TranslationSpan(cursor, span.end)


def _make_unit(
    item_id: str,
    source: str,
    start: int,
    end: int,
    protected: tuple[TranslationSourceProtection, ...],
    boundaries: tuple[int, ...],
) -> TranslationSourceUnit | None:
    if not any(
        source[gap.start : gap.end].strip()
        for gap in _prose_ranges(TranslationSpan(start, end), protected)
    ):
        return None
    leading_boundary = protected[0].span.start if protected else end
    trailing_boundary = protected[-1].span.end if protected else start
    start += len(source[start:leading_boundary]) - len(source[start:leading_boundary].lstrip())
    end -= len(source[trailing_boundary:end]) - len(source[trailing_boundary:end].rstrip())
    safe_start = boundaries[bisect_right(boundaries, start) - 1]
    safe_end = boundaries[bisect_left(boundaries, end)]
    return TranslationSourceUnit(item_id, TranslationSpan(safe_start, safe_end), protected)


def _source_units(
    item_id: str, source: str, protected: tuple[TranslationSourceProtection, ...]
) -> Iterator[TranslationSourceUnit]:
    start = 0
    next_protected = 0
    layout_break = re.compile(_LAYOUT_BREAK)
    boundaries = source_grapheme_boundaries(source)
    for gap in _prose_ranges(TranslationSpan(0, len(source)), protected):
        for separator in layout_break.finditer(source, gap.start, gap.end):
            first_protected = next_protected
            while (
                next_protected < len(protected)
                and protected[next_protected].span.end <= separator.start()
            ):
                next_protected += 1
            unit = _make_unit(
                item_id,
                source,
                start,
                separator.start(),
                protected[first_protected:next_protected],
                boundaries,
            )
            if unit is not None:
                yield unit
            start = separator.end()
    unit = _make_unit(item_id, source, start, len(source), protected[next_protected:], boundaries)
    if unit is not None:
        yield unit


def plan_translation_source(request: TranslationRequest) -> TranslationSourcePlan:
    units: list[TranslationSourceUnit] = []
    protected_count = 0
    for item in request.items:
        protected = find_protected_spans(item, request.glossary)
        protected_count += len(protected)
        if protected_count > MAX_PROTECTED_SPANS:
            raise ValidationError("Too many protected spans. Split the translation request.")
        for unit in _source_units(item.id, item.text, protected):
            if len(units) == MAX_SEGMENTS:
                raise ValidationError("Too many source segments. Split the translation request.")
            units.append(unit)
    return TranslationSourcePlan(_choose_token_prefix(request), tuple(units))


def split_translation_source_unit(
    source: str, unit: TranslationSourceUnit
) -> tuple[TranslationSourceUnit, ...]:
    midpoint = (unit.span.start + unit.span.end) // 2
    sentence_break: TranslationSpan | None = None
    word_break: TranslationSpan | None = None
    natural_break = re.compile(_NATURAL_BREAK)
    boundaries = source_grapheme_boundaries(
        source[unit.span.start : unit.span.end], offset=unit.span.start
    )
    boundary_set = frozenset(boundaries)
    for gap in _prose_ranges(unit.span, unit.protected_spans):
        for match in natural_break.finditer(source, gap.start, gap.end):
            start, end = match.span()
            if (
                start <= unit.span.start
                or end >= unit.span.end
                or start not in boundary_set
                or end not in boundary_set
            ):
                continue
            proposed = TranslationSpan(start, end)
            if word_break is None or abs(midpoint - start) < abs(midpoint - word_break.start):
                word_break = proposed
            if source[start - 1] in _SENTENCE_PUNCTUATION and (
                sentence_break is None
                or abs(midpoint - start) < abs(midpoint - sentence_break.start)
            ):
                sentence_break = proposed
    separator = sentence_break or word_break
    if separator is None:
        raise ValidationError(
            "A source passage cannot fit the selected model. Shorten or split it."
        )
    before = _make_unit(
        unit.item_id,
        source,
        unit.span.start,
        separator.start,
        tuple(span for span in unit.protected_spans if span.span.end <= separator.start),
        boundaries,
    )
    after = _make_unit(
        unit.item_id,
        source,
        separator.end,
        unit.span.end,
        tuple(span for span in unit.protected_spans if span.span.start >= separator.end),
        boundaries,
    )
    return tuple(part for part in (before, after) if part is not None)


def materialize_translation_segment(
    source: str, unit: TranslationSourceUnit, *, token_prefix: str, ordinal: int
) -> TranslationSegment:
    parts: list[str] = []
    protection: list[TranslationProtection] = []
    cursor = unit.span.start
    for index, entry in enumerate(unit.protected_spans):
        span = entry.span
        token = f"{token_prefix}{ordinal:02x}{index:03x}__"
        protection.append(TranslationProtection(token, source[span.start : span.end], entry.type))
        parts.extend((source[cursor : span.start], token))
        cursor = span.end
    parts.append(source[cursor : unit.span.end])
    return TranslationSegment(
        str(ordinal), unit.item_id, unit.span, "".join(parts), tuple(protection)
    )
