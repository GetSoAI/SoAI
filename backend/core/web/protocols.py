"""SoAI - Web content decoding protocols [backend/core/web/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from charset_normalizer.models import CharsetMatches

__all__ = ("CharsetDetectorProtocol",)


class CharsetDetectorProtocol(Protocol):
    def __call__(self, sequences: bytes | bytearray, /) -> CharsetMatches: ...
