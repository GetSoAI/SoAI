"""SoAI - Headless Chromium HTML to PDF renderer [backend/core/browser/html_pdf_renderer.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from urllib.request import url2pathname

from playwright.async_api import Error, Route

from core.bootstrap.playwright_browser_state import (
    is_expected_chromium_installed,
    managed_chromium_launch_timeout_ms,
)
from core.bootstrap.runtime_directories import ensure_runtime_directory_environment
from core.browser.chromium_pdf_stream import stream_chromium_pdf
from core.browser.playwright_cleanup import (
    await_playwright_caller_cleanup,
    finish_playwright_close_stage,
)
from core.browser.playwright_driver_errors import (
    classify_playwright_driver_connection_closed_exception,
)
from core.browser.playwright_lifecycle import managed_playwright
from core.browser.playwright_session_resources import PlaywrightSessionResources
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.cancellation import raise_cancelled_error
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ServiceUnavailableError, SoAITimeoutError, ValidationError
from core.errors.external_service_exception import ExternalServiceError
from core.files.path_policy import is_path_inside_directory
from core.filesystem.open_files import open_text
from core.logging.trace import get_logger
from core.meta.paths import get_repo_root

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline

    type PdfChunkSink = Callable[[bytes], Awaitable[None]]

__all__ = (
    "HtmlPdfRenderRequest",
    "PdfBrowserUnavailableError",
    "require_pdf_browser_ready",
    "render_html_file_to_pdf",
)

LOGGER_NAME = "SoAI.core.browser.html_pdf_renderer"
OPERATION_RENDER = "core.browser.html_pdf_renderer.render"
_PDF_MARGIN_TOP_MM = 18
_PDF_MARGIN_RIGHT_MM = 14
_PDF_MARGIN_BOTTOM_MM = 16
_PDF_MARGIN_LEFT_MM = 14
_MILLIMETERS_PER_INCH = 25.4
_A4_WIDTH_MM = 210
_A4_HEIGHT_MM = 297


class PdfBrowserUnavailableError(ServiceUnavailableError):
    code: str | int = "pdf_browser_unavailable"


@dataclass(frozen=True, slots=True)
class HtmlPdfRenderRequest:
    html_path: str
    stylesheet_path: str | None
    asset_root: str | None
    header_template: str
    footer_template: str
    timeout_sec: float
    self_contained_html: str | None = None


def _insert_stylesheet(document_html: str, stylesheet_path: str) -> str:
    head_close = document_html.lower().find("</head>")
    if head_close < 0:
        raise ValidationError("PDF export HTML document is missing a head element.")
    with open_text(stylesheet_path, mode="r", encoding="utf-8", errors="strict") as handle:
        stylesheet = handle.read()
    if "</style" in stylesheet.lower():
        raise ValidationError("PDF render stylesheet contains a closing style tag.")
    return f"{document_html[:head_close]}<style>{stylesheet}</style>{document_html[head_close:]}"


def _resolve_launch_args() -> list[str]:
    if os.name == "nt":
        return []
    try:
        if os.geteuid() == 0:
            return ["--no-sandbox"]
    except AttributeError:
        return []
    except OSError:
        return []
    return []


def _is_pdf_browser_ready() -> bool:
    repo_root = get_repo_root()
    try:
        runtime_environment = ensure_runtime_directory_environment(repo_root)
    except OSError:
        return False
    return is_expected_chromium_installed(
        browsers_path=runtime_environment.playwright_browsers_path,
    )


async def require_pdf_browser_ready() -> None:
    if await asyncio.to_thread(_is_pdf_browser_ready):
        return
    raise PdfBrowserUnavailableError(
        "PDF export browser runtime is unavailable.",
        operation="core.browser.html_pdf_renderer.require_browser",
    )


def _is_contained_path(candidate: str, allowed_roots: tuple[str, ...]) -> bool:
    return any(
        is_path_inside_directory(os.path.realpath(root), candidate) for root in allowed_roots
    )


def _is_allowed_file_request(request_url: str, allowed_roots: tuple[str, ...]) -> bool:
    parsed = urlparse(request_url)
    if parsed.scheme != "file":
        return False
    return _is_contained_path(os.path.realpath(url2pathname(parsed.path)), allowed_roots)


def _require_allowed_file(path: str, allowed_roots: tuple[str, ...], message: str) -> str:
    candidate = os.path.realpath(path)
    if not _is_contained_path(candidate, allowed_roots):
        raise ValidationError(message)
    if not os.path.isfile(candidate):
        raise ValidationError(message)
    return candidate


async def _block_untrusted_request(route: Route, allowed_roots: tuple[str, ...]) -> None:
    request_url = route.request.url
    if request_url.startswith("data:") or request_url.startswith("about:"):
        await route.continue_()
        return
    if _is_allowed_file_request(request_url, allowed_roots):
        await route.continue_()
        return
    await route.abort()


def _prepare_render_input(request: HtmlPdfRenderRequest) -> tuple[str, tuple[str, ...]]:
    if request.self_contained_html is not None:
        return request.self_contained_html, ()
    if not os.path.isfile(request.html_path):
        raise ValidationError("HTML export file is missing.")
    document_root = os.path.dirname(os.path.realpath(request.html_path))
    allowed_roots = (
        (document_root,) if request.asset_root is None else (document_root, request.asset_root)
    )
    with open_text(request.html_path, mode="r", encoding="utf-8", errors="strict") as handle:
        document_html = handle.read()
    if request.stylesheet_path is not None:
        stylesheet_path = _require_allowed_file(
            request.stylesheet_path, allowed_roots, "PDF render stylesheet is missing."
        )
        document_html = _insert_stylesheet(document_html, stylesheet_path)
    return document_html, allowed_roots


async def _render_once(
    request: HtmlPdfRenderRequest,
    playwright_sessions: PlaywrightSessionResources,
    output_sink: PdfChunkSink,
    pool: BoundedBlockingPool | None,
    deadline: MonotonicDeadline,
) -> None:
    document_html, allowed_roots = await run_joined_thread_call(
        _prepare_render_input,
        request,
        task_name="prepare-html-pdf-render-input",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    display_header_footer = bool(request.header_template) or bool(request.footer_template)
    async with playwright_sessions.managed_session() as session:
        async with managed_playwright(session) as playwright:
            await require_pdf_browser_ready()
            launch_timeout_ms = await asyncio.to_thread(
                managed_chromium_launch_timeout_ms, headless=True
            )
            browser = await playwright.chromium.launch(
                headless=True,
                args=_resolve_launch_args(),
                timeout=launch_timeout_ms,
            )
            try:
                context = await browser.new_context(
                    java_script_enabled=False,
                    bypass_csp=False,
                    ignore_https_errors=False,
                    viewport={"width": 794, "height": 1123},
                )
                try:
                    page = await context.new_page()
                    page.set_default_timeout(float(request.timeout_sec * 1000))
                    page.set_default_navigation_timeout(float(request.timeout_sec * 1000))

                    async def route_handler(route: Route) -> None:
                        await _block_untrusted_request(route, allowed_roots)

                    await page.route("**/*", route_handler)
                    await page.set_content(
                        document_html,
                        wait_until="load",
                        timeout=float(request.timeout_sec * 1000),
                    )
                    await page.evaluate("document.fonts.ready")
                    await page.emulate_media(media="print")
                    await stream_chromium_pdf(
                        context,
                        page,
                        sink=output_sink,
                        deadline=deadline,
                        settings={
                            "paperWidth": _A4_WIDTH_MM / _MILLIMETERS_PER_INCH,
                            "paperHeight": _A4_HEIGHT_MM / _MILLIMETERS_PER_INCH,
                            "printBackground": True,
                            "displayHeaderFooter": display_header_footer,
                            "headerTemplate": request.header_template,
                            "footerTemplate": request.footer_template,
                            "marginTop": _PDF_MARGIN_TOP_MM / _MILLIMETERS_PER_INCH,
                            "marginRight": _PDF_MARGIN_RIGHT_MM / _MILLIMETERS_PER_INCH,
                            "marginBottom": _PDF_MARGIN_BOTTOM_MM / _MILLIMETERS_PER_INCH,
                            "marginLeft": _PDF_MARGIN_LEFT_MM / _MILLIMETERS_PER_INCH,
                        },
                    )
                finally:
                    await finish_playwright_close_stage(
                        await_playwright_caller_cleanup(context.close()),
                        sys.exception(),
                        already_reported_failure=lambda: None,
                        cleanup_action="Close Chromium PDF context",
                    )
            finally:
                await finish_playwright_close_stage(
                    await_playwright_caller_cleanup(browser.close()),
                    sys.exception(),
                    already_reported_failure=lambda: None,
                    cleanup_action="Close Chromium PDF browser",
                )


async def render_html_file_to_pdf(
    request: HtmlPdfRenderRequest,
    *,
    playwright_sessions: PlaywrightSessionResources,
    output_sink: PdfChunkSink,
    pool: BoundedBlockingPool | None = None,
) -> None:
    if not 0 < request.timeout_sec < float("inf"):
        raise ValidationError("PDF render timeout must be positive.")
    deadline = deadline_after(request.timeout_sec)
    try:
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            await _render_once(request, playwright_sessions, output_sink, pool, deadline)
    except TimeoutError as exception:
        raise SoAITimeoutError("Chromium PDF rendering timed out.") from exception
    except Error as exception:
        await require_pdf_browser_ready()
        log_exception(
            get_logger(LOGGER_NAME),
            coerce_to_soai_error(
                exception,
                operation=OPERATION_RENDER,
            ),
            message="Chromium PDF rendering failed.",
            operation=OPERATION_RENDER,
        )
        raise ExternalServiceError("Chromium PDF rendering failed.") from exception
    except asyncio.CancelledError as exception:
        raise_cancelled_error(exception)
    except Exception as exception:
        driver_error = classify_playwright_driver_connection_closed_exception(
            exception,
            operation=OPERATION_RENDER,
            details={},
        )
        if driver_error is None:
            raise
        log_exception(
            get_logger(LOGGER_NAME),
            coerce_to_soai_error(
                driver_error,
                operation=OPERATION_RENDER,
            ),
            message="Chromium PDF rendering failed after Playwright driver disconnect.",
            operation=OPERATION_RENDER,
        )
        raise ExternalServiceError("Chromium PDF rendering failed.") from driver_error
