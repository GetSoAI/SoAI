"""SoAI - Shared remote asset URL policy validators [backend/webui/manager/remote_asset_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.network.policy import resolve_url_network_policy_addresses
from core.runtime.network_policy import is_offline_mode_enabled, resolve_local_only_url_addresses

if TYPE_CHECKING:
    from core.network.dns_cache import DnsResolutionCache
    from core.network.http_download import URLAddressValidator
    from core.runtime.protocols import RuntimeFlagsViewProtocol

__all__ = ("build_remote_asset_url_validator",)


def build_remote_asset_url_validator(
    *,
    runtime_flags: RuntimeFlagsViewProtocol,
    block_private_networks: bool,
    dns_timeout_sec: float,
    source: str,
    dns_cache: DnsResolutionCache | None = None,
) -> URLAddressValidator:
    async def url_validator(check_url: str) -> tuple[str, ...]:
        addresses = await resolve_local_only_url_addresses(
            runtime_flags,
            check_url,
            source=source,
            dns_cache=dns_cache,
        )
        if is_offline_mode_enabled(runtime_flags):
            return addresses
        if not block_private_networks:
            return ()
        return await resolve_url_network_policy_addresses(
            check_url,
            block_private_networks=True,
            dns_timeout_sec=dns_timeout_sec,
            source=source,
            dns_cache=dns_cache,
        )

    return url_validator
