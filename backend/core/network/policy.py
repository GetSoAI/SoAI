"""SoAI - Outbound URL network policy enforcement [backend/core/network/policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from core.errors.exceptions import ValidationError
from core.network.dns import resolve_host_ips
from core.network.errors import NetworkPolicyDeniedError, NetworkPolicyResolutionError
from core.network.ip import is_disallowed_ip, is_local_network_ip
from core.network.urls import parse_http_url_host_port

if TYPE_CHECKING:
    from ipaddress import IPv4Address, IPv6Address

    from core.network.dns_cache import DnsResolutionCache

__all__ = (
    "enforce_url_local_only_policy",
    "enforce_url_local_only_policy_sync",
    "enforce_url_local_only_policy_ws",
    "enforce_url_network_policy",
    "enforce_url_network_policy_ws",
    "resolve_url_local_only_policy_addresses",
    "resolve_url_network_policy_addresses",
    "select_primary_address",
)


def select_primary_address(addresses: tuple[str, ...]) -> str | None:
    return addresses[0] if addresses else None


async def enforce_url_network_policy(
    url: str,
    *,
    block_private_networks: bool = True,
    dns_timeout_sec: float = 3.0,
    source: str = "network request",
    dns_cache: DnsResolutionCache | None = None,
) -> str | None:
    return select_primary_address(
        await resolve_url_network_policy_addresses(
            url,
            block_private_networks=block_private_networks,
            dns_timeout_sec=dns_timeout_sec,
            source=source,
            dns_cache=dns_cache,
        )
    )


async def resolve_url_network_policy_addresses(
    url: str,
    *,
    block_private_networks: bool = True,
    dns_timeout_sec: float = 3.0,
    source: str = "network request",
    dns_cache: DnsResolutionCache | None = None,
) -> tuple[str, ...]:
    if not block_private_networks:
        return ()
    normalized_host, port = parse_http_url_host_port(url, infer_https=True)
    if normalized_host in {"localhost", "localhost."}:
        raise NetworkPolicyDeniedError(f"Disallowed hostname for {source}: {normalized_host}")
    try:
        ip_literal = ipaddress.ip_address(normalized_host)
    except ValueError:
        ip_literal = None
    if ip_literal is not None:
        if is_disallowed_ip(ip_literal):
            raise NetworkPolicyDeniedError(f"Disallowed IP address for {source}: {normalized_host}")
        return ()
    return await _resolve_allowed_addresses(
        normalized_host,
        port,
        is_allowed=_is_public_network_address,
        dns_timeout_sec=dns_timeout_sec,
        source=source,
        dns_cache=dns_cache,
    )


async def enforce_url_local_only_policy(
    url: str,
    *,
    dns_timeout_sec: float = 3.0,
    source: str = "network request",
    dns_cache: DnsResolutionCache | None = None,
) -> str | None:
    return select_primary_address(
        await resolve_url_local_only_policy_addresses(
            url,
            dns_timeout_sec=dns_timeout_sec,
            source=source,
            dns_cache=dns_cache,
        )
    )


async def resolve_url_local_only_policy_addresses(
    url: str,
    *,
    dns_timeout_sec: float = 3.0,
    source: str = "network request",
    dns_cache: DnsResolutionCache | None = None,
) -> tuple[str, ...]:
    normalized_host, port = parse_http_url_host_port(url, infer_https=True)
    if normalized_host in {"localhost", "localhost."}:
        return ("127.0.0.1",)
    try:
        ip_literal = ipaddress.ip_address(normalized_host)
    except ValueError:
        ip_literal = None
    if ip_literal is not None:
        if not is_local_network_ip(ip_literal):
            raise NetworkPolicyDeniedError(f"Disallowed IP address for {source}: {normalized_host}")
        return (normalized_host,)
    return await _resolve_allowed_addresses(
        normalized_host,
        port,
        is_allowed=is_local_network_ip,
        dns_timeout_sec=dns_timeout_sec,
        source=source,
        dns_cache=dns_cache,
    )


def _is_public_network_address(address: IPv4Address | IPv6Address) -> bool:
    return not is_disallowed_ip(address)


async def _resolve_allowed_addresses(
    normalized_host: str,
    port: int,
    *,
    is_allowed: Callable[[IPv4Address | IPv6Address], bool],
    dns_timeout_sec: float,
    source: str,
    dns_cache: DnsResolutionCache | None,
) -> tuple[str, ...]:
    resolved_ips = await _resolve_policy_host_ips(
        normalized_host,
        port,
        timeout_sec=dns_timeout_sec,
        dns_cache=dns_cache,
    )
    if not resolved_ips:
        raise NetworkPolicyResolutionError(
            f"DNS resolution produced no results for host: {normalized_host}"
        )
    allowed: dict[str, None] = {}
    for resolved_ip_text in resolved_ips:
        try:
            resolved_ip = ipaddress.ip_address(resolved_ip_text)
        except ValueError:
            continue
        if not is_allowed(resolved_ip):
            hint = ""
            if resolved_ip.is_unspecified:
                hint = " (DNS sinkhole/misconfiguration likely; check your resolver configuration)"
            raise NetworkPolicyDeniedError(
                f"Disallowed resolved IP address for {source}: {normalized_host} -> {resolved_ip_text}{hint}",
            )
        allowed[str(resolved_ip)] = None
    if not allowed:
        raise NetworkPolicyResolutionError(
            f"DNS resolution produced no IP addresses for host: {normalized_host}",
        )
    return tuple(allowed)


async def _resolve_policy_host_ips(
    normalized_host: str,
    port: int,
    *,
    timeout_sec: float,
    dns_cache: DnsResolutionCache | None,
) -> tuple[str, ...]:
    try:
        return await resolve_host_ips(
            normalized_host,
            port,
            timeout_sec=timeout_sec,
            dns_cache=dns_cache,
        )
    except ValidationError as exception:
        raise NetworkPolicyResolutionError(exception.message) from exception


def enforce_url_local_only_policy_sync(
    url: str,
    *,
    source: str = "network request",
) -> str | None:
    normalized_host, _port = parse_http_url_host_port(url, infer_https=True)
    if normalized_host in {"localhost", "localhost."}:
        return None
    try:
        ip_literal = ipaddress.ip_address(normalized_host)
    except ValueError:
        ip_literal = None
    if ip_literal is not None:
        if not is_local_network_ip(ip_literal):
            raise NetworkPolicyDeniedError(f"Disallowed IP address for {source}: {normalized_host}")
        return normalized_host
    raise ValidationError(
        f"Hostname requires async pinned DNS validation for {source}: {normalized_host}",
    )


async def enforce_url_network_policy_ws(
    url: str,
    *,
    block_private_networks: bool = True,
    dns_timeout_sec: float = 3.0,
    source: str = "network request",
    dns_cache: DnsResolutionCache | None = None,
) -> str | None:
    if not isinstance(url, str):
        raise ValidationError("URL must be a string.")
    try:
        parsed = urlparse(url)
    except (AttributeError, TypeError, ValueError) as exception:
        raise ValidationError(f"URL is invalid: {exception}") from exception
    scheme = (parsed.scheme or "").lower()
    if not scheme and parsed.netloc:
        scheme = "http"
    if scheme in {"ws", "wss"}:
        mapped_scheme = "https" if scheme == "wss" else "http"
        mapped = parsed._replace(scheme=mapped_scheme).geturl()
        return await enforce_url_network_policy(
            mapped,
            block_private_networks=block_private_networks,
            dns_timeout_sec=dns_timeout_sec,
            source=source,
            dns_cache=dns_cache,
        )
    if scheme in {"http", "https"}:
        return await enforce_url_network_policy(
            url,
            block_private_networks=block_private_networks,
            dns_timeout_sec=dns_timeout_sec,
            source=source,
            dns_cache=dns_cache,
        )
    raise ValidationError(f"URL must use http(s) or ws(s) scheme, got: {scheme!r}.")


async def enforce_url_local_only_policy_ws(
    url: str,
    *,
    dns_timeout_sec: float = 3.0,
    source: str = "network request",
    dns_cache: DnsResolutionCache | None = None,
) -> str | None:
    if not isinstance(url, str):
        raise ValidationError("URL must be a string.")
    try:
        parsed = urlparse(url)
    except (AttributeError, TypeError, ValueError) as exception:
        raise ValidationError(f"URL is invalid: {exception}") from exception
    scheme = (parsed.scheme or "").lower()
    if not scheme and parsed.netloc:
        scheme = "http"
    if scheme in {"ws", "wss"}:
        mapped_scheme = "https" if scheme == "wss" else "http"
        mapped = parsed._replace(scheme=mapped_scheme).geturl()
        return await enforce_url_local_only_policy(
            mapped,
            dns_timeout_sec=dns_timeout_sec,
            source=source,
            dns_cache=dns_cache,
        )
    if scheme in {"http", "https"}:
        return await enforce_url_local_only_policy(
            url,
            dns_timeout_sec=dns_timeout_sec,
            source=source,
            dns_cache=dns_cache,
        )
    raise ValidationError(f"URL must use http(s) or ws(s) scheme, got: {scheme!r}.")
