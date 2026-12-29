"""SoAI - MCP read_audio contract projection from shared media runtime [backend/mcp/tools/read_audio_service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.deadlines import MonotonicDeadline
from core.di.validation import require_dependencies
from core.errors.exceptions import StateError
from core.media.config import read_speech_model_setting, resolve_media_parsing_config
from core.media.media_source import scoped_media_source
from core.media.probing import probe_audio
from core.media.speech_setup import SpeechTask
from core.media.transcription_contracts import (
    MediaTranscriptionRequest,
    SpeechChunkRequest,
    SpeechTranscriptionOptions,
)
from mcp.tools.read_audio_analysis import build_audio_analysis
from mcp.tools.read_audio_metadata import (
    build_audio_container_metadata,
    build_audio_source_metadata,
)
from mcp.tools.read_audio_transcript import (
    build_read_audio_diagnostics,
    build_read_audio_transcript,
    require_json_dict_list,
)

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.config.protocols import ConfigProtocol
    from core.media.audio_extraction import ExtractedAudioChunk
    from core.media.protocols import (
        MediaTranscriptionRuntimeProtocol,
        TranscriptionChunkGatewayProtocol,
    )
    from core.media.speech_selection import ResolvedSpeechModel
    from core.media.types import TranscriptionChunkResult
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict

__all__ = ("ReadAudioService", "ReadAudioServiceDependencies")


@dataclass(frozen=True, slots=True)
class ReadAudioServiceDependencies:
    config: ConfigProtocol
    transcription_runtime: MediaTranscriptionRuntimeProtocol
    chunk_gateway: TranscriptionChunkGatewayProtocol
    file_content_pool: BoundedBlockingPool

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ReadAudioServiceDependencies",
            config=self.config,
            chunk_gateway=self.chunk_gateway,
            file_content_pool=self.file_content_pool,
            transcription_runtime=self.transcription_runtime,
        )


class ReadAudioService:
    def __init__(self, deps: ReadAudioServiceDependencies) -> None:
        self._config = deps.config
        self._pool = deps.file_content_pool
        self._chunk_gateway = deps.chunk_gateway
        self._transcription_runtime = deps.transcription_runtime

    async def resolve_speech_model(
        self,
        *,
        selector: str | None,
        task: SpeechTask,
    ) -> ResolvedSpeechModel:
        return await self._transcription_runtime.resolve_model(
            selector=selector if selector is not None else read_speech_model_setting(self._config),
            task=task,
        )

    async def transcribe_extracted_chunk(
        self,
        audio: ExtractedAudioChunk,
        *,
        chunk_index: int,
        model: ResolvedSpeechModel,
        request_context: RequestContext,
    ) -> TranscriptionChunkResult:
        settings = resolve_media_parsing_config(self._config)
        return await self._chunk_gateway.transcribe_chunk(
            SpeechChunkRequest(
                file_path=audio.path,
                byte_count=audio.byte_count,
                chunk_index=chunk_index,
                model=model,
                options=SpeechTranscriptionOptions(
                    task=SpeechTask.TRANSCRIBE, language=None, include_word_timestamps=False
                ),
                request_context=request_context,
                deadline_monotonic=time.monotonic() + settings.parse_timeout_sec,
            )
        )

    async def read_audio(
        self,
        *,
        file_path: str,
        selector: str | None,
        options: SpeechTranscriptionOptions,
        request_context: RequestContext,
    ) -> JSONDict:
        config = resolve_media_parsing_config(self._config)
        requested_selector = selector if selector is not None else config.whisper_model
        deadline = time.monotonic() + config.parse_timeout_sec
        async with scoped_media_source(
            file_path, deadline=MonotonicDeadline(deadline), pool=self._pool
        ) as source:
            probe = await probe_audio(
                source, timeout_seconds=min(config.probe_timeout_sec, config.parse_timeout_sec)
            )
            result = await self._transcription_runtime.transcribe(
                MediaTranscriptionRequest(
                    source=source,
                    duration_seconds=probe.duration_seconds,
                    stream_index=probe.stream_index,
                    selector=requested_selector,
                    options=options,
                    request_context=request_context,
                    extraction_deadline=deadline,
                ),
            )
            source_metadata = await build_audio_source_metadata(source, MonotonicDeadline(deadline))
            await source.verify(MonotonicDeadline(deadline))
        raw_result: JSONDict = {
            "text": result.text,
            "language": result.language,
            "segments": list(result.segment_details),
        }
        if not result.model_id:
            raise StateError("Media transcription did not identify the selected speech model.")
        transcript = build_read_audio_transcript(
            raw_result,
            model_name=result.model_id,
            include_words=options.include_word_timestamps,
        )
        transcript["duration_seconds"] = probe.duration_seconds
        segments = require_json_dict_list(transcript.get("segments"))
        diagnostics = build_read_audio_diagnostics(segments)
        speech_timeline, content_stats, model_notes = build_audio_analysis(
            text=str(transcript["text"]),
            duration_seconds=probe.duration_seconds,
            segments=segments,
            diagnostics=diagnostics,
        )
        return {
            "source": source_metadata,
            "container": build_audio_container_metadata(probe),
            "request": {
                "model": requested_selector,
                "task": options.task.value,
                "requested_language": options.language,
                "include_word_timestamps": options.include_word_timestamps,
            },
            "transcript": transcript,
            "speech_timeline": speech_timeline,
            "content_stats": content_stats,
            "whisper_diagnostics": diagnostics,
            "model_notes": model_notes,
        }
