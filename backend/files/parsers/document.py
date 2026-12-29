"""SoAI - Document file parser [backend/files/parsers/document.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from functools import partial
from threading import Event
from typing import TYPE_CHECKING, override

import httpx2

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.di.validation import require_dependencies
from core.errors.exceptions import PayloadTooLargeError, SoAITimeoutError, StateError
from core.files.extraction_state import ExtractionState
from core.files.parse_execution import raise_if_parse_cancelled
from core.files.protocols import FileParserProtocol
from core.files.types import ParsedDocument, ParseExecutionContext
from core.filesystem.open_files import open_binary
from core.media.cancellation import await_media_operation
from core.serialization.json import normalize_for_json, serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_value
from core.text.utf8_budget import Utf8OutputBudget
from core.types.json import is_json_dict

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator
    from typing import Literal

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.types.json import JSONDict, JSONValue
    from files.parsers.tika_runtime import TikaRuntime

    type DocumentRepresentation = Literal["text", "html"]

__all__ = ("TikaParser", "TikaParserDependencies")


@dataclass(frozen=True, slots=True)
class TikaParserDependencies:
    runtime: TikaRuntime
    pool: BoundedBlockingPool | None = None

    def __post_init__(self) -> None:
        require_dependencies(owner="TikaParserDependencies", runtime=self.runtime)


class TikaParser(FileParserProtocol):
    content_separator = "\n\n"

    def __init__(self, deps: TikaParserDependencies) -> None:
        self._runtime = deps.runtime
        self._pool = deps.pool
        self._parse_lock = asyncio.Lock()

    @override
    async def parse(self, context: ParseExecutionContext) -> ParsedDocument:
        return await self._read(context, "text")

    async def parse_markup(self, context: ParseExecutionContext) -> ParsedDocument:
        return await self._read(context, "html")

    async def _read(
        self, context: ParseExecutionContext, representation: DocumentRepresentation
    ) -> ParsedDocument:
        try:
            return await await_media_operation(
                self._parse(context, representation),
                context.cancellation_token,
                extraction_deadline=context.extraction_deadline,
            )
        except (SoAITimeoutError, httpx2.TimeoutException) as exception:
            raise TimeoutError("Apache Tika document parsing timed out.") from exception

    async def _parse(
        self, context: ParseExecutionContext, representation: DocumentRepresentation
    ) -> ParsedDocument:
        raise_if_parse_cancelled(context)
        async with asyncio.timeout_at(context.extraction_deadline), self._parse_lock:
            raise_if_parse_cancelled(context)
            await self._runtime.start()
            try:
                return await self._parse_once(context, representation)
            except (httpx2.NetworkError, httpx2.RemoteProtocolError) as exception:
                if context.remaining_seconds() <= 0:
                    raise TimeoutError(
                        "Apache Tika document parsing deadline was exhausted."
                    ) from exception
                raise_if_parse_cancelled(context)
                await self._runtime.restart()
                raise_if_parse_cancelled(context)
                return await self._parse_once(context, representation)

    async def _parse_once(
        self, context: ParseExecutionContext, representation: DocumentRepresentation
    ) -> ParsedDocument:
        deadline = MonotonicDeadline(context.extraction_deadline)
        check_cancellation_deadline(None, deadline, operation="tika-document-parse")
        pool = context.blocking_pool or self._pool
        response, encoding = await _request_tika_document(
            context, self._runtime.endpoint, deadline, pool, representation
        )
        stopped = Event()
        return await run_joined_thread_call(
            _parse_tika_response,
            context,
            response,
            encoding,
            deadline,
            stopped,
            representation == "html",
            on_cancel=stopped.set,
            task_name="tika-document-parse",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )


async def _multipart_chunks(
    chunks: Iterator[bytes], deadline: MonotonicDeadline, pool: BoundedBlockingPool | None
) -> AsyncIterator[bytes]:
    while True:
        chunk = await run_joined_thread_call(
            next,
            chunks,
            b"",
            task_name="tika-upload-read",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        if not chunk:
            return
        yield chunk


async def _request_tika_document(
    context: ParseExecutionContext,
    endpoint: str,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool | None,
    representation: DocumentRepresentation = "text",
) -> tuple[bytearray, str]:
    configuration = serialize_json_compact_stable_strict(
        {"tesseract-ocr-parser": {"language": context.ocr_language}}
    )
    source = await run_joined_thread_call(
        partial(open_binary, context.source_path, mode="rb"),
        task_name="tika-upload-open",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda opened: opened.close(),
    )
    with source:
        encoded = await run_joined_thread_call(
            partial(
                httpx2.Request,
                "POST",
                f"{endpoint}/rmeta/config/{representation}",
                headers={"Accept-Encoding": "identity"},
                files={
                    "file": (
                        os.path.basename(context.source_path),
                        source,
                        "application/octet-stream",
                    ),
                    "config": (None, configuration, "application/json"),
                },
            ),
            task_name="tika-upload-encode",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        if not isinstance(encoded.stream, httpx2.SyncByteStream):
            raise StateError("Tika upload does not have a synchronous multipart stream.")
        async with (
            asyncio.timeout_at(deadline.deadline_monotonic),
            httpx2.AsyncClient(timeout=deadline.remaining_seconds(), trust_env=False) as client,
            client.stream(
                encoded.method,
                encoded.url,
                headers=encoded.headers,
                content=_multipart_chunks(iter(encoded.stream), deadline, pool),
            ) as response,
        ):
            if response.status_code != 200:
                raise StateError(f"Tika parser returned HTTP status {response.status_code}.")
            maximum_bytes = context.maximum_parser_response_bytes
            encoding = response.headers.get("content-encoding", "").strip().lower()
            if maximum_bytes is not None and encoding not in {"", "identity"}:
                raise StateError("Tika returned an unexpected response content encoding.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                raise_if_parse_cancelled(context)
                check_cancellation_deadline(None, deadline, operation="tika-document-parse")
                if maximum_bytes is not None and len(body) + len(chunk) > maximum_bytes:
                    raise PayloadTooLargeError("Document parser response exceeds its byte limit.")
                body.extend(chunk)
            return body, response.encoding or "utf-8"


def _parse_tika_response(
    context: ParseExecutionContext,
    body: bytearray,
    encoding: str,
    deadline: MonotonicDeadline,
    stopped: Event,
    root_content_only: bool = False,
) -> ParsedDocument:
    check_cancellation_deadline(stopped, deadline, operation="tika-document-parse")
    parsed = parse_json_value(body.decode(encoding, errors="replace"), field="tika response")
    if not isinstance(parsed, list):
        raise StateError("Tika parser returned a non-list response.")
    content_parts: list[str] = []
    output_budget = Utf8OutputBudget(
        context.maximum_output_bytes, "Document text exceeds the conversion output limit."
    )
    metadata: dict[str, JSONValue] = {}
    root_metadata_keys_with_values: set[str] = set()
    source_content_type: str | None = None
    extraction_incomplete = False
    for entry_index, entry in enumerate(parsed):
        check_cancellation_deadline(stopped, deadline, operation="tika-document-parse")
        if not is_json_dict(entry):
            raise StateError("Tika parser returned a non-object metadata entry.")
        if entry_index == 0 and isinstance(root_type := entry.get("Content-Type"), str):
            source_content_type = root_type
        content_value = entry.get("X-TIKA:content")
        if (
            (not root_content_only or entry_index == 0)
            and isinstance(content_value, str)
            and (content := content_value.strip())
        ):
            output_budget.add(content, separator_bytes=2 if content_parts else 0)
            content_parts.append(content)
        for key, value in entry.items():
            if key.startswith("X-TIKA:EXCEPTION:") or key.startswith("tk:exception:"):
                if value not in (None, "", [], False):
                    extraction_incomplete = True
            if key != "X-TIKA:content":
                if entry_index == 0 and value not in (None, "", []):
                    root_metadata_keys_with_values.add(key)
                if entry_index == 0 or key not in root_metadata_keys_with_values:
                    metadata[key] = normalize_for_json(value)
    return ParsedDocument(
        content="\n\n".join(content_parts),
        page_count=_parse_page_count(metadata.get("xmpTPg:NPages")),
        metadata=_select_metadata(metadata),
        source_content_type=source_content_type,
        extraction_state=(
            (ExtractionState.DEGRADED if content_parts else ExtractionState.FAILED)
            if extraction_incomplete
            else ExtractionState.COMPLETE
        ),
    )


def _parse_page_count(value: JSONValue | None) -> int | None:
    if not isinstance(value, int | float | str):
        return None
    try:
        return int(float(str(value).strip()))
    except (OverflowError, TypeError, ValueError):
        return None


def _select_metadata(metadata: dict[str, JSONValue]) -> JSONDict | None:
    selected: JSONDict = {}
    key_mapping = {
        "dc:title": "title",
        "dc:creator": "author",
        "dc:subject": "subject",
        "Content-Type": "content_type",
        "Creation-Date": "created",
        "Last-Modified": "modified",
    }
    for tika_key, selected_key in key_mapping.items():
        value = metadata.get(tika_key)
        if value:
            selected[selected_key] = normalize_for_json(value)
    return selected or None
