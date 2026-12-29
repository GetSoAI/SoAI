"""SoAI - Text-to-speech limits and media types [backend/core/openai/tts_media_types.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.files.mime_detection import detect_mime_type

__all__ = (
    "MAXIMUM_NATIVE_SPEECH_BYTES",
    "OPENAI_TTS_MAX_INPUT_CHARS",
    "WEBUI_TTS_MAX_INPUT_CHARS",
    "TTS_MAXIMUM_SPEED",
    "TTS_MINIMUM_SPEED",
    "resolve_tts_response_media_type",
    "resolve_observed_tts_media_type",
)

OPENAI_TTS_MAX_INPUT_CHARS = 4_096
WEBUI_TTS_MAX_INPUT_CHARS = 16_384
TTS_MINIMUM_SPEED = 0.25
TTS_MAXIMUM_SPEED = 4.0
MAXIMUM_NATIVE_SPEECH_BYTES = 32 * 1024 * 1024


def resolve_tts_response_media_type(response_format: str) -> str:
    normalized = response_format.strip().lower()
    if normalized == "opus":
        return "audio/opus"
    if normalized == "aac":
        return "audio/aac"
    if normalized == "flac":
        return "audio/flac"
    if normalized == "wav":
        return "audio/wav"
    if normalized == "pcm":
        return "application/octet-stream"
    return "audio/mpeg"


def resolve_observed_tts_media_type(media_type: str, prefix: bytes) -> str:
    if media_type == "audio/opus" and detect_mime_type(prefix[:4]) == "audio/ogg":
        return "audio/ogg"
    return media_type
