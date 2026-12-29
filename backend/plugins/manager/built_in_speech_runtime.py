"""SoAI - In-process built-in speech inference [backend/plugins/manager/built_in_speech_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from asyncio import Lock, timeout_at
from typing import TYPE_CHECKING, override

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SoAITimeoutError, StateError
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.media.built_in_speech_catalog import (
    BUILT_IN_SPEECH_RUNTIME,
    built_in_speech_capabilities,
    find_built_in_speech_model,
)
from core.media.built_in_speech_rendering import (
    encode_built_in_speech,
    render_built_in_speech,
)
from core.media.built_in_speech_request import prepare_built_in_speech_request
from core.media.process_runtime import (
    build_managed_media_dependency_unavailable_error,
    read_built_in_speech_runtime_status,
)
from core.media.speech_recording_assets import SpeechRecordings, load_speech_recordings
from core.state.state_names import PLUGIN_STATE_PERSISTENT_READY
from plugins.manager.built_in_media_runtime import BuiltInMediaRuntime

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.plugins.protocols_instance import ModelContextProtocol
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict

__all__ = ("BuiltInSpeechRuntime",)


async def _iter_audio(audio: bytes) -> AsyncIterator[bytes]:
    for offset in range(0, len(audio), STAGED_TRANSFER_CHUNK_SIZE):
        yield audio[offset : offset + STAGED_TRANSFER_CHUNK_SIZE]


class BuiltInSpeechRuntime(BuiltInMediaRuntime):
    RUNTIME_MEDIA = "speech"
    DESCRIPTION_SOAIPLUGIN: str = "Built-in speech synthesis."
    MAX_CONCURRENT_REQUESTS: int | None = 1

    def __init__(self, pool: BoundedBlockingPool) -> None:
        self.plugin_name = BUILT_IN_SPEECH_RUNTIME
        self.install_path: str | None = None
        self.openai_capabilities = built_in_speech_capabilities()
        self._pool = pool
        self._recording_lock = Lock()
        self._current_recording: tuple[str, SpeechRecordings] | None = None

    def validate_image_request_size(
        self, request_json: JSONDict, context: RequestContext, model_context: ModelContextProtocol
    ) -> None:
        del request_json, context, model_context
        self._unsupported()

    async def get_parameter_schema(self) -> JSONDict:
        return {}

    async def get_status(self) -> JSONDict:
        return {
            "status": await read_built_in_speech_runtime_status(),
            "installed": True,
            "backend_variant_id": self.plugin_name,
        }

    @override
    async def health_ping(self) -> tuple[bool, str]:
        if await read_built_in_speech_runtime_status() == PLUGIN_STATE_PERSISTENT_READY:
            return await super().health_ping()
        return False, build_managed_media_dependency_unavailable_error("ffmpeg").message

    @override
    async def check_system_dependencies(self) -> tuple[bool, str]:
        return await self.health_ping()

    @override
    async def stop(self) -> bool:
        async with self._recording_lock:
            self._current_recording = None
        return True

    async def _recording(self, voice_id: str, deadline: MonotonicDeadline) -> SpeechRecordings:
        async with timeout_at(deadline.deadline_monotonic), self._recording_lock:
            current = self._current_recording
            if current is not None and current[0] == voice_id:
                return current[1]
            recordings = await load_speech_recordings(voice_id, self._pool, deadline)
            self._current_recording = (voice_id, recordings)
            return recordings

    async def handle_request(
        self, request_json: JSONDict, context: RequestContext, model_context: ModelContextProtocol
    ) -> AsyncIterator[bytes]:
        model = find_built_in_speech_model(model_context.universal_id)
        if model is None or request_json.get("_request_type") != "audio_speech":
            raise StateError("The built-in speech runtime received an incompatible request.")
        deadline = deadline_after(35)
        token = CancellationToken(context.cancellation_id, owner=self.plugin_name)

        def cancel_synthesis() -> None:
            token.cancel("Built-in speech synthesis was cancelled.")

        try:
            prepared = await run_joined_thread_call(
                prepare_built_in_speech_request,
                model,
                request_json,
                task_name="built-in-speech-prepare",
                pool=self._pool,
                admission_deadline=deadline,
            )
            recordings = await self._recording(model.voice_id, deadline)
            pcm = await run_joined_thread_call(
                render_built_in_speech,
                prepared,
                recordings,
                token.thread_event,
                deadline,
                task_name="built-in-speech",
                pool=self._pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
                on_cancel=cancel_synthesis,
            )
            audio = await encode_built_in_speech(pcm, prepared, deadline)
        except TimeoutError as error:
            raise SoAITimeoutError("Built-in speech synthesis timed out.") from error
        return _iter_audio(audio)
