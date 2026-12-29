"""SoAI - Shell response and activity output budgets [backend/core/terminal/shell_output_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.tool_calls.tool_result_prompt_settings import DEFAULT_TOOL_RESULT_PROMPT_MAX_CHARS
from core.types.json import JSONValue

__all__ = (
    "DEFAULT_SHELL_OUTPUT_CHARS",
    "DEFAULT_SHELL_OUTPUT_PAGE_LINES",
    "MAX_SHELL_OUTPUT_CHARS",
    "MAX_SHELL_OUTPUT_PAGE_LINES",
    "SHELL_ACTIVITY_WINDOW_CHARS",
    "SHELL_ACTIVITY_LONG_LINE_CHARS",
    "SHELL_ACTIVITY_WINDOW_LINES",
    "SHELL_OUTPUT_FLUSH_INTERVAL_MS",
    "resolve_max_output_chars",
)

DEFAULT_SHELL_OUTPUT_CHARS: int = DEFAULT_TOOL_RESULT_PROMPT_MAX_CHARS
DEFAULT_SHELL_OUTPUT_PAGE_LINES: int = 250
MAX_SHELL_OUTPUT_CHARS: int = 50_000
MAX_SHELL_OUTPUT_PAGE_LINES: int = 5_000
SHELL_ACTIVITY_WINDOW_CHARS: int = 250_000
SHELL_ACTIVITY_LONG_LINE_CHARS: int = DEFAULT_SHELL_OUTPUT_CHARS
SHELL_ACTIVITY_WINDOW_LINES: int = 5_000
SHELL_OUTPUT_FLUSH_INTERVAL_MS: int = 250


def resolve_max_output_chars(max_output_tokens: JSONValue) -> int:
    if isinstance(max_output_tokens, bool):
        return DEFAULT_SHELL_OUTPUT_CHARS
    if isinstance(max_output_tokens, int):
        return max(1, min(max_output_tokens * 4, MAX_SHELL_OUTPUT_CHARS))
    if isinstance(max_output_tokens, float) and max_output_tokens.is_integer():
        return max(1, min(int(max_output_tokens) * 4, MAX_SHELL_OUTPUT_CHARS))
    if isinstance(max_output_tokens, str) and max_output_tokens.strip().isdigit():
        return max(1, min(int(max_output_tokens.strip()) * 4, MAX_SHELL_OUTPUT_CHARS))
    return DEFAULT_SHELL_OUTPUT_CHARS
