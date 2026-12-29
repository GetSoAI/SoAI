"""SoAI - Canonical browser MCP tool name list [backend/core/mcp/browser_tool_names.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "BROWSER_RESEARCH_TOOLS",
    "BROWSER_UTILITY_MCP_TOOLS",
    "PLAN_MODE_BROWSER_UTILITY_MCP_TOOLS",
)

BROWSER_RESEARCH_TOOLS = ("browser_navigate", "browser_snapshot")

BROWSER_UTILITY_MCP_TOOLS: tuple[str, ...] = (
    *BROWSER_RESEARCH_TOOLS,
    "browser_click",
    "browser_hover",
    "browser_type",
    "browser_press_key",
    "browser_select_option",
    "browser_wait_for",
    "browser_scroll",
    "browser_drag",
    "browser_upload_file",
    "browser_eval",
    "browser_screenshot",
    "browser_resize",
    "browser_close",
    "browser_persistence_reset",
    "browser_tabs",
    "browser_console",
    "browser_network",
    "browser_profiles",
    "browser_status",
    "browser_pdf",
    "browser_dialog",
    "browser_downloads",
)

PLAN_MODE_BROWSER_UTILITY_MCP_TOOLS: tuple[str, ...] = (
    *BROWSER_RESEARCH_TOOLS,
    "browser_click",
    "browser_hover",
    "browser_type",
    "browser_press_key",
    "browser_select_option",
    "browser_wait_for",
    "browser_scroll",
    "browser_drag",
    "browser_screenshot",
    "browser_resize",
    "browser_close",
    "browser_tabs",
    "browser_console",
    "browser_network",
    "browser_profiles",
    "browser_status",
    "browser_pdf",
    "browser_dialog",
    "browser_downloads",
)
