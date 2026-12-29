"""SoAI - Isolated Chromium flattened target transport [backend/core/browser/chromium_target_transport.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from playwright.async_api import Error

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import ValidationError
from core.logging.trace import get_logger
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.timing.constants import CONTROL_TIMEOUT_SEC

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from playwright.async_api import Browser, BrowserContext, Page

    from core.browser.protocols import ChromiumCDPSessionProtocol
    from core.types.json import JSONDict

__all__ = ("ChromiumTargetTransport", "read_chromium_page_target")


LOGGER_NAME = "SoAI.core.browser.chromium_target_transport"
OPERATION_CLOSE_RESOURCE = "core.browser.chromium_target_transport.close_resource"


def _identifier(payload: JSONDict, field: str) -> str:
    found = payload.get(field)
    if not isinstance(found, str) or not found:
        raise ValidationError("Chromium did not identify the requested debugging target.")
    return found


async def _target_info(session: ChromiumCDPSessionProtocol) -> tuple[str, str]:
    async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
        result = await session.send("Target.getTargetInfo", {})
    info = result.get("targetInfo")
    if not isinstance(info, dict):
        raise ValidationError("Chromium did not report its debugging target.")
    return _identifier(info, "browserContextId"), _identifier(info, "targetId")


async def read_chromium_page_target(context: BrowserContext, page: Page) -> tuple[str, str]:
    session = await context.new_cdp_session(page)
    try:
        return await _target_info(session)
    finally:
        await session.detach()


async def _close_target_resource(cleanup: Awaitable[None], *, resource: str) -> None:
    try:
        await cleanup
    except Error as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Could not close the Chromium redirect monitoring resource.",
            operation=OPERATION_CLOSE_RESOURCE,
            details={"resource": resource},
            level="warning",
        )


class ChromiumTargetTransport:
    def __init__(
        self,
        on_event: Callable[[JSONDict], Awaitable[None]],
        on_disconnect: Callable[[], Awaitable[None]],
    ) -> None:
        self._on_event = on_event
        self._on_disconnect = on_disconnect
        self._context: BrowserContext | None = None
        self._session: ChromiumCDPSessionProtocol | None = None
        self._control_session_id: str | None = None
        self._pending: dict[int, asyncio.Future[JSONDict]] = {}
        self._next_command_id = 0

    async def open(self, browser: Browser) -> None:
        context = await browser.new_context(
            offline=True, accept_downloads=False, service_workers="block"
        )
        self._context = context
        opened = False
        try:
            page = await context.new_page()
            try:
                context_id, _ = await read_chromium_page_target(context, page)
                await self._open_hidden_target(await browser.new_browser_cdp_session(), context_id)
            finally:
                await page.close()
            opened = True
        finally:
            if not opened:
                await cancellation_cleanup(self.close(), retain_resources_until_complete=True)

    async def _open_hidden_target(
        self, session: ChromiumCDPSessionProtocol, context_id: str
    ) -> None:
        self._session = session
        async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
            target_id = _identifier(
                await session.send(
                    "Target.createTarget",
                    {
                        "url": "about:blank",
                        "browserContextId": context_id,
                        "hidden": True,
                        "background": True,
                    },
                ),
                "targetId",
            )
            self._control_session_id = _identifier(
                await session.send(
                    "Target.attachToTarget", {"targetId": target_id, "flatten": False}
                ),
                "sessionId",
            )
            session.on("Target.receivedMessageFromTarget", self._receive_control)
            session.on("Target.detachedFromTarget", self._target_detached)
            await session.send(
                "Target.exposeDevToolsProtocol",
                {"targetId": target_id, "bindingName": "soaiRedirectProtocol"},
            )
            await self._control_command("Runtime.addBinding", {"name": "soaiReceiveRedirectPacket"})
            await self._control_command(
                "Runtime.evaluate",
                {
                    "expression": "soaiRedirectProtocol.onmessage = (packet) => { if (typeof packet === 'string') soaiReceiveRedirectPacket(packet); }"
                },
            )

    async def close(self) -> None:
        context, self._context = self._context, None
        session, self._session = self._session, None
        self._control_session_id = None
        for receipt in self._pending.values():
            if not receipt.done():
                receipt.cancel()
        try:
            if context is not None:
                await _close_target_resource(context.close(), resource="context")
        finally:
            if session is not None:
                await _close_target_resource(session.detach(), resource="CDP session")

    def _new_command(self, method: str, params: JSONDict) -> tuple[int, JSONDict]:
        self._next_command_id += 1
        command_id = self._next_command_id
        self._pending[command_id] = asyncio.get_running_loop().create_future()
        return command_id, {"id": command_id, "method": method, "params": params}

    async def send(
        self, method: str, params: JSONDict, *, session_id: str | None = None
    ) -> JSONDict:
        command_id, packet = self._new_command(method, params)
        if session_id is not None:
            packet["sessionId"] = session_id
        serialized = serialize_json_compact_stable(serialize_json_compact_stable(packet))
        expression = f"soaiRedirectProtocol.send({serialized})"
        try:
            await self._control_command("Runtime.evaluate", {"expression": expression})
            return await self._pending[command_id]
        finally:
            self._pending.pop(command_id, None)

    async def _control_command(self, method: str, params: JSONDict) -> None:
        session = self._session
        target = self._control_session_id
        if session is None or target is None:
            raise ValidationError("Chromium redirect monitoring disconnected.")
        command_id, packet = self._new_command(method, params)
        try:
            async with asyncio.timeout(CONTROL_TIMEOUT_SEC):
                await session.send(
                    "Target.sendMessageToTarget",
                    {"sessionId": target, "message": serialize_json_compact_stable(packet)},
                )
                result = await self._pending[command_id]
            payload = result.get("result")
            if "error" in result or isinstance(payload, dict) and "exceptionDetails" in payload:
                raise ValidationError(f"Chromium redirect monitoring transport failed: {method}.")
        finally:
            self._pending.pop(command_id, None)

    def _deliver_reply(self, packet: JSONDict) -> bool:
        command_id = packet.get("id")
        if not isinstance(command_id, int):
            return False
        receipt = self._pending.get(command_id)
        if receipt is not None and not receipt.done():
            receipt.set_result(packet)
        return True

    async def _receive_control(self, event: JSONDict) -> None:
        if event.get("sessionId") != self._control_session_id:
            return
        message = event.get("message")
        if not isinstance(message, str):
            return
        try:
            packet = parse_json_dict(message, field="Chromium monitoring control message")
            if self._deliver_reply(packet) or packet.get("method") != "Runtime.bindingCalled":
                return
            params = packet.get("params")
            if not isinstance(params, dict) or params.get("name") != "soaiReceiveRedirectPacket":
                return
            payload = _identifier(params, "payload")
            event_packet = parse_json_dict(payload, field="Chromium monitoring target message")
        except ValidationError:
            await self._on_disconnect()
            return
        if not self._deliver_reply(event_packet):
            await self._on_event(event_packet)

    async def _target_detached(self, event: JSONDict) -> None:
        if (
            self._control_session_id is not None
            and event.get("sessionId") == self._control_session_id
        ):
            await self._on_disconnect()
