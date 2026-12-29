"""SoAI - UTF-8 output accounting for text producers [backend/core/text/utf8_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import PayloadTooLargeError

__all__ = ("Utf8OutputBudget",)


@dataclass(slots=True)
class Utf8OutputBudget:
    maximum_bytes: int | None
    limit_message: str
    used_bytes: int = 0

    def add(self, text: str, *, separator_bytes: int = 0) -> None:
        if self.maximum_bytes is None:
            return
        self.used_bytes += len(text.encode("utf-8")) + separator_bytes
        if self.used_bytes > self.maximum_bytes:
            raise PayloadTooLargeError(self.limit_message)

    def append(self, parts: list[str], text: str, *, separator: str) -> None:
        self.add(text, separator_bytes=len(separator.encode("utf-8")) if parts else 0)
        parts.append(text)
