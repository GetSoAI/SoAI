"""SoAI - Exact protected translation source spans [backend/features/translation/source_protection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from itertools import chain

import regex

from core.errors.exceptions import ValidationError
from core.formatting.markdown_code_segments import split_fenced_segments, split_inline_code_segments
from core.formatting.prose_urls import prose_url_end, prose_url_pattern
from core.translation.contracts import (
    MAX_PROTECTED_SPANS,
    TranslationGlossaryEntry,
    TranslationItem,
    TranslationSpan,
)
from core.translation.segments import TranslationSourceProtection

__all__ = (
    "find_protected_spans",
    "has_generated_structure",
    "has_unprotected_numbers",
    "literal_occurrences",
    "prose_after_protected_text",
    "source_grapheme_boundaries",
)


_NUMBER_LEXEME_PATTERN = r"""[+−-]?[$€£¥₹]?[+−-]?\d+(?:[.,:/’'\u066b\u066c\u202f-]\d+)*(?:[eE][+−-]?\d+)?(?:[%٪‰°′″"$€£¥₹]|'(?![^\W\d_]+\b))*"""
_URL_SCHEME_PATTERN = r"(?<![+.-])(?:[a-zA-Z][a-zA-Z0-9+.-]*+://|mailto:)"
_NONNUMERIC_LEXEME_PATTERN = (
    r"""(?P<link>\[(?P<label>[^\[\]\r\n]{0,4096})\]\([^\s()<>"']{1,4096}\))"""
    r"""|(?P<tag></?[a-zA-Z][\w:.-]*+(?:\s(?:[^"'<>]|"[^"]*"|'[^']*')*+)?/?>)"""
    r"""|(?P<placeholder>\{\{[a-zA-Z_][a-zA-Z_0-9]*\}\}|\$?\{(?:[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+)\}|%(?:[0-9]+\$|\([a-zA-Z_][a-zA-Z_0-9]*\))?s)"""
    r"|(?P<backticks>`+)"
)
_MONTH_NAME_SUFFIX_PATTERN = r" ?[月월]"
_UNSUPPORTED_PROSE_PATTERN = r"\]\(|\{\s*[a-zA-Z_][a-zA-Z_0-9]*\s*,"
_EXECUTABLE_TAG_PATTERN = r"<(?P<closing>/)?(?P<name>script|style)(?=[\s/>])"


def _number_match_end(text: str, start: int, end: int, gap_start: int) -> int:
    if start > gap_start and text[end - 1] in ('"', "'") and text[start - 1] == text[end - 1]:
        return end - 1
    return end


def _code_spans(text: str) -> Iterator[TranslationSpan]:
    offset = 0
    for is_fenced, block in split_fenced_segments(text):
        if is_fenced:
            yield TranslationSpan(offset, offset + len(block))
            offset += len(block)
            continue
        for is_inline, part in split_inline_code_segments(block):
            if is_inline:
                yield TranslationSpan(offset, offset + len(part))
            offset += len(part)


def _lexeme_spans(
    text: str, start: int, end: int, *, allow_links: bool = True, include_numbers: bool = True
) -> Iterator[TranslationSpan]:
    pattern = rf"{_NONNUMERIC_LEXEME_PATTERN}|(?P<uri>{prose_url_pattern(_URL_SCHEME_PATTERN)})"
    if include_numbers:
        pattern += rf"|(?P<number>{_NUMBER_LEXEME_PATTERN})"
    lexemes = re.compile(pattern)
    for match in lexemes.finditer(text, start, end):
        if match.lastgroup == "link" and allow_links:
            label_start, label_end = match.span("label")
            yield TranslationSpan(match.start(), label_start)
            yield from _lexeme_spans(
                text, label_start, label_end, allow_links=False, include_numbers=include_numbers
            )
            yield TranslationSpan(label_end, match.end())
        elif match.lastgroup == "number":
            yield TranslationSpan(match.start(), _number_match_end(text, *match.span(), start))
        elif match.lastgroup == "uri":
            yield TranslationSpan(match.start(), prose_url_end(text, *match.span()))
        else:
            yield TranslationSpan(match.start(), match.end())


def _occurrences(text: str, literal: str) -> Iterator[TranslationSpan]:
    start = text.find(literal)
    while start != -1:
        yield TranslationSpan(start, start + len(literal))
        start = text.find(literal, start + 1)


def _bounded_spans(spans: Iterator[TranslationSpan]) -> tuple[TranslationSpan, ...]:
    result: list[TranslationSpan] = []
    for span in spans:
        if len(result) == MAX_PROTECTED_SPANS:
            raise ValidationError("Too many protected source spans. Split the translation request.")
        result.append(span)
    return tuple(result)


def _merge_spans(spans: tuple[TranslationSpan, ...]) -> tuple[TranslationSpan, ...]:
    result: list[TranslationSpan] = []
    for span in sorted(spans):
        if result and span.start < result[-1].end:
            prior = result[-1]
            result[-1] = TranslationSpan(prior.start, max(prior.end, span.end))
        else:
            result.append(span)
    return tuple(result)


def _gaps(spans: tuple[TranslationSpan, ...], text_length: int) -> Iterator[TranslationSpan]:
    start = 0
    for span in spans:
        if start < span.start:
            yield TranslationSpan(start, span.start)
        start = span.end
    if start < text_length:
        yield TranslationSpan(start, text_length)


def _automatic_spans(
    text: str, code: tuple[TranslationSpan, ...], boundaries: tuple[int, ...]
) -> Iterator[TranslationSpan]:
    yield from code
    for gap in _gaps(code, len(text)):
        for span in _lexeme_spans(text, gap.start, gap.end):
            start = boundaries[bisect_right(boundaries, span.start) - 1]
            end = boundaries[bisect_left(boundaries, span.end)]
            yield TranslationSpan(start, end)


def _require_protected_executable_markup(
    text: str, code: tuple[TranslationSpan, ...], explicit: tuple[TranslationSpan, ...]
) -> None:
    open_tag: tuple[str, TranslationSpan] | None = None
    error_message = "Protect the full embedded script or style block before translating."
    executable_tag = re.compile(_EXECUTABLE_TAG_PATTERN, re.IGNORECASE)
    for gap in _gaps(code, len(text)):
        for match in executable_tag.finditer(text, gap.start, gap.end):
            index = bisect_right(explicit, TranslationSpan(match.start(), len(text)))
            if not index or explicit[index - 1].end <= match.end():
                raise ValidationError(error_message)
            covered = explicit[index - 1]
            tag = (match.group("name").lower(), covered)
            if match.group("closing"):
                if open_tag != tag:
                    raise ValidationError(error_message)
                open_tag = None
            elif open_tag is None:
                open_tag = tag
    if open_tag is not None:
        raise ValidationError(error_message)


def source_grapheme_boundaries(text: str, *, offset: int = 0) -> tuple[int, ...]:
    return (offset, *(offset + match.end() for match in regex.finditer(r"\X", text)))


def find_protected_spans(
    item: TranslationItem, glossary: tuple[TranslationGlossaryEntry, ...]
) -> tuple[TranslationSourceProtection, ...]:
    text = item.text
    boundaries = source_grapheme_boundaries(text)
    boundary_set = frozenset(boundaries)
    explicit = (
        *item.protected_spans,
        *_bounded_spans(
            span for literal in item.protected_literals for span in _occurrences(text, literal)
        ),
    )
    for span in explicit:
        if span.start not in boundary_set or span.end not in boundary_set:
            raise ValidationError("A protected span splits a Unicode grapheme.")
    explicit = _merge_spans(explicit)
    code = _bounded_spans(_code_spans(text))
    _require_protected_executable_markup(text, code, explicit)
    automatic = _merge_spans(_bounded_spans(_automatic_spans(text, code, boundaries)))
    for span in explicit:
        for boundary in (span.start, span.end):
            index = bisect_left(automatic, TranslationSpan(boundary, 0))
            if index and automatic[index - 1].end > boundary:
                raise ValidationError("A protected span splits a source code or markup lexeme.")
    protected = _merge_spans((*automatic, *explicit))
    if len(protected) > MAX_PROTECTED_SPANS:
        raise ValidationError("Too many protected source spans. Split the translation request.")
    for entry in glossary:
        if entry.source == entry.target:
            continue
        reach = len(entry.source) - 1
        if any(
            text.find(entry.source, max(0, span.start - reach), span.end + reach) != -1
            for span in protected
        ):
            raise ValidationError("A glossary change overlaps protected source text.")
    unsupported_prose = re.compile(_UNSUPPORTED_PROSE_PATTERN)
    if any(
        unsupported_prose.search(text, gap.start, gap.end) for gap in _gaps(protected, len(text))
    ):
        raise ValidationError(
            "Protect the unsupported markup or format expression before translating."
        )
    result: list[TranslationSourceProtection] = []
    for span in protected:
        numeric = re.fullmatch(
            _NUMBER_LEXEME_PATTERN, text[span.start : span.end]
        ) is not None and not any(
            entry.start < span.end and span.start < entry.end for entry in explicit
        )
        result.append(TranslationSourceProtection(span, "number" if numeric else "fixed"))
    return tuple(result)


def prose_after_protected_text(protected: str, prose: str) -> str:
    following = prose[:1]
    if (
        following.isalnum()
        and not following.isascii()
        and re.fullmatch(prose_url_pattern(_URL_SCHEME_PATTERN), protected) is not None
    ):
        return f" {prose}"
    return prose


def _is_protected(protected_spans: list[TranslationSpan], start: int, end: int) -> bool:
    index = bisect_right(protected_spans, start, key=lambda span: span.start)
    return index > 0 and protected_spans[index - 1].end >= end


def has_generated_structure(text: str, protected_spans: list[TranslationSpan]) -> bool:
    structural_spans = chain(
        _lexeme_spans(text, 0, len(text), include_numbers=False),
        (TranslationSpan(*match.span()) for match in re.finditer(_UNSUPPORTED_PROSE_PATTERN, text)),
    )
    return any(
        not _is_protected(protected_spans, span.start, span.end) for span in structural_spans
    )


def literal_occurrences(text: str, literal: str, start: int, end: int) -> Iterator[TranslationSpan]:
    pattern = regex.compile(rf"(?w)(?:(?<!\w)|\b(?=\w)){re.escape(literal)}(?:(?!\w)|(?<=\w)\b)")
    for match in pattern.finditer(text, start, end):
        yield TranslationSpan(match.start(), match.end())


def _is_month_name(text: str, protected_spans: list[TranslationSpan], start: int, end: int) -> bool:
    index = bisect_left(protected_spans, end, key=lambda span: span.start)
    return (
        text[start:end].isdecimal()
        and 1 <= int(text[start:end]) <= 12
        and re.compile(_MONTH_NAME_SUFFIX_PATTERN).match(text, end) is not None
        and (index == 0 or protected_spans[index - 1].end <= start)
    )


def _glossary_spans(
    text: str,
    protected_spans: tuple[TranslationSpan, ...],
    source: str,
    glossary: tuple[TranslationGlossaryEntry, ...],
) -> Iterator[TranslationSpan]:
    allowed: dict[str, int] = {}
    for entry in glossary:
        if re.search(_NUMBER_LEXEME_PATTERN, entry.target) is not None:
            occurrences = source.count(entry.source)
            if occurrences:
                allowed[entry.target] = allowed.get(entry.target, 0) + occurrences
    if not allowed:
        return
    gaps = tuple(_gaps(protected_spans, len(text)))
    for target, occurrences in allowed.items():
        remaining = occurrences
        for gap in gaps:
            for occurrence in literal_occurrences(text, target, gap.start, gap.end):
                yield occurrence
                remaining -= 1
                if remaining == 0:
                    break
            if remaining == 0:
                break


def has_unprotected_numbers(
    text: str,
    protected_spans: list[TranslationSpan],
    *,
    glossary_source: str = "",
    glossary: tuple[TranslationGlossaryEntry, ...] = (),
) -> bool:
    number = re.compile(_NUMBER_LEXEME_PATTERN)
    opaque_spans = tuple(
        span for span in protected_spans if number.fullmatch(text, span.start, span.end) is None
    )
    glossary_numbers = {
        (match.start(), _number_match_end(text, *match.span(), span.start))
        for span in _glossary_spans(text, opaque_spans, glossary_source, glossary)
        for match in number.finditer(text, span.start, span.end)
    }
    for gap in _gaps(opaque_spans, len(text)):
        for match in number.finditer(text, gap.start, gap.end):
            start = match.start()
            end = _number_match_end(text, *match.span(), gap.start)
            if _is_protected(protected_spans, start, end) or _is_month_name(
                text, protected_spans, start, end
            ):
                continue
            if (start, end) not in glossary_numbers:
                return True
    return False
