"""SoAI - Browser interaction failure helpers [backend/mcp/tools/browser/interaction_failures.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NoReturn

from playwright.async_api import Error

from core.security.public_text_redaction import (
    PUBLIC_DIAGNOSTIC_TEXT_MAX_LENGTH,
    bound_public_text,
)
from mcp.tools.browser.playwright_error_classification import (
    is_browser_target_lost_error,
    is_execution_context_destroyed_error,
    is_navigation_timeout_error,
)
from mcp.tools.error import MCPToolError

if TYPE_CHECKING:
    from mcp.tools.browser.types import BrowserSessionState

__all__ = (
    "raise_if_dialog_pending",
    "raise_rewritten_interaction_exception",
    "rewrite_interaction_exception",
)

_CALL_PREFIX_PATTERN_TEXT = r"^\w+\.\w+: (?:Error: )?"
_CALL_LOG_OR_STACK_PATTERN_TEXT = r"\n\s*(?:Call log:|at )"


def raise_if_dialog_pending(state: BrowserSessionState, *, tool_name: str) -> None:
    if not state.dialogs:
        return
    dialog = state.dialogs[0]

    raise MCPToolError(
        -32603,
        f"{tool_name} is blocked by a pending {dialog.type} dialog. Call browser_dialog(action='list') and handle it before retrying.",
        {"dialog_id": dialog.dialog_id, "dialog_type": dialog.type},
    )


def _resolve_failure_reason(exception: Error) -> str:
    message = re.split(_CALL_LOG_OR_STACK_PATTERN_TEXT, str(exception), maxsplit=1)[0]
    reason = " ".join(re.sub(_CALL_PREFIX_PATTERN_TEXT, "", message).split())
    return bound_public_text(reason, max_length=PUBLIC_DIAGNOSTIC_TEXT_MAX_LENGTH)


def rewrite_interaction_exception(
    exception: BaseException,
    *,
    tool_name: str,
) -> MCPToolError | None:
    if is_navigation_timeout_error(exception):
        original = str(exception).strip()
        lowered = original.lower()
        if "locator.wait_for" in lowered and "resolved to hidden <option" in lowered:
            return MCPToolError(
                -32603,
                f"{tool_name} timed out waiting for an <option> to be visible. Native <select> options are hidden until the dropdown is opened. Use state='attached' to wait for existence, or interact with the combobox/select before waiting for visibility.",
            )
        if "locator." in lowered:
            return MCPToolError(
                -32603,
                f"{tool_name} timed out ({original}). If the element is inside an iframe, refresh refs with browser_snapshot and ensure you are targeting the correct frame context. If an overlay intercepts pointer events, use browser_snapshot to identify and dismiss it before retrying.",
            )
        return MCPToolError(
            -32603,
            f"{tool_name} timed out. If the page changed, call browser_snapshot again. If a popup may be blocking the page, call browser_dialog(action='list').",
        )
    if not isinstance(exception, Error) or is_browser_target_lost_error(exception):
        return None
    if is_execution_context_destroyed_error(exception):
        return MCPToolError(
            -32603,
            f"{tool_name} could not finish because the page navigated or reloaded in the meantime. Call browser_snapshot to check the current page before retrying.",
        )
    reason = _resolve_failure_reason(exception)
    if "javascript dialog" in reason.lower():
        return MCPToolError(
            -32603,
            f"{tool_name} is blocked by a browser dialog. Call browser_dialog(action='list') and handle it before retrying.",
        )
    return MCPToolError(-32603, f"{tool_name} failed: {reason}") if reason else None


def raise_rewritten_interaction_exception(exception: BaseException, *, tool_name: str) -> NoReturn:
    rewritten = rewrite_interaction_exception(exception, tool_name=tool_name)
    if rewritten is not None:
        raise rewritten from exception
    raise exception
