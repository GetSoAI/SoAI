"""SoAI - MCP shared private-network egress resolution for outbound tool URLs [backend/mcp/tools/private_egress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlparse

from core.config.numeric_lenient import coerce_lenient_bounded_float
from core.errors.exceptions import ValidationError
from core.network.http_transport import build_pinned_host_extensions
from core.network.policy import resolve_url_network_policy_addresses
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC, LOCAL_IO_TIMEOUT_SEC, MODERATE_DELAY_SEC
from mcp.tools.offline_policy import is_offline_mode_enabled, require_url_allowed_when_offline

if TYPE_CHECKING:
    from core.config.numeric_lenient import NumericCoercible
    from core.runtime.protocols import RuntimeFlagsViewProtocol

__all__ = ("resolve_outbound_tool_request_extensions", "resolve_private_egress_addresses")


async def resolve_private_egress_addresses(
    *,
    url: str,
    egress_blocking_enabled: bool,
    offline_mode_enabled: bool,
    dns_timeout_value: NumericCoercible | None,
    source: str,
) -> tuple[str, ...]:
    if not egress_blocking_enabled or offline_mode_enabled:
        return ()
    dns_timeout_sec = coerce_lenient_bounded_float(
        dns_timeout_value,
        default=float(LOCAL_IO_TIMEOUT_SEC),
        minimum=MODERATE_DELAY_SEC,
        maximum=float(INTERACTIVE_TIMEOUT_SEC),
    )
    return await resolve_url_network_policy_addresses(
        url,
        block_private_networks=True,
        dns_timeout_sec=dns_timeout_sec,
        source=source,
    )


async def resolve_outbound_tool_request_extensions(
    runtime_flags: RuntimeFlagsViewProtocol,
    *,
    url: str,
    tool_name: str,
    capability: str,
    egress_blocking_enabled: bool,
    dns_timeout_value: NumericCoercible | None,
    source: str,
) -> dict[str, str] | None:
    offline_addresses = await require_url_allowed_when_offline(
        runtime_flags,
        tool_name=tool_name,
        url=url,
        capability=capability,
    )
    egress_addresses = await resolve_private_egress_addresses(
        url=url,
        egress_blocking_enabled=egress_blocking_enabled,
        offline_mode_enabled=is_offline_mode_enabled(runtime_flags),
        dns_timeout_value=dns_timeout_value,
        source=source,
    )
    addresses = egress_addresses or offline_addresses
    if not addresses:
        return None
    original_host = urlparse(url).hostname
    if not original_host:
        raise ValidationError("URL must include a hostname.")
    return build_pinned_host_extensions(addresses, original_host)
