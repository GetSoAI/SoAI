"""SoAI - Bounded local document markup preparation [backend/files/parsers/document_markup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from bs4 import BeautifulSoup, Tag
from markdown_it import MarkdownIt

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import PayloadTooLargeError, ServiceUnavailableError
from core.files.content_errors import build_conversion_validation_error
from core.files.content_types import normalize_content_type
from core.files.extraction_state import ExtractionState
from core.filesystem.open_files import open_binary
from core.web.html_decoding import decode_bytes_to_text
from files.parsers.document import TikaParser
from files.parsers.document_conversion_formats import (
    MARKDOWN_DOCUMENT_EXTENSIONS,
    document_source_content_types,
    is_office_document_reflow,
)

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.protocols import FileParserProtocol
    from core.files.types import ParseExecutionContext
    from files.parsers.document_conversion_formats import DocumentTargetFormat

__all__ = (
    "DOCUMENT_MARKUP_INPUT_BYTES",
    "prepare_document_markup",
    "read_document_markup",
    "sanitize_office_markup",
)

DOCUMENT_MARKUP_INPUT_BYTES = 2 * MIB_BYTES

_REFLOW_TAGS = frozenset(
    {
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "pre",
        "code",
        "br",
        "ul",
        "ol",
        "li",
        "table",
        "caption",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "td",
        "th",
        "strong",
        "em",
        "b",
        "i",
        "u",
        "sup",
        "sub",
        "hr",
        "div",
        "span",
    }
)
_DISCARD_TAGS = frozenset(
    {"script", "style", "svg", "math", "iframe", "object", "embed", "img", "video", "audio"}
)


def sanitize_office_markup(source: str) -> str:
    if (
        len(source) > DOCUMENT_MARKUP_INPUT_BYTES
        or len(source.encode("utf-8")) > DOCUMENT_MARKUP_INPUT_BYTES
    ):
        raise PayloadTooLargeError("The reflowed document exceeds its markup byte limit.")
    document = BeautifulSoup(source, "html.parser")
    body = document.find("body")
    if not isinstance(body, Tag):
        raise build_conversion_validation_error("The Office parser did not return a document body.")
    for tag in body.find_all(True):
        if not isinstance(tag, Tag) or tag.parent is None:
            continue
        if tag.name in _DISCARD_TAGS:
            tag.decompose()
        elif tag.name in _REFLOW_TAGS:
            attributes: dict[str, str] = {}
            if tag.name in ("th", "td"):
                for name in ("colspan", "rowspan"):
                    value = tag.get(name)
                    if (
                        isinstance(value, str)
                        and value.isascii()
                        and value.isdecimal()
                        and len(value) <= 3
                        and 1 <= int(value) <= 100
                    ):
                        attributes[name] = value
            tag.attrs.clear()
            for name, value in attributes.items():
                tag[name] = value
        else:
            tag.unwrap()
    return (
        '<!doctype html><html><head><meta charset="utf-8"></head><body>\n'
        f"{body.decode_contents()}</body></html>\n"
    )


async def prepare_document_markup(
    context: ParseExecutionContext,
    extension: str,
    target: DocumentTargetFormat,
    maximum_input_bytes: int,
    parser: FileParserProtocol | None,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
) -> str:
    if is_office_document_reflow(extension, target):
        if not isinstance(parser, TikaParser):
            raise ServiceUnavailableError("The managed Office reflow parser is unavailable.")
        extracted = await parser.parse_markup(context)
        if (
            extracted.extraction_state is not ExtractionState.COMPLETE
            or extracted.source_content_type is None
            or normalize_content_type(extracted.source_content_type)
            not in document_source_content_types(extension)
        ):
            raise build_conversion_validation_error(
                "The Office document could not be reflowed completely."
            )
        return await run_joined_thread_call(
            sanitize_office_markup,
            extracted.content,
            task_name="document-office-reflow",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
        )
    return await run_joined_thread_call(
        read_document_markup,
        context.source_path,
        extension,
        maximum_input_bytes,
        target,
        task_name="document-read-markup",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )


def read_document_markup(
    path: str, extension: str, maximum_input_bytes: int, target_format: DocumentTargetFormat
) -> str:
    maximum_input_bytes = min(maximum_input_bytes, DOCUMENT_MARKUP_INPUT_BYTES)
    with open_binary(path, mode="rb") as source:
        data = source.read(maximum_input_bytes + 1)
    if len(data) > maximum_input_bytes:
        raise PayloadTooLargeError("The markup document exceeds its input byte limit.")
    if extension in MARKDOWN_DOCUMENT_EXTENSIONS:
        try:
            markdown = data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise build_conversion_validation_error(
                "The Markdown source must be valid UTF-8."
            ) from error
        if "\x00" in markdown:
            raise build_conversion_validation_error("The Markdown source contains a NUL character.")
        rendered = (
            MarkdownIt("commonmark", options_update={"html": False})
            .enable("table")
            .render(markdown)
        )
        return (
            '<!doctype html><html><head><meta charset="utf-8"></head><body>\n'
            f"{rendered}</body></html>\n"
        )
    html = decode_bytes_to_text(data)
    if "\x00" in html or (
        target_format == "pdf" and BeautifulSoup(html, "html.parser").find(True) is None
    ):
        raise build_conversion_validation_error("The source does not contain HTML markup.")
    return html
