"""SoAI - Built-in image model identities [backend/core/media/built_in_image_identity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from core.errors.exceptions import StateError
from core.models.universal_id import generate_universal_id
from core.types.json import JSONDict

__all__ = (
    "BACK_PROJECTION_PASSES",
    "BuiltInImageModel",
    "built_in_image_models",
    "find_built_in_image_model",
    "find_built_in_image_runtime",
    "is_built_in_image_runtime",
    "SHARP_MODEL_ID",
    "built_in_image_identity",
    "built_in_sharp_upscaler_id",
    "is_built_in_image_universal_id",
)

BACK_PROJECTION_PASSES = 8
_ENLARGING_FACTORS = (1, 2, 3, 4)
SHARP_MODEL_ID = "sharp"


def built_in_image_identity(model_id: str) -> tuple[str, str]:
    runtime = f"builtin{model_id}"
    universal_id = generate_universal_id(runtime, model_id)
    if universal_id is None:
        raise StateError("Built-in image models require a runtime and a model identity.")
    return runtime, universal_id


def built_in_sharp_upscaler_id() -> str:
    _runtime, universal_id = built_in_image_identity(SHARP_MODEL_ID)
    return universal_id


@dataclass(frozen=True, slots=True)
class BuiltInImageModel:
    runtime: str
    model_id: str
    universal_id: str
    display_name: str
    scale_factors: tuple[int, ...]
    settings: JSONDict

    @property
    def profile_id(self) -> str:
        return f"builtin-{self.model_id}-resize"


def _model(
    model_id: str, display_name: str, scale_factors: tuple[int, ...], settings: JSONDict
) -> BuiltInImageModel:
    runtime, universal_id = built_in_image_identity(model_id)
    return BuiltInImageModel(runtime, model_id, universal_id, display_name, scale_factors, settings)


@cache
def built_in_image_models() -> tuple[BuiltInImageModel, ...]:
    return (
        _model("lanczos3", "Lanczos3", (1,), {"kernel": "lanczos3"}),
        _model(
            SHARP_MODEL_ID,
            "Sharp",
            _ENLARGING_FACTORS,
            {"kernel": "lanczos3", "back_projection_passes": BACK_PROJECTION_PASSES},
        ),
        _model("pixel", "Pixel", _ENLARGING_FACTORS, {"kernel": "nearest"}),
    )


def find_built_in_image_runtime(plugin_name: str | None) -> BuiltInImageModel | None:
    return next((model for model in built_in_image_models() if model.runtime == plugin_name), None)


def find_built_in_image_model(universal_id: str | None) -> BuiltInImageModel | None:
    return next(
        (model for model in built_in_image_models() if model.universal_id == universal_id), None
    )


def is_built_in_image_runtime(plugin_name: str | None) -> bool:
    return find_built_in_image_runtime(plugin_name) is not None


def is_built_in_image_universal_id(universal_id: str | None) -> bool:
    return find_built_in_image_model(universal_id) is not None
