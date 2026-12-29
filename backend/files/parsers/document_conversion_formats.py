"""SoAI - Supported local document conversion pairs [backend/files/parsers/document_conversion_formats.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ValidationError

if TYPE_CHECKING:
    type DocumentTargetFormat = Literal["html", "markdown", "pdf", "txt"]

__all__ = (
    "HTML_DOCUMENT_EXTENSIONS",
    "MARKDOWN_DOCUMENT_EXTENSIONS",
    "OFFICE_REFLOW_DOCUMENT_EXTENSIONS",
    "document_source_content_types",
    "document_target_content_type",
    "document_text_source_extensions",
    "is_office_document_reflow",
)

HTML_DOCUMENT_EXTENSIONS = frozenset({"html", "htm", "xhtml"})
MARKDOWN_DOCUMENT_EXTENSIONS = frozenset({"md", "markdown"})
OFFICE_REFLOW_DOCUMENT_EXTENSIONS = frozenset({"doc", "docx", "odt", "rtf", "ppt", "pptx", "odp"})
_TEXT_SOURCE_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("pdf", ("application/pdf",)),
    ("doc", ("application/msword",)),
    ("docx", ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",)),
    ("xls", ("application/vnd.ms-excel",)),
    ("xlsx", ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",)),
    ("ppt", ("application/vnd.ms-powerpoint",)),
    ("pptx", ("application/vnd.openxmlformats-officedocument.presentationml.presentation",)),
    ("rtf", ("application/rtf", "text/rtf")),
    ("odt", ("application/vnd.oasis.opendocument.text",)),
    ("ods", ("application/vnd.oasis.opendocument.spreadsheet",)),
    ("odp", ("application/vnd.oasis.opendocument.presentation",)),
    ("epub", ("application/epub+zip",)),
)


def document_text_source_extensions() -> tuple[str, ...]:
    return tuple(extension for extension, _ in _TEXT_SOURCE_TYPES)


def document_source_content_types(extension: str) -> tuple[str, ...]:
    return dict(_TEXT_SOURCE_TYPES).get(extension, ())


def is_office_document_reflow(extension: str, target: str) -> bool:
    return extension in OFFICE_REFLOW_DOCUMENT_EXTENSIONS and target in ("html", "markdown", "pdf")


def document_target_content_type(extension: str, target: DocumentTargetFormat) -> str:
    if is_office_document_reflow(extension, target):
        if target == "html":
            return "text/html"
        if target == "markdown":
            return "text/markdown"
        return "application/pdf"
    if extension in (HTML_DOCUMENT_EXTENSIONS | MARKDOWN_DOCUMENT_EXTENSIONS) and target == "pdf":
        return "application/pdf"
    if extension in MARKDOWN_DOCUMENT_EXTENSIONS and target == "html":
        return "text/html"
    if (extension in HTML_DOCUMENT_EXTENSIONS or extension == "ipynb") and target == "markdown":
        return "text/markdown"
    if target == "txt" and document_source_content_types(extension):
        return "text/plain"
    raise ValidationError("The requested document format pair is unsupported.")
