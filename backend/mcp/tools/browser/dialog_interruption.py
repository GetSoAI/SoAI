"""SoAI - Browser actions interrupted by a page dialog [backend/mcp/tools/browser/dialog_interruption.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.wait_race import wait_for_awaitable_or_event

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from playwright.async_api import Dialog, Page

    from core.concurrency.wait_race import WaitRaceResult
    from core.types.json import JSONValue
    from mcp.tools.browser.types import BrowserSessionState

__all__ = (
    "pending_dialogs_to_dicts",
    "run_until_dialog",
)


async def run_until_dialog[T](page: Page, action: Coroutine[None, None, T]) -> WaitRaceResult[T]:
    dialog_opened = asyncio.Event()

    def _on_dialog(_dialog: Dialog) -> None:
        dialog_opened.set()

    page.on("dialog", _on_dialog)
    try:
        return await wait_for_awaitable_or_event(action, dialog_opened)
    finally:
        page.remove_listener("dialog", _on_dialog)


def pending_dialogs_to_dicts(state: BrowserSessionState) -> list[JSONValue]:
    return [
        {
            "dialog_id": item.dialog_id,
            "type": item.type,
            "message": item.message,
            "default_value": item.default_value,
        }
        for item in state.dialogs
    ]
