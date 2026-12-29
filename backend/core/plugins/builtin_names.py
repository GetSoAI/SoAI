"""SoAI - Built-in plugin names [backend/core/plugins/builtin_names.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

__all__ = (
    "BUILTIN_PLUGIN_INTRODUCTIONS",
    "builtin_plugin_names",
    "bundled_plugin_speech_conversion_formats",
)

BUILTIN_PLUGIN_INTRODUCTIONS: tuple[tuple[str, str], ...] = (
    ("external", "1.1.0"),
    ("llamacpp", "1.1.0"),
    ("ollama", "1.1.0"),
    ("vllm", "1.1.0"),
    ("embedding", "1.1.0"),
    ("melotts", "1.1.0"),
    ("whisper", "1.1.0"),
)

_BUNDLED_SPEECH_CONVERSION_FORMATS = (("melotts", ("mp3", "flac", "opus")),)


def builtin_plugin_names() -> tuple[str, ...]:
    return tuple(name for name, _ in BUILTIN_PLUGIN_INTRODUCTIONS)


def bundled_plugin_speech_conversion_formats(plugin_name: str) -> tuple[str, ...]:
    return next(
        (formats for name, formats in _BUNDLED_SPEECH_CONVERSION_FORMATS if name == plugin_name),
        (),
    )
