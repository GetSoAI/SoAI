"""SoAI - Target-level Chromium redirect policy [backend/core/browser/chromium_redirect_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlsplit

from playwright.async_api import Error

from core.browser.chromium_target_transport import (
    ChromiumTargetTransport,
    read_chromium_page_target,
)
from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import SoAIError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.network.redirect_headers import REDIRECT_STATUS_CODES
from core.network.urls import require_absolute_http_url
from core.timing.constants import CONTROL_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from playwright.async_api import BrowserContext, Request, Route

    from core.types.json import JSONDict

__all__ = ("ChromiumRedirectPolicy",)

_REDIRECT_REJECTIONS: tuple[type[Exception], ...] = (SoAIError, ValueError, *RECOVERABLE_EXCEPTIONS)
LOGGER_NAME = "SoAI.core.browser.chromium_redirect_policy"
_OPERATION = "core.browser.chromium_redirect_policy"
OPERATION_CLOSE_CONTEXT = "core.browser.chromium_redirect_policy.close_context"


def _auto_attach(target_type: str) -> JSONDict:
    return {
        "autoAttach": True,
        "waitForDebuggerOnStart": True,
        "flatten": True,
        "filter": [{"type": target_type}, {"exclude": True}],
    }


class ChromiumRedirectPolicy:
    def __init__(self, validate_url: Callable[[str], Awaitable[None]]) -> None:
        self._validate_url = validate_url
        self._context: BrowserContext | None = None
        self._context_id: str | None = None
        self._transport = ChromiumTargetTransport(self._receive, self._transport_disconnected)
        self._ready = False
        self._starting_targets: dict[str, asyncio.Event] = {}
        self._monitored_sessions: set[str] = set()

    async def track_context(self, context: BrowserContext) -> None:
        browser = context.browser
        if browser is None:
            raise ValidationError("Chromium redirect monitoring requires a browser connection.")
        pages = context.pages
        bootstrap_page = pages[0] if pages else await context.new_page()
        try:
            self._context_id, initial_target_id = await read_chromium_page_target(
                context, bootstrap_page
            )
            self._starting_targets[initial_target_id] = asyncio.Event()
            for page in pages[1:]:
                _, target_id = await read_chromium_page_target(context, page)
                self._starting_targets[target_id] = asyncio.Event()
            self._context = context
            context.on("close", self._context_closed)
            try:
                await self._transport.open(browser)
                await self._send("Target.setAutoAttach", _auto_attach("page"))
                async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
                    for ready_event in self._starting_targets.values():
                        await ready_event.wait()
                self._starting_targets.clear()
                self._ready = True
            finally:
                if not self._ready:
                    await cancellation_cleanup(
                        self._transport.close(), retain_resources_until_complete=True
                    )
        finally:
            if not pages:
                await bootstrap_page.close()

    async def _context_closed(self, _context: BrowserContext) -> None:
        self._ready = False
        self._context = None
        await self._transport.close()

    async def _transport_disconnected(self) -> None:
        self._ready = False
        context = self._context
        if context is not None:
            self._context = None
            try:
                await context.close()
            except Error as exception:
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    message="Could not close the browser context after redirect monitoring disconnected.",
                    operation=OPERATION_CLOSE_CONTEXT,
                    level="warning",
                )

    async def continue_request(self, route: Route, _request: Request) -> None:
        if not self._ready:
            raise ValidationError("Browser request could not be monitored for redirects.")
        await route.continue_()

    async def _send(self, method: str, params: JSONDict, *, session_id: str | None = None) -> None:
        async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
            response = await self._transport.send(method, params, session_id=session_id)
        error = response.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if message == "Session with given id not found." and (
                session_id is not None or method == "Target.detachFromTarget"
            ):
                return
            if method.startswith("Fetch.") and (
                session_id not in self._monitored_sessions
                or message in ("Invalid InterceptionId", "Invalid InterceptionId.")
            ):
                return
            raise ValidationError(f"Chromium redirect monitoring command failed: {method}.")

    async def _receive(self, packet: JSONDict) -> None:
        try:
            params = packet.get("params")
            if not isinstance(params, dict):
                return
            method = packet.get("method")
            session_id = packet.get("sessionId")
            if method == "Target.attachedToTarget":
                await self._prepare_target(
                    params, session_id if isinstance(session_id, str) else None
                )
            elif method == "Fetch.requestPaused" and isinstance(session_id, str):
                await self._check_response(session_id, params)
            elif method == "Target.detachedFromTarget":
                detached_session = params.get("sessionId")
                if isinstance(detached_session, str):
                    self._monitored_sessions.discard(detached_session)
        except (Error, SoAIError, TimeoutError) as exception:
            if self._context is not None:
                log_handled_exception(
                    get_logger(LOGGER_NAME),
                    exception,
                    message="Chromium redirect monitoring failed.",
                    operation=_OPERATION,
                    level="warning",
                )
                await self._transport_disconnected()

    async def _prepare_target(self, event: JSONDict, parent_session: str | None) -> None:
        target_info = event.get("targetInfo")
        session_id = event.get("sessionId")
        if not isinstance(target_info, dict) or not isinstance(session_id, str):
            raise ValidationError("Chromium reported an invalid redirect monitoring target.")
        target_id = target_info.get("targetId")
        owns_target = (
            target_info.get("browserContextId") == self._context_id
            if parent_session is None
            else parent_session in self._monitored_sessions
        )
        if owns_target:
            self._monitored_sessions.add(session_id)
            await self._send(
                "Fetch.enable", {"patterns": [{"requestStage": "Response"}]}, session_id=session_id
            )
            await self._send("Target.setAutoAttach", _auto_attach("iframe"), session_id=session_id)
            if isinstance(target_id, str):
                starting = self._starting_targets.get(target_id)
                if starting is not None:
                    starting.set()
        if event.get("waitingForDebugger") is True:
            await self._send("Runtime.runIfWaitingForDebugger", {}, session_id=session_id)
        if not owns_target:
            await self._send("Target.detachFromTarget", {"sessionId": session_id})

    async def _check_response(self, session_id: str, event: JSONDict) -> None:
        request_id = event.get("requestId")
        if not isinstance(request_id, str):
            raise ValidationError("Chromium did not identify a monitored response.")
        try:
            status = event.get("responseStatusCode")
            if isinstance(status, int) and status in REDIRECT_STATUS_CODES:
                redirect_url = _redirect_destination(event)
                if redirect_url is not None:
                    await self._validate_url(redirect_url)
        except _REDIRECT_REJECTIONS:
            await self._send(
                "Fetch.failRequest",
                {"requestId": request_id, "errorReason": "BlockedByClient"},
                session_id=session_id,
            )
            return
        await self._send("Fetch.continueResponse", {"requestId": request_id}, session_id=session_id)


def _redirect_destination(event: JSONDict) -> str | None:
    headers = event.get("responseHeaders")
    if not isinstance(headers, list):
        raise ValidationError("Chromium did not report redirect headers.")
    locations = [
        header.get("value")
        for header in headers
        if isinstance(header, dict)
        and isinstance(header_name := header.get("name"), str)
        and header_name.lower() == "location"
    ]
    if not locations:
        return None
    location = locations[0]
    if len(locations) != 1 or not isinstance(location, str):
        raise ValidationError("Browser redirect Location is ambiguous.")
    location = location.strip(" ")
    if (
        not location
        or location.startswith("///")
        or "\\" in location
        or any(ord(character) < 32 or ord(character) == 127 for character in location)
    ):
        raise ValidationError("Browser redirect Location is invalid.")
    request = event.get("request")
    current_url = request.get("url") if isinstance(request, dict) else None
    if not isinstance(current_url, str):
        raise ValidationError("Chromium did not report the redirect source URL.")
    location_parts = urlsplit(location)
    if location_parts.scheme and not location_parts.netloc:
        raise ValidationError("Browser redirect absolute URL is missing its network location.")
    destination = require_absolute_http_url(urljoin(current_url, location))
    if "%" in urlsplit(destination).netloc:
        raise ValidationError("Browser redirect authority is ambiguous.")
    return destination
