"""SoAI - Built-in speech request options [backend/core/media/built_in_speech_request.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import PayloadTooLargeError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.media.audio_encoding import wav_payload_limit
from core.media.built_in_speech_catalog import BuiltInSpeechModel
from core.media.english_speech_pronunciation import (
    SpeechPause,
    english_speech_tokens,
)
from core.media.speech_errors import build_speech_request_error
from core.openai.tts_media_types import (
    MAXIMUM_NATIVE_SPEECH_BYTES,
    TTS_MAXIMUM_SPEED,
    TTS_MINIMUM_SPEED,
    WEBUI_TTS_MAX_INPUT_CHARS,
)
from core.types.json import JSONDict
from core.validation.numbers import coerce_finite_number
from core.validation.strings import coerce_optional_trimmed_str

__all__ = (
    "SPEECH_SAMPLE_RATE",
    "TTS_OUTPUT_FORMATS",
    "PreparedBuiltInSpeech",
    "SpeechPhrase",
    "build_built_in_speech_size_error",
    "prepare_built_in_speech",
    "prepare_built_in_speech_request",
    "validate_built_in_speech_options",
)

SPEECH_SAMPLE_RATE = 24_000
TTS_OUTPUT_FORMATS = ("mp3", "opus", "aac", "flac", "wav", "pcm")
_DEFAULT_WORDS_PER_MINUTE = 140


def build_built_in_speech_size_error() -> PayloadTooLargeError:
    message = "The rendered speech is too large. Shorten the text or increase the speed."
    error = PayloadTooLargeError(message)
    apply_public_error_payload(
        error,
        ErrorPublicPayload(
            code=error.code, message=message, param="input", http_status=error.http_status
        ),
    )
    return error


def validate_built_in_speech_options(model: BuiltInSpeechModel, payload: JSONDict) -> None:
    voice = payload.get("voice")
    if voice is not None and voice != model.voice_id:
        raise build_speech_request_error(
            f"Select voice '{model.voice_id}' for this built-in speech model.", param="voice"
        )
    instructions = payload.get("instructions")
    if instructions is not None and (not isinstance(instructions, str) or instructions.strip()):
        raise build_speech_request_error(
            "Built-in speech does not accept voice instructions.", param="instructions"
        )


def prepare_built_in_speech_request(
    model: BuiltInSpeechModel, payload: JSONDict
) -> PreparedBuiltInSpeech:
    validate_built_in_speech_options(model, payload)
    text = coerce_optional_trimmed_str(payload.get("input"))
    if text is None or len(text) > WEBUI_TTS_MAX_INPUT_CHARS:
        raise build_speech_request_error(
            f"Speech input must contain between 1 and {WEBUI_TTS_MAX_INPUT_CHARS} characters.",
            param="input",
        )
    speed = coerce_finite_number(payload.get("speed", 1.0))
    if speed is None or not TTS_MINIMUM_SPEED <= speed <= TTS_MAXIMUM_SPEED:
        raise build_speech_request_error("Speech speed must be between 0.25 and 4.", param="speed")
    response_format = payload.get("response_format")
    if response_format not in TTS_OUTPUT_FORMATS:
        raise build_speech_request_error(
            "Unsupported built-in speech format.", param="response_format"
        )
    return prepare_built_in_speech(text, speed, wav=response_format != "pcm")


@dataclass(frozen=True, slots=True)
class SpeechPhrase:
    words: tuple[str, ...]
    pause_frames: int


@dataclass(frozen=True, slots=True)
class PreparedBuiltInSpeech:
    phrases: tuple[SpeechPhrase, ...]
    output_frames: int
    wav: bool


def prepare_built_in_speech(text: str, speed: float, *, wav: bool) -> PreparedBuiltInSpeech:
    phrases: list[SpeechPhrase] = []
    words: list[str] = []
    word_count = 0
    for token in english_speech_tokens(text):
        if isinstance(token, SpeechPause):
            if words:
                pause = 2_100 if token is SpeechPause.COMMA else 3_900
                phrases.append(SpeechPhrase(tuple(words), pause))
                words.clear()
        else:
            words.append(token)
            word_count += 1
    if words:
        phrases.append(SpeechPhrase(tuple(words), 3_500))
    if not phrases:
        raise build_speech_request_error(
            "Speech input must contain readable English text.", param="input"
        )
    desired_frames = round(
        word_count * 60 * SPEECH_SAMPLE_RATE / (_DEFAULT_WORDS_PER_MINUTE * speed)
    )
    byte_limit = (
        wav_payload_limit(MAXIMUM_NATIVE_SPEECH_BYTES, 1) if wav else MAXIMUM_NATIVE_SPEECH_BYTES
    )
    if desired_frames * 2 > byte_limit:
        raise build_built_in_speech_size_error()
    return PreparedBuiltInSpeech(tuple(phrases), desired_frames, wav)
