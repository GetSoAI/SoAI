"""SoAI - Shared media runtime protocols [backend/core/media/protocols.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from core.ipc.protocols import IpcConnectionWaitServerProtocol

if TYPE_CHECKING:
    from collections.abc import Callable

    from PIL import Image

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_contracts import ImageGeometry
    from core.media.speech_catalog import SpeechCatalogSnapshot
    from core.media.speech_selection import ResolvedSpeechModel
    from core.media.speech_setup import SpeechTask
    from core.media.transcription_contracts import (
        MediaTranscriptionRequest,
        SpeechChunkRequest,
    )
    from core.media.types import (
        OcrFrameText,
        TranscriptionChunkResult,
        TranscriptionResult,
    )
    from core.media.vision_preparation_async import VisionPreparationResources

__all__ = (
    "MediaParsingResourcesProtocol",
    "MediaIpcServerLifecycleProtocol",
    "MediaOcrRuntimeProtocol",
    "MediaTranscriptionRuntimeProtocol",
    "ImageResampler",
    "SpeechCatalogProtocol",
    "TranscriptionChunkGatewayProtocol",
)


class ImageResampler(Protocol):
    def __call__(
        self,
        image: Image.Image,
        target: ImageGeometry,
        *,
        has_alpha: bool,
        cancellation: CancellationTokenProtocol,
        deadline: MonotonicDeadline,
        operation: str,
    ) -> Image.Image: ...


class MediaIpcServerLifecycleProtocol(IpcConnectionWaitServerProtocol, Protocol):
    async def start(self) -> None: ...

    async def shutdown(self) -> None: ...


class MediaOcrRuntimeProtocol(Protocol):
    async def read_text(
        self,
        source_path: str,
        ocr_language: str,
        *,
        deadline: MonotonicDeadline,
        inspect_image: Callable[[Image.Image], None] | None = None,
        document_raster: bool = False,
    ) -> str: ...

    async def read_frame(
        self,
        *,
        frame_path: str,
        ocr_language: str,
        timestamp_seconds: float,
        timeout_seconds: float,
    ) -> OcrFrameText: ...

    async def shutdown(self) -> None: ...


class MediaTranscriptionRuntimeProtocol(Protocol):
    async def resolve_model(self, *, selector: str, task: SpeechTask) -> ResolvedSpeechModel: ...

    async def transcribe(self, request: MediaTranscriptionRequest) -> TranscriptionResult: ...

    async def shutdown(self) -> None: ...


class SpeechCatalogProtocol(Protocol):
    async def snapshot_speech_catalog(self) -> SpeechCatalogSnapshot: ...


class TranscriptionChunkGatewayProtocol(Protocol):
    async def resolve_model(self, *, selector: str, task: SpeechTask) -> ResolvedSpeechModel: ...

    async def transcribe_chunk(self, request: SpeechChunkRequest) -> TranscriptionChunkResult: ...

    async def shutdown(self) -> None: ...


class MediaParsingResourcesProtocol(Protocol):
    @property
    def vision_preparation(self) -> VisionPreparationResources: ...
