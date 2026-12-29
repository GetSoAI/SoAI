"""SoAI - Asynchronous searchable video parser [backend/files/parsers/media/video_parser.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from core.concurrency.deadlines import MonotonicDeadline
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    ModelOutputContractError,
    ProcessError,
    ServiceUnavailableError,
    SoAITimeoutError,
    StateError,
)
from core.files.extraction_state import ExtractionState
from core.files.parse_execution import raise_if_parse_cancelled, report_parse_progress
from core.files.protocols import FileParserProtocol
from core.files.types import ParsedDocument, ParseExecutionContext
from core.media.cancellation import await_media_operation
from core.media.config import resolve_media_parsing_config
from core.media.document_rendering import render_video_document
from core.media.media_source import scoped_media_source
from core.media.probing import probe_video
from core.media.speech_errors import TranscriptionOptionUnsupportedError
from core.media.transcription_request import (
    DocumentTranscription,
    request_document_transcription,
)
from core.media.types import TranscriptionResult
from core.media.video_text import apply_visible_text_budget, merge_adjacent_visible_text
from core.runtime.network_policy import OfflineModeError
from core.types.json import JSONDict
from files.parsers.media.video_frame_ocr import read_video_ocr_frames

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.config.protocols import ConfigProtocol
    from core.hardware.protocols_storage import StorageManagerProtocol
    from core.media.config import MediaParsingConfig
    from core.media.media_source import MediaFileSource
    from core.media.protocols import MediaOcrRuntimeProtocol, MediaTranscriptionRuntimeProtocol
    from core.media.types import VideoProbeResult

__all__ = ("VideoParser", "VideoParserDependencies")

_TRANSCRIPTION_WARNING = "Speech transcription was unavailable."
_OCR_WARNING = "Visible text extraction was incomplete."
_BUDGET_WARNING = "Visible text was bounded across the complete video timeline."


@dataclass(frozen=True, slots=True)
class VideoParserDependencies:
    transcription_runtime: MediaTranscriptionRuntimeProtocol
    ocr_runtime: MediaOcrRuntimeProtocol
    config: ConfigProtocol
    file_content_pool: BoundedBlockingPool
    storage_manager: StorageManagerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="VideoParserDependencies",
            transcription_runtime=self.transcription_runtime,
            ocr_runtime=self.ocr_runtime,
            config=self.config,
            file_content_pool=self.file_content_pool,
            storage_manager=self.storage_manager,
        )


class VideoParser(FileParserProtocol):
    content_separator = "\n\n"

    def __init__(self, deps: VideoParserDependencies) -> None:
        self._transcription_runtime = deps.transcription_runtime
        self._ocr_runtime = deps.ocr_runtime
        self._config = deps.config
        self._pool = deps.file_content_pool
        self._storage_manager = deps.storage_manager

    @override
    async def parse(self, context: ParseExecutionContext) -> ParsedDocument:
        config = resolve_media_parsing_config(self._config)
        raise_if_parse_cancelled(context)
        await report_parse_progress(context, 0.01, "probing_video")
        deadline = MonotonicDeadline(context.extraction_deadline)
        async with scoped_media_source(
            context.source_path, pool=self._pool, deadline=deadline
        ) as source:
            probe = await await_media_operation(
                probe_video(
                    source,
                    timeout_seconds=min(context.remaining_seconds(), config.probe_timeout_sec),
                ),
                context.cancellation_token,
                extraction_deadline=context.extraction_deadline,
            )
            transcription_outcome, transcription_warning = await self._transcribe(
                context,
                source,
                probe,
                config,
            )
            transcription = transcription_outcome.result
            frame_ocr = await read_video_ocr_frames(
                context=context,
                probe=probe,
                source=source,
                media_config=config,
                config=self._config,
                storage_manager=self._storage_manager,
                ocr_runtime=self._ocr_runtime,
            )
            ocr_warning = _OCR_WARNING if frame_ocr.incomplete else None
            occurrences = merge_adjacent_visible_text(frame_ocr.frames)
            budget = apply_visible_text_budget(
                occurrences,
                maximum_text_chars=config.video_ocr_max_text_chars,
            )
            warnings = tuple(
                warning
                for warning in (
                    transcription_warning,
                    ocr_warning,
                    _BUDGET_WARNING if budget.truncated else None,
                )
                if warning is not None
            )
            successful_transcription = probe.audio_present and transcription_warning is None
            successful_ocr = bool(frame_ocr.frames)
            missing_capabilities = transcription_outcome.missing_capabilities
            if not successful_transcription and not successful_ocr and not missing_capabilities:
                raise ProcessError("Video speech and visible text extraction failed.")
            extraction_state = ExtractionState.DEGRADED if warnings else ExtractionState.COMPLETE
            extraction_note = " ".join(warnings) if warnings else None
            await source.verify(deadline)
            file_size = source.identity.size
            metadata: JSONDict = {
                "file_size": file_size,
                "duration_seconds": probe.duration_seconds,
                "width": probe.width,
                "height": probe.height,
                "container": probe.container,
                "video_codec": probe.video_codec,
                "audio_present": probe.audio_present,
                "ocr_text_truncated": budget.truncated,
                "ocr_original_text_chars": budget.original_text_chars,
                "ocr_retained_text_chars": budget.retained_text_chars,
            }
            if probe.audio_codec is not None:
                metadata["audio_codec"] = probe.audio_codec
            if probe.frame_rate is not None:
                metadata["frame_rate"] = probe.frame_rate
            await report_parse_progress(context, 1.0, "media_parsing_complete")
            return ParsedDocument(
                content=render_video_document(
                    probe,
                    transcription,
                    budget.occurrences,
                    extraction_note=extraction_note,
                ),
                metadata=metadata,
                extraction_state=extraction_state,
                warnings=warnings,
                missing_capabilities=missing_capabilities,
            )

    async def _transcribe(
        self,
        context: ParseExecutionContext,
        source: MediaFileSource,
        probe: VideoProbeResult,
        config: MediaParsingConfig,
    ) -> tuple[DocumentTranscription, str | None]:
        if not probe.audio_present:
            return (
                DocumentTranscription(
                    result=TranscriptionResult(text="", language=None, segments=()),
                    setup_warning=None,
                ),
                None,
            )

        if probe.audio_index is None:
            raise StateError("Probed audio track has no stream index.")

        async def transcription_progress(value: float, stage: str) -> None:
            await report_parse_progress(context, 0.05 + value * 0.4, stage)

        try:
            outcome = await request_document_transcription(
                self._transcription_runtime,
                context=context,
                source=source,
                duration_seconds=probe.duration_seconds,
                stream_index=probe.audio_index,
                selector=config.whisper_model,
                progress_callback=transcription_progress,
            )
        except (
            ModelOutputContractError,
            OfflineModeError,
            ProcessError,
            ServiceUnavailableError,
            SoAITimeoutError,
            TranscriptionOptionUnsupportedError,
        ):
            return (
                DocumentTranscription(
                    result=TranscriptionResult(text="", language=None, segments=()),
                    setup_warning=None,
                ),
                _TRANSCRIPTION_WARNING,
            )
        return outcome, outcome.setup_warning
