"""SoAI - Asynchronous searchable audio parser [backend/files/parsers/media/audio_parser.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from core.concurrency.deadlines import MonotonicDeadline
from core.di.validation import require_dependencies
from core.files.extraction_state import ExtractionState
from core.files.parse_execution import raise_if_parse_cancelled, report_parse_progress
from core.files.protocols import FileParserProtocol
from core.files.types import ParsedDocument, ParseExecutionContext
from core.media.cancellation import await_media_operation
from core.media.config import resolve_media_parsing_config
from core.media.document_rendering import render_audio_document
from core.media.media_source import scoped_media_source
from core.media.probing import probe_audio
from core.media.transcription_request import request_document_transcription
from core.types.json import JSONDict

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.config.protocols import ConfigProtocol
    from core.media.protocols import MediaTranscriptionRuntimeProtocol

__all__ = ("AudioParser", "AudioParserDependencies")


@dataclass(frozen=True, slots=True)
class AudioParserDependencies:
    transcription_runtime: MediaTranscriptionRuntimeProtocol
    config: ConfigProtocol
    file_content_pool: BoundedBlockingPool

    def __post_init__(self) -> None:
        require_dependencies(
            owner="AudioParserDependencies",
            transcription_runtime=self.transcription_runtime,
            config=self.config,
            file_content_pool=self.file_content_pool,
        )


class AudioParser(FileParserProtocol):
    content_separator = "\n\n"

    def __init__(self, deps: AudioParserDependencies) -> None:
        self._transcription_runtime = deps.transcription_runtime
        self._config = deps.config
        self._pool = deps.file_content_pool

    @override
    async def parse(self, context: ParseExecutionContext) -> ParsedDocument:
        config = resolve_media_parsing_config(self._config)
        raise_if_parse_cancelled(context)
        await report_parse_progress(context, 0.02, "probing_audio")
        deadline = MonotonicDeadline(context.extraction_deadline)
        async with scoped_media_source(
            context.source_path, pool=self._pool, deadline=deadline
        ) as source:
            probe = await await_media_operation(
                probe_audio(
                    source,
                    timeout_seconds=min(context.remaining_seconds(), config.probe_timeout_sec),
                ),
                context.cancellation_token,
                extraction_deadline=context.extraction_deadline,
            )
            raise_if_parse_cancelled(context)
            tags: JSONDict = {
                key: value
                for key, value in probe.tags
                if key in {"title", "artist", "album", "genre", "year"}
            }
            await report_parse_progress(context, 0.1, "transcribing_audio")

            async def transcription_progress(value: float, stage: str) -> None:
                await report_parse_progress(context, 0.1 + value * 0.9, stage)

            document_transcription = await request_document_transcription(
                self._transcription_runtime,
                context=context,
                source=source,
                duration_seconds=probe.duration_seconds,
                stream_index=probe.stream_index,
                selector=config.whisper_model,
                progress_callback=transcription_progress,
            )
            transcription = document_transcription.result
            transcription_note = document_transcription.setup_warning
            raise_if_parse_cancelled(context)
            await source.verify(deadline)
            file_size = source.identity.size
            metadata: JSONDict = {
                "file_size": file_size,
                "duration_seconds": probe.duration_seconds,
                "container": probe.container,
                "audio_codec": probe.audio_codec,
            }
            if probe.sample_rate_hz is not None:
                metadata["sample_rate_hz"] = probe.sample_rate_hz
            if probe.channels is not None:
                metadata["channels"] = probe.channels
            if probe.bit_rate is not None:
                metadata["bit_rate"] = probe.bit_rate
            if transcription.language is not None:
                metadata["language"] = transcription.language
            metadata.update(tags)
            warnings = (transcription_note,) if transcription_note is not None else ()
            return ParsedDocument(
                content=render_audio_document(
                    probe,
                    transcription,
                    tags=tags,
                    transcription_note=transcription_note,
                ),
                metadata=metadata,
                extraction_state=(
                    ExtractionState.DEGRADED
                    if transcription_note is not None
                    else ExtractionState.COMPLETE
                ),
                warnings=warnings,
                missing_capabilities=document_transcription.missing_capabilities,
            )
