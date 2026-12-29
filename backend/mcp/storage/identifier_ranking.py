"""SoAI - Exact error code priority for knowledge retrieval [backend/mcp/storage/identifier_ranking.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from collections.abc import Callable

from core.types.json import JSONValue

__all__ = ("identifier_match",)

_CODE = r"(?<![\w-])(?:[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)+|[A-Za-z]{1,8}[0-9]{3,}|0[xX][a-fA-F0-9]{4,})(?![\w-])"


def identifier_match(query: str) -> Callable[[JSONValue], bool] | None:
    codes = {
        match.group().lower()
        for match in re.finditer(_CODE, query)
        if any(character.isdigit() for character in match.group())
    }
    if not codes:
        return None

    def matches(content: JSONValue) -> bool:
        return isinstance(content, str) and any(
            match.group().lower() in codes for match in re.finditer(_CODE, content)
        )

    return matches
