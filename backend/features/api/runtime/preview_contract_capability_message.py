"""SoAI - Preview-contract capability system message builder [backend/features/api/runtime/preview_contract_capability_message.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = ("build_preview_contract_capability_system_message",)

_PREVIEW_CAPABILITY_PREFIX = "<soai_preview_capability>"


def build_preview_contract_capability_system_message() -> str:
    lines = [
        _PREVIEW_CAPABILITY_PREFIX,
        "For WebUI previews, put [[preview:<type>:<target>]] in the final answer outside code and tool calls. Use real targets without angle brackets.",
        "Types: absolute_path for a host OS path, virtual_path for a File Explorer path rooted at /, remote_url for an HTTPS URL.",
        "Leave URLs as plain text when the user requests them.",
        "</soai_preview_capability>",
    ]
    return "\n".join(lines)
