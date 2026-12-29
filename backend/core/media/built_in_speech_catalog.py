"""SoAI - Built-in speech model identities and capability metadata [backend/core/media/built_in_speech_catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import ClassVar

from core.errors.exceptions import StateError
from core.models.universal_id import generate_universal_id
from core.plugins.base_plugin_capabilities import build_openai_capabilities
from core.plugins.base_plugin_defaults import BasePluginDefaults
from core.state.state_names import PLUGIN_STATE_BACKEND_NOT_INSTALLED, PLUGIN_STATE_PERSISTENT_READY
from core.types.json import JSONDict

__all__ = (
    "BUILT_IN_SPEECH_RUNTIME",
    "BuiltInSpeechModel",
    "built_in_speech_capabilities",
    "built_in_speech_model_record",
    "built_in_speech_models",
    "find_built_in_speech_model",
    "is_built_in_speech_unavailable",
)

BUILT_IN_SPEECH_RUNTIME = "soai.voice"


def is_built_in_speech_unavailable(plugin_name: str | None, status: str) -> bool:
    return plugin_name == BUILT_IN_SPEECH_RUNTIME and status == PLUGIN_STATE_BACKEND_NOT_INSTALLED


@dataclass(frozen=True, slots=True)
class BuiltInSpeechModel:
    voice_id: str
    universal_id: str
    display_name: str

    @property
    def public_id(self) -> str:
        return f"{BUILT_IN_SPEECH_RUNTIME}/{self.voice_id}"


class _SpeechCapabilities(BasePluginDefaults):
    SUPPORTS_CHAT_COMPLETIONS: ClassVar[bool] = False
    SUPPORTS_COMPLETIONS: ClassVar[bool] = False
    SUPPORTS_AUDIO_SPEECH: ClassVar[bool] = True
    SUPPORTED_MODALITIES: ClassVar[Sequence[str]] = ("audio",)


def built_in_speech_capabilities() -> JSONDict:
    return build_openai_capabilities(_SpeechCapabilities)


@cache
def built_in_speech_models() -> tuple[BuiltInSpeechModel, ...]:
    models: list[BuiltInSpeechModel] = []
    for voice_id, display_name in (
        ("female", "SoAI Voice Female"),
        ("male", "SoAI Voice Male"),
    ):
        universal_id = generate_universal_id(BUILT_IN_SPEECH_RUNTIME, voice_id)
        if universal_id is None:
            raise StateError("Built-in speech requires a runtime and a voice identity.")
        models.append(BuiltInSpeechModel(voice_id, universal_id, display_name))
    return tuple(models)


def find_built_in_speech_model(
    identity: str, *, allow_public_id: bool = False
) -> BuiltInSpeechModel | None:
    return next(
        (
            model
            for model in built_in_speech_models()
            if identity == model.universal_id or (allow_public_id and identity == model.public_id)
        ),
        None,
    )


def built_in_speech_model_record(model: BuiltInSpeechModel) -> JSONDict:
    return {
        "universal_id": model.universal_id,
        "plugin": BUILT_IN_SPEECH_RUNTIME,
        "plugin_catalog_state": PLUGIN_STATE_PERSISTENT_READY,
        "model_id": model.voice_id,
        "source_model_id": model.voice_id,
        "display_name": model.display_name,
        "provider_id": None,
        "status": "active",
        "is_enabled": True,
        "parameter_version": 0,
        "capabilities": [],
        "tags": [],
        "modalities": ["audio"],
    }
