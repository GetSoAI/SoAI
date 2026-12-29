"""SoAI - MCP tool session owner normalization [backend/mcp/tools/session_owner.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.validation.strings import coerce_optional_trimmed_str

__all__ = ("normalize_tool_session_owner",)


def normalize_tool_session_owner(value: str | None) -> str:
    return coerce_optional_trimmed_str(value) or "default"
