"""SoAI - Studio delivery encoding and quality [backend/core/studio/delivery_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_numbers import require_int_in_range_strict

if TYPE_CHECKING:
    from core.media.image_encoding import ImageEncodedFormat


__all__ = (
    "StudioDeliveryEncoding",
    "read_studio_delivery_fields",
    "require_studio_output_encoding",
)


@dataclass(frozen=True, slots=True)
class StudioDeliveryEncoding:
    content_type: ImageEncodedFormat | None = None
    quality: int | None = None

    def request_fields(self) -> JSONDict:
        fields: JSONDict = {
            "delivery_format": (
                self.content_type.removeprefix("image/") if self.content_type else "default"
            )
        }
        if self.quality is not None:
            fields["delivery_quality"] = self.quality
        return fields


def read_studio_delivery_fields(fields: JSONDict) -> StudioDeliveryEncoding | None:
    if "delivery_format" not in fields and "delivery_quality" not in fields:
        return None
    image_format = fields.pop("delivery_format", None)
    content_type: ImageEncodedFormat | None
    match image_format:
        case "default":
            content_type = None
        case "jpeg":
            content_type = "image/jpeg"
        case "png":
            content_type = "image/png"
        case "webp":
            content_type = "image/webp"
        case _:
            raise build_image_request_validation_error(
                "Choose Default, JPEG, PNG, or WebP.",
                param="delivery_format",
                reason="image_request_field_invalid",
            )
    if "delivery_quality" not in fields:
        return StudioDeliveryEncoding(content_type)
    message = "Choose an integer output quality from 1 to 10 for JPEG, PNG, or WebP."
    if content_type is None:
        raise build_image_request_validation_error(
            message, param="delivery_quality", reason="image_request_field_invalid"
        )
    try:
        quality = require_int_in_range_strict(
            fields.pop("delivery_quality"), minimum=1, maximum=10, error_message=message
        )
    except ValidationError as error:
        raise build_image_request_validation_error(
            message, param="delivery_quality", reason="image_request_field_invalid"
        ) from error
    return StudioDeliveryEncoding(content_type, quality)


def require_studio_output_encoding(value: JSONValue) -> JSONDict:
    if is_json_dict(value) and set(value) in ({"format"}, {"format", "quality"}):
        fields = {"delivery_format": value["format"]}
        if "quality" in value:
            fields["delivery_quality"] = value["quality"]
        encoding = read_studio_delivery_fields(fields)
        if encoding is not None and (encoding.content_type is None or encoding.quality is not None):
            return dict(value)
    raise build_image_request_validation_error(
        "Choose Default or a concrete output format with quality from 1 to 10.",
        param="delivery_quality",
        reason="image_request_field_invalid",
    )
