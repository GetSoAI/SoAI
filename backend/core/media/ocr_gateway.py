"""SoAI - Managed OCR admission and shutdown [backend/core/media/ocr_gateway.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.deadlines import deadline_after
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_groups import cancel_and_await
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    ProcessError,
    ServiceUnavailableError,
    SoAITimeoutError,
    ValidationError,
)
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.media.ocr_engine import ocr_tesseract
from core.media.tesseract_languages import require_ocr_language
from core.media.types import OcrFrameText

if TYPE_CHECKING:
    from collections.abc import Callable

    from PIL.Image import Image

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = ("OcrGateway", "OcrGatewayDependencies")


@dataclass(frozen=True, slots=True)
class OcrGatewayDependencies:
    file_content_pool: BoundedBlockingPool

    def __post_init__(self) -> None:
        require_dependencies(
            owner="OcrGatewayDependencies", file_content_pool=self.file_content_pool
        )


class OcrGateway:
    def __init__(self, deps: OcrGatewayDependencies) -> None:
        self._file_content_pool = deps.file_content_pool
        self._capacity = asyncio.BoundedSemaphore(2)
        self._video_lock = asyncio.Lock()
        self._requests: set[asyncio.Task[str]] = set()
        self._shutdown_task: asyncio.Task[int] | None = None

    async def read_text(
        self,
        source_path: str,
        ocr_language: str,
        *,
        deadline: MonotonicDeadline,
        inspect_image: Callable[[Image], None] | None = None,
        document_raster: bool = False,
    ) -> str:
        return await self._read(
            source_path, ocr_language, deadline, inspect_image, document_raster, video_frame=False
        )

    async def read_frame(
        self,
        *,
        frame_path: str,
        ocr_language: str,
        timestamp_seconds: float,
        timeout_seconds: float,
    ) -> OcrFrameText:
        try:
            text = await self._read(
                frame_path,
                ocr_language,
                deadline_after(timeout_seconds),
                None,
                False,
                video_frame=True,
            )
        except SoAITimeoutError as exception:
            raise SoAITimeoutError("Video frame OCR timed out.", cause=exception) from exception
        except ValidationError:
            raise
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            raise ServiceUnavailableError(
                "Video frame OCR failed.",
                details=exception.details if isinstance(exception, ProcessError) else None,
                cause=exception,
            ) from exception
        return OcrFrameText(timestamp_seconds, " ".join(text.split()), 0.0)

    async def _read(
        self,
        source_path: str,
        ocr_language: str,
        deadline: MonotonicDeadline,
        inspect_image: Callable[[Image], None] | None,
        document_raster: bool,
        *,
        video_frame: bool,
    ) -> str:
        if self._shutdown_task is not None:
            raise asyncio.CancelledError
        require_ocr_language(ocr_language)
        task = create_ephemeral_task(
            self._recognize(
                source_path,
                ocr_language,
                deadline,
                inspect_image,
                document_raster,
                video_frame=video_frame,
            ),
            name="tesseract-ocr",
            log_exceptions=False,
        )
        self._requests.add(task)
        try:
            return await task
        finally:
            self._requests.discard(task)

    async def _recognize(
        self,
        source_path: str,
        ocr_language: str,
        deadline: MonotonicDeadline,
        inspect_image: Callable[[Image], None] | None,
        document_raster: bool,
        *,
        video_frame: bool,
    ) -> str:
        try:
            async with (
                asyncio.timeout_at(deadline.deadline_monotonic),
                self._video_lock if video_frame else nullcontext(),
                self._capacity,
            ):
                if self._shutdown_task is not None:
                    raise asyncio.CancelledError
                if deadline.expired():
                    raise SoAITimeoutError("OCR timed out.")
                return await ocr_tesseract(
                    source_path,
                    ocr_language,
                    deadline=deadline,
                    pool=self._file_content_pool,
                    inspect_image=inspect_image,
                    document_raster=document_raster,
                    video_frame=video_frame,
                )
        except TimeoutError as exception:
            raise SoAITimeoutError("OCR timed out.", cause=exception) from exception

    async def shutdown(self) -> None:
        if self._shutdown_task is None:
            self._shutdown_task = create_ephemeral_task(
                cancel_and_await(tuple(self._requests)),
                name="tesseract-ocr-shutdown",
                log_exceptions=False,
            )
        await uncancel_then_cleanup(
            self._shutdown_task, propagate_cancellation=True, retain_resources_until_complete=True
        )
