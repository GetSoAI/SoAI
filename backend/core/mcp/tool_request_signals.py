"""SoAI - Request-specific tool signals [backend/core/mcp/tool_request_signals.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote, urlparse

from core.attachments.inline_file_content_markers import (
    INLINE_FILE_CONTENT_BEGIN_MARKER,
    INLINE_FILE_CONTENT_END_MARKER,
    INLINE_FILE_CONTENT_TRUNCATED_MARKER,
    LINKED_FOLDER_BEGIN_MARKER,
    LINKED_FOLDER_END_MARKER,
    WORKSPACE_READER_PREFIX,
)
from core.errors.exceptions import ValidationError
from core.files.document_type_detection import extract_extension
from core.files.extensions.documents import (
    DOCX_EXTENSIONS,
    ODP_EXTENSIONS,
    ODS_EXTENSIONS,
    ODT_EXTENSIONS,
    PPTX_EXTENSIONS,
    XLSX_EXTENSIONS,
)
from core.formatting.prose_urls import prose_url_end, prose_url_pattern
from core.mcp.browser_tool_names import BROWSER_RESEARCH_TOOLS
from core.network.urls import require_absolute_http_url

__all__ = ("request_instruction_text", "TECHNICAL_TOOL_KEYWORDS", "extract_request_tool_signals")

_SPREADSHEET_FORMATS = ("xlsx", "ods")
TECHNICAL_TOOL_KEYWORDS = (
    (_SPREADSHEET_FORMATS, ("read_document", "convert_file")),
    (("stt",), ("read_audio",)),
    (("webvtt", "srt"), ("convert_file",)),
)
_DOCUMENT_FORMATS = ("pdf", "docx", "pptx", "odt")
_REQUEST_IDENTIFIERS = (
    *TECHNICAL_TOOL_KEYWORDS,
    ((*_DOCUMENT_FORMATS, "ocr"), ("read_document",)),
    (("rss", "atom"), ("rss_read",)),
    (("vtt",), ("convert_file",)),
    (("sha256", "sha-256", "sha512", "sha-512", "md5"), ("hash",)),
)


def extract_request_tool_signals(request: str) -> tuple[str, list[str]]:
    normalized = unicodedata.normalize("NFKC", request).casefold()
    signals: list[str] = []
    fragments: list[str] = []
    position = 0
    for match in re.finditer(prose_url_pattern("https?://"), normalized):
        fragments.append(normalized[position : match.start()])
        position = match.end()
        try:
            url = require_absolute_http_url(
                normalized[match.start() : prose_url_end(normalized, *match.span())]
            )
        except ValidationError:
            continue
        if not signals:
            signals.extend(("web_fetch", *BROWSER_RESEARCH_TOOLS))
        extension = extract_extension(unquote(urlparse(url).path))
        if extension in _SPREADSHEET_FORMATS or extension in ("rss", "atom"):
            fragments.append(extension)
        elif extension in ("pdf", "doc", "ppt", "xls", "epub", "rtf") or any(
            extension in group
            for group in (
                DOCX_EXTENSIONS,
                ODP_EXTENSIONS,
                ODS_EXTENSIONS,
                ODT_EXTENSIONS,
                PPTX_EXTENSIONS,
                XLSX_EXTENSIONS,
            )
        ):
            if "read_document" not in signals:
                signals.append("read_document")
    fragments.append(normalized[position:])
    text = " ".join(fragments)
    if "." in text:
        identifiers = "|".join(term for terms, _ in _REQUEST_IDENTIFIERS for term in terms)
        text = re.sub(rf"(?<=\.)(?:{identifiers})(?=\.[a-z0-9])", " ", text)
    for terms, names in _REQUEST_IDENTIFIERS:
        pattern = "|".join(terms)
        if re.search(rf"(?<![a-z0-9_])(?:{pattern})(?![a-z0-9_]|\.[a-z0-9])", text):
            signals.extend(names)
    return text, signals


_ATTACHMENT_HEADERS = (
    "Attached file:",
    "SoAI internal ",
    "Unavailable attachment:",
    "Unavailable knowledge attachment:",
    "Knowledge unavailable:",
    "Knowledge attached:",
    "Image preparation:",
    "Some video frames were unavailable.",
    "Animation frame ",
    "Video frame ",
)


def request_instruction_text(text: str) -> tuple[str, list[str]]:
    readers: list[str] = []
    lines: list[str] = []
    end_marker: str | None = None
    attachment = False
    if text.count(f"\n{INLINE_FILE_CONTENT_END_MARKER}") > text.count(
        INLINE_FILE_CONTENT_BEGIN_MARKER
    ):
        before, marker, body = text.partition(INLINE_FILE_CONTENT_BEGIN_MARKER)
        if marker:
            _, _, after = body.rpartition(INLINE_FILE_CONTENT_END_MARKER)
            text = f"{before}{after}"
    for line in text.splitlines():
        if end_marker is not None:
            if line == end_marker:
                end_marker = None
            continue
        if line == INLINE_FILE_CONTENT_BEGIN_MARKER:
            end_marker = INLINE_FILE_CONTENT_END_MARKER
        elif line == LINKED_FOLDER_BEGIN_MARKER:
            end_marker = LINKED_FOLDER_END_MARKER
        elif line.startswith(_ATTACHMENT_HEADERS):
            attachment = True
        elif not line.strip():
            attachment = False
        elif attachment:
            if line.startswith(WORKSPACE_READER_PREFIX):
                readers.append(line.removeprefix(WORKSPACE_READER_PREFIX))
        elif line != INLINE_FILE_CONTENT_TRUNCATED_MARKER:
            lines.append(line)
    instructions = "\n".join(lines)
    return re.sub(r"(?i)data:(?:image|audio|video|application)/\S+", " ", instructions), readers
