"""SoAI - Shared shell-wait timeout admission policy [backend/core/mcp/shell_wait_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from core.mcp.argument_numbers import parse_timeout_ms_value
from core.validation.requirements import require_positive_int

if TYPE_CHECKING:
    from core.config.protocols import ConfigProtocol
    from core.types.json import JSONValue

__all__ = ("resolve_shell_wait_timeout_ms",)


def resolve_shell_wait_timeout_ms(
    config: ConfigProtocol,
    value: JSONValue,
    *,
    build_error: Callable[[str], Exception],
) -> int:
    maximum = require_positive_int(
        config.get_int("TOOLS.MCP.SHELL.WAIT_MAX_TIMEOUT_MS"),
        name="TOOLS.MCP.SHELL.WAIT_MAX_TIMEOUT_MS",
    )
    default = require_positive_int(
        config.get_int("TOOLS.MCP.SHELL.WAIT_DEFAULT_TIMEOUT_MS"),
        name="TOOLS.MCP.SHELL.WAIT_DEFAULT_TIMEOUT_MS",
    )
    requested = parse_timeout_ms_value(
        value,
        build_error=build_error,
        field_name="timeout_ms",
        allow_none=True,
        allow_zero=False,
    )
    return min(default if requested is None else requested, maximum)
