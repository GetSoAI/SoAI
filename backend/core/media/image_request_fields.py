"""SoAI - Image request field validation primitives [backend/core/media/image_request_fields.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.files.workspace_path_value import require_workspace_path_value
from core.media.image_contracts import ImageGeometry, ImageInputReference
from core.media.image_outcome_fields import is_safe_image_detail_identifier
from core.media.image_request_errors import (
    build_image_request_validation_error,
    image_request_field_path,
)
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.integers import is_strict_int
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.strict_numbers import require_int_in_range_strict

__all__ = (
    "decode_image_request_geometry",
    "decode_image_request_reference",
    "invalid_image_request_field",
    "require_image_noise_percent",
    "require_image_request_fields",
)


def invalid_image_request_field(
    message: str, param: str, reason: str = "image_request_field_invalid"
) -> ValidationError:
    return build_image_request_validation_error(message, param=param, reason=reason)


def require_image_noise_percent(value: JSONValue, *, field: str = "noise_percent") -> int:
    message = "Image noise must be a whole percentage from 0 to 100."
    try:
        return require_int_in_range_strict(value, minimum=0, maximum=100, error_message=message)
    except ValidationError as failure:
        raise invalid_image_request_field(message, field, "image_parameter_invalid") from failure


def require_image_request_fields(
    value: JSONDict,
    fields: frozenset[str],
    container: str,
    optional: frozenset[str] = frozenset(),
) -> None:
    for name in sorted(set(value) - fields - optional):
        raise invalid_image_request_field(
            (
                f"Remove the unsupported field '{name}'."
                if is_safe_image_detail_identifier(name)
                else "Remove the unsupported request field."
            ),
            (
                image_request_field_path(container, name)
                if container
                else (name if is_safe_image_detail_identifier(name) else "request")
            ),
            "image_request_field_unexpected",
        )
    for name in sorted(fields - set(value)):
        raise invalid_image_request_field(
            (
                "Unmasked image edits require mask: null. Add the mask field."
                if name == "mask"
                else f"The image request requires the field '{name}'."
            ),
            f"{container}.{name}" if container else name,
            "image_request_field_missing",
        )


def decode_image_request_reference(value: JSONValue, param: str) -> ImageInputReference:
    if not is_json_dict(value):
        raise invalid_image_request_field(
            "An image input must be an object with a workspace_path.", param
        )
    require_image_request_fields(
        value, frozenset({"workspace_path"}), param, frozenset({"expected_sha256"})
    )
    digest = value.get("expected_sha256")
    if digest is not None and (
        not isinstance(digest, str) or not is_canonical_sha256_hexdigest(digest)
    ):
        raise invalid_image_request_field(
            "expected_sha256 must be 64 lowercase hexadecimal characters or null.",
            f"{param}.expected_sha256",
        )
    try:
        workspace_path = require_workspace_path_value(
            value["workspace_path"], error_message="Image input requires a workspace path."
        )
    except ValidationError as exception:
        raise invalid_image_request_field(
            "workspace_path must be a workspace-relative file path.", f"{param}.workspace_path"
        ) from exception
    return ImageInputReference(workspace_path, digest)


def _image_dimension(value: JSONValue, param: str) -> int:
    if not is_strict_int(value) or not 1 <= value <= JAVASCRIPT_SAFE_INTEGER_MAX:
        raise invalid_image_request_field(f"{param} must be a positive integer.", param)
    return value


def decode_image_request_geometry(value: JSONValue, param: str) -> ImageGeometry:
    if not is_json_dict(value):
        raise invalid_image_request_field(
            f"{param} must be an object with width and height.", param
        )
    require_image_request_fields(value, frozenset({"width", "height"}), param)
    return ImageGeometry(
        _image_dimension(value["width"], f"{param}.width"),
        _image_dimension(value["height"], f"{param}.height"),
    )
