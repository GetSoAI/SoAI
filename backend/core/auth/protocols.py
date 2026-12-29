"""SoAI - Authentication guard protocol [backend/core/auth/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import Protocol

__all__ = ("AuthGuardProtocol",)


class AuthGuardProtocol(Protocol):

    async def is_throttled(self, identifier: str) -> tuple[bool, int | None]: ...

    async def register_failure(self, identifier: str) -> tuple[bool, int | None]: ...

    async def reset(self, identifier: str) -> None: ...
