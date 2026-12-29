"""SoAI - OpenAI text-to-speech request preparation [backend/features/api/runtime/openai_tts_request_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.media.built_in_speech_catalog import find_built_in_speech_model
from core.media.built_in_speech_request import (
    prepare_built_in_speech_request,
    validate_built_in_speech_options,
)
from core.media.process_runtime import resolve_managed_media_executable
from core.media.speech_errors import build_speech_request_error
from core.openai.audio_model_selection import is_auto_audio_model_selector
from core.openai.tts_media_types import (
    OPENAI_TTS_MAX_INPUT_CHARS,
    resolve_tts_response_media_type,
)
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.types.json import JSONDict
from core.types.json_value import coerce_json_dict
from features.api.runtime.context import ApiContext
from features.api.runtime.openai_audio_model_resolution import resolve_audio_model_id
from features.api.schemas.openai_audio import (
    TextToSpeechRequest,
    WebuiTextToSpeechRequest,
)

__all__ = (
    "TTS_MODELS_UNAVAILABLE_MESSAGE",
    "PreparedTextToSpeechRequest",
    "prepare_text_to_speech_request",
)

TTS_MODELS_UNAVAILABLE_MESSAGE = (
    "No TTS models available. Install/enable a plugin that supports OpenAI audio speech."
)


@dataclass(frozen=True, slots=True)
class PreparedTextToSpeechRequest[
    TextToSpeechRequestType: (TextToSpeechRequest, WebuiTextToSpeechRequest)
]:
    request: TextToSpeechRequestType
    payload: JSONDict
    media_type: str
    resolved_model_id: str | None


async def prepare_text_to_speech_request[TextToSpeechRequestType: (
    TextToSpeechRequest,
    WebuiTextToSpeechRequest,
)](
    *,
    api_context: ApiContext,
    request: TextToSpeechRequestType,
    include_input: bool,
) -> PreparedTextToSpeechRequest[TextToSpeechRequestType]:
    resolved_model_id = None
    prepared_request = request
    if is_auto_audio_model_selector(request.model):
        resolved_model_id = await resolve_audio_model_id(
            api_context,
            request.model,
            endpoint_capability="audio_speech",
            unavailable_message=TTS_MODELS_UNAVAILABLE_MESSAGE,
            preferred_model_reference=(request.voice if isinstance(request.voice, str) else None),
        )
        prepared_request = request.model_copy(update={"model": resolved_model_id})
    media_type = resolve_tts_response_media_type(prepared_request.response_format)
    payload = coerce_json_dict(prepared_request.model_dump(exclude_none=True, exclude_unset=True))
    if payload is None:
        raise ValidationError("Text-to-speech payload could not be serialized.")
    if not include_input:
        payload.pop("input", None)
    payload["response_format"] = prepared_request.response_format
    payload["_request_type"] = "audio_speech"
    dependencies = api_context.dependencies
    model_id = prepared_request.model.strip()
    built_in = find_built_in_speech_model(model_id, allow_public_id=True)
    if built_in is not None and (
        dependencies.model_virtual_model_service.virtual_model_get(model_id) is not None
        or await dependencies.model_resolution_service.model_resolve_to_universal_id(model_id)
        != built_in.universal_id
    ):
        built_in = None
    if built_in is None:
        if include_input and len(prepared_request.input) > OPENAI_TTS_MAX_INPUT_CHARS:
            raise build_speech_request_error(
                f"The selected speech model accepts up to {OPENAI_TTS_MAX_INPUT_CHARS} characters per request.",
                param="input",
            )
    else:
        await resolve_managed_media_executable("ffmpeg")
        if include_input:
            try:
                await run_joined_thread_call(
                    prepare_built_in_speech_request,
                    built_in,
                    payload,
                    task_name="openai-built-in-speech-prepare",
                    pool=dependencies.file_content_pool,
                    admission_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                )
            except TimeoutError as error:
                raise SoAITimeoutError("Built-in speech preparation timed out.") from error
        else:
            validate_built_in_speech_options(built_in, payload)
    return PreparedTextToSpeechRequest(
        request=prepared_request,
        payload=payload,
        media_type=media_type,
        resolved_model_id=resolved_model_id,
    )
