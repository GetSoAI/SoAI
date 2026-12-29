"""SoAI - Studio recipe provenance references [backend/core/studio/recipe_provenance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import SecurityError, ValidationError
from core.media.image_request_codec import decode_image_request
from core.media.image_request_errors import build_image_request_validation_error
from core.studio.delivery_encoding import StudioDeliveryEncoding, read_studio_delivery_fields
from core.studio.output_count import require_studio_output_index, require_studio_total_count
from core.studio.tool_operations import LOCAL_IMAGE_TOOL_NAMES, image_tool_operation
from core.tasks.identifiers import require_task_id
from core.tool_calls.current_tool_call import CurrentToolCallIdentity
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strings import require_canonical_trimmed_json_text

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation, ImageRequest

__all__ = (
    "require_studio_tool_origin",
    "decode_studio_request",
    "validate_studio_provenance_references",
    "build_studio_origin",
    "validate_studio_origin",
)


def _invalid_reference(message: str, param: str) -> ValidationError:
    return build_image_request_validation_error(
        message, param=param, reason="image_request_field_invalid"
    )


def _require_identity(value: JSONValue, param: str, *, task: bool) -> str:
    message = f"{param} must be the identity returned by its owning Studio or translation result."
    try:
        if task:
            return require_task_id(value, error_message=message)
        return require_canonical_trimmed_json_text(value, error_message=message)
    except ValidationError as exception:
        raise _invalid_reference(message, param) from exception


def validate_studio_provenance_references(value: JSONValue) -> JSONDict:
    if not is_json_dict(value) or set(value).difference({"translation", "source_output"}):
        raise _invalid_reference(
            "Studio provenance accepts only translation and source_output.", "request"
        )
    result: JSONDict = {}
    if "source_output" in value:
        source = value["source_output"]
        if not is_json_dict(source) or set(source) != {"task_id", "index"}:
            raise _invalid_reference(
                "source_output requires exactly task_id and index.", "source_output"
            )
        try:
            index = require_studio_output_index(
                source["index"], error_message="source_output.index must be a valid output index."
            )
        except ValidationError as exception:
            raise _invalid_reference(exception.message, "source_output.index") from exception
        result["source_output"] = {
            "task_id": _require_identity(source["task_id"], "source_output.task_id", task=True),
            "index": index,
        }
    if "translation" in value:
        translation = value["translation"]
        if not is_json_dict(translation) or set(translation) not in (
            {"task_id", "positive_item_id"},
            {"task_id", "positive_item_id", "negative_item_id"},
        ):
            raise _invalid_reference(
                "translation requires task_id, positive_item_id and optionally negative_item_id.",
                "translation",
            )
        adopted: JSONDict = {
            "task_id": _require_identity(translation["task_id"], "translation.task_id", task=True)
        }
        for field in ("positive_item_id", "negative_item_id"):
            if field in translation:
                adopted[field] = _require_identity(
                    translation[field], f"translation.{field}", task=False
                )
        result["translation"] = adopted
    return result


def decode_studio_request(
    value: JSONValue, *, namespace: str
) -> tuple[ImageRequest, JSONDict, int | None, StudioDeliveryEncoding | None]:
    if not is_json_dict(value):
        return decode_image_request(value), {}, None, None
    request = dict(value)
    delivery = read_studio_delivery_fields(request)
    total_count = (
        require_studio_total_count(request.pop("total_count")) if "total_count" in request else None
    )
    references = validate_studio_provenance_references(
        {key: request.pop(key) for key in ("translation", "source_output") if key in request}
    )
    if "translation" in references and request.get("operation") == "image_upscale":
        raise build_image_request_validation_error(
            "Upscaling has no prompt, so it cannot adopt a translation. Remove translation.",
            param="translation",
            reason="translation_unsupported",
        )
    decoded = decode_image_request(request)
    if namespace == "studio_follow_up" and (
        decoded.operation != "image_upscale" or "source_output" not in references
    ):
        raise _invalid_reference(
            "Studio follow-up upscales require an upscale of a saved Studio output.",
            "source_output",
        )
    if total_count is not None:
        if namespace != "studio" or decoded.operation == "image_upscale":
            raise _invalid_reference(
                "Total images applies to Studio Generate and Edit.", "total_count"
            )
        if "image_count" in decoded.parameters:
            raise _invalid_reference(
                "Total images cannot be combined with an invocation output count.", "total_count"
            )
    return decoded, references, total_count, delivery


def build_studio_origin(
    tool_call_identity: CurrentToolCallIdentity | None, *, tool: bool
) -> JSONDict:
    if tool_call_identity is None:
        return {"type": "tool" if tool else "studio"}
    return {
        "type": "chat",
        "conversation_id": tool_call_identity.conv_id,
        "storage_call_id": tool_call_identity.storage_call_id,
    }


def validate_studio_origin(value: JSONValue) -> JSONDict:
    if not is_json_dict(value):
        raise ValidationError("Studio origin must be an object.")
    origin_type = value.get("type")
    if origin_type in ("studio", "tool") and set(value) == {"type"}:
        return value
    if origin_type != "chat" or set(value) != {"type", "conversation_id", "storage_call_id"}:
        raise ValidationError("Studio origin fields are invalid.")
    for field in ("conversation_id", "storage_call_id"):
        require_canonical_trimmed_json_text(
            value[field], error_message="Studio origin identity is invalid."
        )
    return value


def require_studio_tool_origin(
    identity: CurrentToolCallIdentity | None,
    *,
    user_id: int,
    namespace: str,
    operation: ImageOperation,
) -> None:
    if identity is None:
        return
    if (
        namespace != "studio_tool"
        or identity.user_id != user_id
        or identity.tool_name not in LOCAL_IMAGE_TOOL_NAMES
    ):
        raise SecurityError("Studio tool origin differs from its authenticated owner.")
    if image_tool_operation(identity.tool_name) != operation:
        raise SecurityError("Image tool origin operation differs from its request.")
