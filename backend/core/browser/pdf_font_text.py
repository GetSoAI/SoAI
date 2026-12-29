"""SoAI - PDF font text extraction [backend/core/browser/pdf_font_text.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Iterable
from html.parser import HTMLParser
from typing import override

__all__ = ("collect_pdf_visible_text",)

_IGNORED_ELEMENTS = frozenset({"script", "style", "noscript", "template"})


class _PdfTextExtractor(HTMLParser):
    def __init__(self, consume: Callable[[str], None]) -> None:
        super().__init__(convert_charrefs=True)
        self._ignored_depth = 0
        self._consume = consume

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        _ = attrs
        if tag.lower() in _IGNORED_ELEMENTS:
            self._ignored_depth += 1

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in _IGNORED_ELEMENTS and self._ignored_depth > 0:
            self._ignored_depth -= 1

    @override
    def handle_data(self, data: str) -> None:
        if self._ignored_depth == 0 and data:
            self._consume(data)


def collect_pdf_visible_text(chunks: Iterable[str], consume: Callable[[str], None]) -> None:
    extractor = _PdfTextExtractor(consume)
    for chunk in chunks:
        extractor.feed(chunk)
    extractor.close()
