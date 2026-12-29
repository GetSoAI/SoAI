"""SoAI - Model execution declaration validation [backend/core/models/execution_declarations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.errors.exceptions import ValidationError
from core.openai.image_request_support import validate_image_request_support_declaration
from core.types.json import JSONDict

__all__ = ("validate_model_execution_declarations",)


def validate_model_execution_declarations(models: Mapping[str, JSONDict]) -> None:
    for model in models.values():
        if "image_request_support" in model:
            validate_image_request_support_declaration(model["image_request_support"])
        if "instruction_text_execution" in model and not isinstance(
            model["instruction_text_execution"], bool
        ):
            raise ValidationError("Model instruction_text_execution must be a boolean.")
        if "speech_model_aliases" in model:
            aliases = model["speech_model_aliases"]
            if (
                not isinstance(aliases, list)
                or any(
                    not isinstance(alias, str) or not alias or alias != alias.strip()
                    for alias in aliases
                )
                or len(set(aliases)) != len(aliases)
            ):
                raise ValidationError(
                    "Model speech_model_aliases must contain unique nonempty strings."
                )
