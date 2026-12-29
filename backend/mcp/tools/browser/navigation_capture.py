"""SoAI - Browser navigation screenshot capture [backend/mcp/tools/browser/navigation_capture.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from playwright.async_api import Error

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.inline_image_payload import (
    MAX_INLINE_IMAGE_BASE64_CHARS,
    build_inline_image_payload,
)
from core.files.inline_image_preparation import inline_image_from_prepared_vision
from core.logging.trace import get_logger
from core.media.vision_image_contracts import VisionPreparationOptions
from core.media.vision_image_policy import register_prepared_vision_policies
from core.media.vision_preparation_async import prepare_vision_image_async

if TYPE_CHECKING:
    from playwright.async_api import Page

    from core.media.vision_preparation_async import VisionPreparationResources
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict

__all__ = ("capture_navigation_screenshot",)

LOGGER_NAME = "SoAI.mcp.tools.navigation_capture"


async def _build_navigation_screenshot_payload(
    *,
    image_bytes: bytes,
    content_type: str,
    resources: VisionPreparationResources,
    request_context: RequestContext | None,
) -> JSONDict:
    deadline = deadline_after(30)
    payload, _ = await run_joined_thread_call(
        partial(
            build_inline_image_payload,
            content_type=content_type,
            image_bytes=image_bytes,
            max_base64_chars=MAX_INLINE_IMAGE_BASE64_CHARS,
        ),
        task_name="browser-screenshot-payload",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    if payload is not None:
        return payload
    options = VisionPreparationOptions(maximum_encoded_chars=MAX_INLINE_IMAGE_BASE64_CHARS)
    prepared = await prepare_vision_image_async(
        image_bytes,
        options,
        resources=resources,
        cancellation=CancellationToken("browser-screenshot"),
        deadline=deadline,
    )
    inline = await run_joined_thread_call(
        inline_image_from_prepared_vision,
        prepared,
        MAX_INLINE_IMAGE_BASE64_CHARS,
        task_name="browser-prepared-screenshot-payload",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    register_prepared_vision_policies(
        request_context.vision_image_policies if request_context is not None else None,
        prepared,
        options,
    )
    return inline.payload


async def capture_navigation_screenshot(
    *,
    page: Page,
    timeout_ms: int,
    operation: str,
    failure_message: str,
    resources: VisionPreparationResources,
    request_context: RequestContext | None = None,
) -> tuple[JSONDict | None, str | None]:
    logger = get_logger(LOGGER_NAME)
    try:
        image_bytes_png = await page.screenshot(
            full_page=False,
            type="png",
            timeout=timeout_ms,
        )
        payload = await _build_navigation_screenshot_payload(
            image_bytes=image_bytes_png,
            content_type="image/png",
            resources=resources,
            request_context=request_context,
        )
        return payload, None
    except (Error, TimeoutError) as exception:
        error = coerce_to_soai_error(
            exception,
            operation=operation,
        )
        log_exception(
            logger,
            error,
            message=failure_message,
            operation=operation,
            level="warning",
        )
        return (None, error.message)
    except RECOVERABLE_EXCEPTIONS as exception:
        error = coerce_to_soai_error(
            exception,
            operation=operation,
        )
        log_exception(
            logger,
            error,
            message=failure_message,
            operation=operation,
            level="warning",
        )
        return (None, error.message)
