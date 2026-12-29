"""SoAI - Browser session ownership contracts [backend/core/browser/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.types.json import JSONDict

__all__ = ("ChromiumCDPSessionProtocol", "PlaywrightScopeTaskProtocol")


class ChromiumCDPSessionProtocol(Protocol):
    async def send(self, method: str, params: JSONDict) -> JSONDict: ...

    async def detach(self) -> None: ...

    def on(self, event: str, callback: Callable[[JSONDict], Awaitable[None]], /) -> None: ...


class PlaywrightScopeTaskProtocol(Protocol):
    def done(self) -> bool: ...
