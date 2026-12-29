"""SoAI - OpenAI images request validation [backend/features/api/routes/openai/images_request_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.openai.image_request_support import build_image_request_requirements
from core.openai.request_fields import resolve_optional_model_name
from features.api.routes.openai.openai_default_model_resolution import (
    require_openai_default_model_id,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.runtime.context import ApiContext

__all__ = (
    "preprocess_openai_image_generation_request_json",
    "preprocess_openai_image_edit_request_json",
)

_EXTENDED_IMAGE_FIELDS = frozenset(
    {"background", "moderation", "output_compression", "output_format", "partial_images", "stream"}
)


async def preprocess_openai_image_generation_request_json(
    api_context: ApiContext, request_json: JSONDict
) -> None:
    request_json["_request_type"] = "image_generation"
    extended = bool(request_json.keys() & _EXTENDED_IMAGE_FIELDS) or request_json.get(
        "quality"
    ) in ("low", "medium", "high", "auto")
    request_json["model"] = await require_openai_default_model_id(
        api_context=api_context,
        explicit_model=resolve_optional_model_name(request_json),
        required_openai_capability="images",
        trace_id=None,
        config_default_dotted_key=(
            "API.OPENAI.DEFAULT_IMAGE_MODEL_GPT"
            if extended
            else "API.OPENAI.DEFAULT_IMAGE_MODEL_DALLE"
        ),
        image_request=build_image_request_requirements(request_json),
    )


async def preprocess_openai_image_edit_request_json(
    api_context: ApiContext, request_json: JSONDict
) -> None:
    request_json["_request_type"] = "image_edit"
    request_json["model"] = await require_openai_default_model_id(
        api_context=api_context,
        explicit_model=resolve_optional_model_name(request_json),
        required_openai_capability="image_edits",
        trace_id=None,
        config_default_dotted_key="API.OPENAI.DEFAULT_IMAGE_MODEL_GPT",
        image_request=build_image_request_requirements(request_json),
    )
