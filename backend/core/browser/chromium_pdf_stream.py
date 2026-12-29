"""SoAI - Read Chromium PDF output as bounded chunks [backend/core/browser/chromium_pdf_stream.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from sys import exception
from typing import TYPE_CHECKING

from core.browser.playwright_cleanup import (
    await_playwright_caller_cleanup,
    finish_playwright_close_stage,
)
from core.errors.exceptions import StateError
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.serialization.base64_values import decode_base64_ascii
from core.timing.constants import CONTROL_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from playwright.async_api import BrowserContext, Page

    from core.browser.protocols import ChromiumCDPSessionProtocol
    from core.concurrency.deadlines import MonotonicDeadline
    from core.types.json import JSONDict

__all__ = ("stream_chromium_pdf",)


async def stream_chromium_pdf(
    browser_context: BrowserContext,
    page: Page,
    *,
    settings: JSONDict,
    sink: Callable[[bytes], Awaitable[None]],
    deadline: MonotonicDeadline,
) -> None:
    async with asyncio.timeout_at(deadline.deadline_monotonic):
        session = await browser_context.new_cdp_session(page)
    try:
        await _stream_pdf_from_session(session, settings, sink, deadline)
    finally:
        await finish_playwright_close_stage(
            await_playwright_caller_cleanup(session.detach()),
            exception(),
            already_reported_failure=lambda: None,
            cleanup_action="Detach Chromium PDF session",
        )


async def _stream_pdf_from_session(
    session: ChromiumCDPSessionProtocol,
    settings: JSONDict,
    sink: Callable[[bytes], Awaitable[None]],
    deadline: MonotonicDeadline,
) -> None:
    async with asyncio.timeout_at(deadline.deadline_monotonic):
        result = await session.send(
            "Page.printToPDF", settings | {"transferMode": "ReturnAsStream"}
        )
    stream = result.get("stream")
    if not isinstance(stream, str) or not stream:
        raise StateError("Chromium did not return a PDF stream.")
    try:
        while True:
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                result = await session.send(
                    "IO.read", {"handle": stream, "size": STAGED_TRANSFER_CHUNK_SIZE}
                )
            data, end = result.get("data"), result.get("eof")
            if not isinstance(data, str) or not isinstance(end, bool):
                raise StateError("Chromium returned an invalid PDF stream response.")
            if len(data) > 4 * ((STAGED_TRANSFER_CHUNK_SIZE + 2) // 3):
                raise StateError("Chromium exceeded the PDF stream chunk size.")
            if data:
                if result.get("base64Encoded") is not True:
                    raise StateError("Chromium returned a non-binary PDF stream chunk.")
                decoded = decode_base64_ascii(
                    data, error_message="Chromium returned malformed PDF stream bytes."
                )
                if len(decoded) > STAGED_TRANSFER_CHUNK_SIZE:
                    raise StateError("Chromium exceeded the PDF stream chunk size.")
                await sink(decoded)
            elif not end:
                raise StateError("Chromium PDF streaming made no progress.")
            if end:
                return
    finally:
        await finish_playwright_close_stage(
            await_playwright_caller_cleanup(_close_stream(session, stream)),
            exception(),
            already_reported_failure=lambda: None,
            cleanup_action="Close Chromium PDF stream",
        )


async def _close_stream(session: ChromiumCDPSessionProtocol, stream: str) -> None:
    async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
        await session.send("IO.close", {"handle": stream})
