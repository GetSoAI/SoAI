"""SoAI - MCP utility tool definition: vault_login_request [backend/mcp/tools/utility_tool_definitions/vault_login_request.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from mcp.tools.icons import ICON_LOCK
from mcp.tools.utility_tool_definitions.browser_session_params import (
    build_browser_session_param_properties,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_vault_login_request_tool_definitions",)


def build_vault_login_request_tool_definitions() -> dict[str, JSONDict]:
    return {
        "vault_login_request": {
            "title": "Vault Prompt Login",
            "description": (
                "Request login credentials for the active HTTP(S) browser page. Supply a URL on "
                "the same origin. Requires approval. Returns a scoped secret_handle and optional saved "
                "credential ID."
            ),
            "icons": [build_tool_icon_entry(ICON_LOCK)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The active browser page URL; it must match the current page origin.",
                    },
                    "label_suggestion": {
                        "type": "string",
                        "description": "Optional label suggestion prefilled in the WebUI save-to-vault field.",
                    },
                    **build_browser_session_param_properties(),
                },
                "required": ["url"],
            },
            "output_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "secret_handle": {"type": "string"},
                    "scope": {"type": "object"},
                    "saved": {"type": "boolean"},
                    "credential_id": {"type": ["string", "null"]},
                },
                "required": ["secret_handle", "scope", "saved", "credential_id"],
            },
            "annotations": build_tool_annotation_flags(
                read_only=False,
                destructive=False,
                idempotent=False,
                open_world=False,
                requires_approval=True,
            ),
        },
    }
