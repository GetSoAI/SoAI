"""SoAI - Website favicon resolution for WebUI previews [backend/webui/manager/media_preview_favicon_service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx2
from anyio import CapacityLimiter, WouldBlock
from bs4 import BeautifulSoup

from core.concurrency.bounded_blocking import BoundedBlockingPool, admit_bounded_blocking_call
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.concurrency.ttl_cache import TTLCache, TTLCacheDependencies
from core.di.validation import require_dependencies
from core.errors.exceptions import NotFoundError, ServiceUnavailableError, ValidationError
from core.files.content_types import content_type_is_html, resolve_content_type_charset
from core.network.dns_cache import DnsResolutionCache
from core.network.errors import (
    HTTPDownloadRedirectError,
    HTTPReadUnavailableError,
    NetworkPolicyDeniedError,
    NetworkPolicyResolutionError,
)
from core.network.policy import resolve_url_network_policy_addresses
from core.network.urls import require_absolute_http_url
from core.runtime.network_policy import require_online_mode
from core.runtime.protocols import RuntimeFlagsViewProtocol
from core.timing.retry_backoff import parse_retry_after_seconds
from core.web.html_metadata import extract_html_icon_links
from webui.manager.media_preview_favicon_image import FAVICON_MAX_BYTES, prepare_favicon_png
from webui.manager.media_preview_fetcher import BoundedFetchResult, BoundedMediaFetcher

__all__ = ("FaviconService", "FaviconServiceDependencies")

_SOURCE = "website favicon"
_CACHE_WINDOW_SECONDS = 3600
_ICON_ACCEPT = "image/*,*/*;q=0.1"


@dataclass(frozen=True, slots=True)
class FaviconServiceDependencies:
    fetcher: BoundedMediaFetcher
    dns_cache: DnsResolutionCache
    locks: AsyncLockRegistryProtocol[str]
    worker_pool: BoundedBlockingPool

    def __post_init__(self) -> None:
        require_dependencies(
            owner="FaviconServiceDependencies",
            fetcher=self.fetcher,
            dns_cache=self.dns_cache,
            locks=self.locks,
            worker_pool=self.worker_pool,
        )


@dataclass(frozen=True, slots=True)
class FaviconCacheEntry:
    png: bytes | None
    expires: MonotonicDeadline
    temporary: bool = False

    def read(self) -> bytes:
        if self.png is not None:
            return self.png
        if self.temporary:
            raise ServiceUnavailableError("Website favicon is temporarily unavailable.")
        raise NotFoundError("Website favicon was not found.")


def _parse_web_url(value: str, *, origin_only: bool = False) -> httpx2.URL:
    if "\\" in value or any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValidationError("Website favicon URL is invalid.")
    try:
        normalized = require_absolute_http_url(value)
        parsed = urlsplit(normalized)
        if "@" in parsed.netloc or (
            origin_only and (parsed.path not in {"", "/"} or "?" in normalized or "#" in normalized)
        ):
            raise ValidationError(
                "Website favicon requires a URL without credentials or an origin without URL details."
            )
        return httpx2.URL(normalized).copy_with(fragment=None)
    except (httpx2.InvalidURL, ValueError) as exception:
        raise ValidationError("Website favicon URL is invalid.") from exception


def _resolve_icon_link(base_url: str, reference: str) -> str | None:
    if not reference or "\\" in reference:
        return None
    try:
        return str(_parse_web_url(urljoin(base_url, reference)))
    except (ValidationError, ValueError):
        return None


def _read_homepage_icons(homepage: BoundedFetchResult, conventional_icon: str) -> tuple[str, ...]:
    decoded = homepage.payload_bytes.decode(
        resolve_content_type_charset(homepage.content_type), errors="replace"
    )
    base_href, references = extract_html_icon_links(BeautifulSoup(decoded, "html.parser"))
    base_url = _resolve_icon_link(homepage.final_url, base_href) or homepage.final_url
    candidates: list[str] = []
    for reference in references:
        candidate = _resolve_icon_link(base_url, reference)
        if candidate and candidate != conventional_icon and candidate not in candidates:
            if urlsplit(candidate).path.lower().endswith(".svg"):
                continue
            candidates.append(candidate)
            if len(candidates) == 2:
                break
    return tuple(candidates)


class FaviconService:
    def __init__(self, deps: FaviconServiceDependencies) -> None:
        self._deps = deps
        self._cache: TTLCache[str, FaviconCacheEntry] = TTLCache(
            TTLCacheDependencies(ttl_seconds=_CACHE_WINDOW_SECONDS, max_size=512)
        )
        self._cold_requests = CapacityLimiter(32)
        self._lookups = asyncio.Semaphore(8)
        self._worker = asyncio.BoundedSemaphore(1)

    async def get_favicon(
        self, http_client: httpx2.AsyncClient, runtime_flags: RuntimeFlagsViewProtocol, origin: str
    ) -> bytes:
        require_online_mode(runtime_flags, source=_SOURCE)
        key = str(_parse_web_url(origin, origin_only=True).copy_with(path="/"))
        cached = self._read_cache(key)
        if cached is not None:
            return cached.read()

        deadline = deadline_after(12)
        try:
            self._cold_requests.acquire_nowait()
        except WouldBlock as exception:
            raise ServiceUnavailableError("Website favicon lookup is busy.") from exception
        try:
            async with asyncio.timeout(deadline.remaining_seconds()):
                async with self._deps.locks.lock(key):
                    require_online_mode(runtime_flags, source=_SOURCE)
                    cached = self._read_cache(key)
                    if cached is not None:
                        return cached.read()
                    async with self._lookups:
                        entry = await self._discover(http_client, runtime_flags, key, deadline)
                    require_online_mode(runtime_flags, source=_SOURCE)
                    if deadline.expired():
                        raise TimeoutError
                    self._cache.put(key, entry)
                    return entry.read()
        except TimeoutError as exception:
            raise ServiceUnavailableError("Website favicon lookup timed out.") from exception
        finally:
            self._cold_requests.release()

    def _read_cache(self, key: str) -> FaviconCacheEntry | None:
        entry = self._cache.get(key)
        return entry if entry is not None and not entry.expires.expired() else None

    async def _run_worker[**Arguments, Result](
        self,
        deadline: MonotonicDeadline,
        work: Callable[Arguments, Result],
        *arguments: Arguments.args,
        **options: Arguments.kwargs,
    ) -> Result:
        await self._worker.acquire()
        worker_owns_permit = False
        try:
            submitted = await admit_bounded_blocking_call(
                self._deps.worker_pool, lambda: work(*arguments, **options), deadline=deadline
            )
            submitted.add_done_callback(lambda completed: self._worker.release())
            worker_owns_permit = True
        finally:
            if not worker_owns_permit:
                self._worker.release()
        return await asyncio.shield(submitted)

    async def _discover(
        self,
        http_client: httpx2.AsyncClient,
        runtime_flags: RuntimeFlagsViewProtocol,
        root_url: str,
        deadline: MonotonicDeadline,
    ) -> FaviconCacheEntry:
        retry_after = 0
        discovery_deferred = False

        async def validate_public_url(request_url: httpx2.URL) -> tuple[str, ...]:
            require_online_mode(runtime_flags, source=_SOURCE)
            if request_url.userinfo:
                raise NetworkPolicyDeniedError("Website favicon URL used credentials.")
            addresses = await resolve_url_network_policy_addresses(
                str(request_url), dns_cache=self._deps.dns_cache, source=_SOURCE
            )
            require_online_mode(runtime_flags, source=_SOURCE)
            return addresses

        async def fetch(url: str, accept: str) -> BoundedFetchResult | None:
            nonlocal retry_after, discovery_deferred
            try:
                async with asyncio.timeout(min(3, deadline.remaining_seconds())):
                    return await self._deps.fetcher.fetch_public_asset(
                        http_client,
                        url,
                        runtime_flags,
                        validate_url=validate_public_url,
                        max_bytes=FAVICON_MAX_BYTES,
                        timeout=3,
                        accept=accept,
                    )
            except httpx2.HTTPStatusError as exception:
                status = exception.response.status_code
                if status not in {404, 410}:
                    upstream_delay = parse_retry_after_seconds(
                        exception.response.headers.get("Retry-After"), round_up=True
                    )
                    retry_after = max(retry_after, 10, upstream_delay)
                    discovery_deferred = status == 429 or upstream_delay > 0
            except (
                httpx2.RequestError,
                httpx2.InvalidURL,
                TimeoutError,
                HTTPReadUnavailableError,
                HTTPDownloadRedirectError,
                NetworkPolicyResolutionError,
            ):
                retry_after = max(retry_after, 10)
            return None

        async def read_icon(url: str) -> bytes | None:
            candidate = await fetch(url, _ICON_ACCEPT)
            if (
                candidate is None
                or candidate.truncated
                or content_type_is_html(candidate.content_type)
            ):
                return None
            return await self._run_worker(deadline, prepare_favicon_png, candidate.payload_bytes)

        conventional_icon = urljoin(root_url, "/favicon.ico")
        png = await read_icon(conventional_icon)
        if png is None and not discovery_deferred:
            homepage = await fetch(root_url, "text/html,application/xhtml+xml")
            if homepage is not None and content_type_is_html(homepage.content_type):
                candidates = await self._run_worker(
                    deadline, _read_homepage_icons, homepage, conventional_icon
                )
                for candidate in candidates:
                    png = await read_icon(candidate)
                    if png is not None or discovery_deferred:
                        break
                if homepage.truncated and png is None:
                    retry_after = max(retry_after, 10)
        if png is not None:
            return FaviconCacheEntry(png, deadline_after(_CACHE_WINDOW_SECONDS))
        if retry_after:
            return FaviconCacheEntry(
                None, deadline_after(min(retry_after, _CACHE_WINDOW_SECONDS)), temporary=True
            )
        return FaviconCacheEntry(None, deadline_after(60))
