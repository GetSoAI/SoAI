"""SoAI - Studio tool delivery at the verified original edit size [backend/core/studio/original_edit_delivery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.built_in_image_identity import built_in_sharp_upscaler_id
from core.media.image_contracts import ImageEditIntent, ImageFollowUpUpscale
from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest
    from core.studio.input_assets import ImageTaskAssets

__all__ = ("OriginalEditDelivery",)


@dataclass(frozen=True, slots=True)
class OriginalEditDelivery:
    upscaler_model: str | None = None

    def __post_init__(self) -> None:
        if self.upscaler_model is not None:
            require_canonical_trimmed_json_text(
                self.upscaler_model,
                error_message="Original edit delivery requires a model identity.",
            )

    def to_dict(self) -> JSONDict:
        return {"upscaler_model": self.upscaler_model} if self.upscaler_model is not None else {}

    @classmethod
    def from_dict(cls, value: JSONValue) -> OriginalEditDelivery:
        if not is_json_dict(value) or set(value) - {"upscaler_model"}:
            raise ValidationError("Original edit delivery intent is invalid.")
        if "upscaler_model" not in value:
            return cls()
        return cls(
            require_canonical_trimmed_json_text(
                value["upscaler_model"],
                error_message="Original edit delivery requires a model identity.",
            )
        )

    def require_pending(self, request: ImageRequest) -> ImageEditIntent:
        if (
            not isinstance(request, ImageEditIntent)
            or request.output_size is not None
            or request.follow_up_upscale is not None
        ):
            raise ValidationError("Original edit delivery conflicts with the image request.")
        return request

    def resolve(
        self, request: ImageRequest, assets: ImageTaskAssets, *, use_sharp: bool = False
    ) -> ImageEditIntent:
        edit = self.require_pending(request)
        if not assets.inputs:
            raise build_image_request_validation_error(
                "Original delivery requires verified dimensions for the first reference.",
                param="image",
            )
        geometry = assets.inputs[0].source_geometry
        if use_sharp and self.upscaler_model is not None:
            raise ValidationError("An explicitly selected edit upscaler cannot be replaced.")
        upscaler = built_in_sharp_upscaler_id() if use_sharp else self.upscaler_model
        if upscaler is None:
            return replace(edit, output_size=geometry)
        return replace(edit, follow_up_upscale=ImageFollowUpUpscale(upscaler, geometry))

    def pending_request(self, request: ImageRequest) -> ImageEditIntent:
        if not isinstance(request, ImageEditIntent):
            raise ValidationError("Original edit delivery requires an edit.")
        follow_up = request.follow_up_upscale
        model = follow_up.model if follow_up is not None else None
        if (
            model != self.upscaler_model
            and not (self.upscaler_model is None and model == built_in_sharp_upscaler_id())
        ) or (request.output_size is not None and follow_up is not None):
            raise ValidationError("Original edit delivery differs from the accepted upscaler.")
        return replace(request, output_size=None, follow_up_upscale=None)

    def validate_accepted(self, request: ImageRequest, assets: ImageTaskAssets) -> None:
        pending = self.pending_request(request)
        use_sharp = (
            self.upscaler_model is None
            and isinstance(request, ImageEditIntent)
            and request.follow_up_upscale is not None
        )
        if self.resolve(pending, assets, use_sharp=use_sharp) != request:
            raise ValidationError("Accepted edit size differs from the verified original.")
