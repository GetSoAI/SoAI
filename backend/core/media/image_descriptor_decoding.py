"""SoAI - Strict image descriptor decoding [backend/core/media/image_descriptor_decoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    IMAGE_CONTENT_TYPES,
    IMAGE_MAXIMUM_OUTPUT_COUNT,
    ImageMaskConstraint,
    ImageModelDescriptor,
    ImageOperationDescriptor,
    ImageOutputConstraint,
    ImagePromptConstraint,
    ImageReferenceConstraint,
    ImageTokenizerBudget,
    is_image_operation,
)
from core.media.image_geometry import decode_image_size_constraint
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_source_constraints import (
    decode_image_source_preparation,
    decode_image_upscale_constraint,
    require_complete_image_record,
    validate_image_source_preparation,
)
from core.types.json import JSONDict, JSONValue
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.record_fields import require_int, require_non_empty_str
from core.validation.strict_numbers import require_int_in_range_strict

if TYPE_CHECKING:
    from core.media.image_contracts import (
        ImageMaskMode,
        ImageOperation,
        ImagePreservation,
        ImagePromptSemantics,
    )

__all__ = (
    "decode_image_model_descriptor",
    "decode_image_operation",
    "require_image_model_descriptor",
)

_RESOURCE_FIELDS = frozenset(
    {
        "minimum_count",
        "maximum_count",
        "content_types",
        "maximum_bytes",
        "maximum_pixels",
        "maximum_total_bytes",
        "maximum_total_pixels",
    }
)


def decode_image_operation(value: JSONValue) -> ImageOperation:
    if is_image_operation(value):
        return value
    raise ValidationError("Image operation is unsupported.")


def _resources(
    value: JSONDict, *, minimum: int, maximum: int
) -> tuple[int, int, tuple[str, ...], int, int, int, int]:
    minimum_count = require_int_in_range_strict(
        value["minimum_count"],
        minimum=minimum,
        maximum=maximum,
        error_message="Image minimum count is invalid.",
    )
    maximum_count = require_int_in_range_strict(
        value["maximum_count"],
        minimum=minimum_count,
        maximum=maximum,
        error_message="Image maximum count is invalid.",
    )
    content_types = value["content_types"]
    if not isinstance(content_types, list) or not content_types:
        raise ValidationError("Image content types must be a nonempty array.")
    decoded_types = tuple(
        require_non_empty_str(content_type, label="content_type", build_error=ValidationError)
        for content_type in content_types
    )
    if len(set(decoded_types)) != len(decoded_types) or any(
        content_type not in IMAGE_CONTENT_TYPES for content_type in decoded_types
    ):
        raise ValidationError("Image content types are duplicate or unsupported.")
    maximum_bytes = require_int(
        value["maximum_bytes"], label="maximum_bytes", build_error=ValidationError, minimum=1
    )
    maximum_pixels = require_int(
        value["maximum_pixels"], label="maximum_pixels", build_error=ValidationError, minimum=1
    )
    total_bytes = require_int(
        value["maximum_total_bytes"],
        label="maximum_total_bytes",
        build_error=ValidationError,
        minimum=1,
    )
    total_pixels = require_int(
        value["maximum_total_pixels"],
        label="maximum_total_pixels",
        build_error=ValidationError,
        minimum=1,
    )
    if max(maximum_bytes, maximum_pixels, total_bytes, total_pixels) > JAVASCRIPT_SAFE_INTEGER_MAX:
        raise ValidationError("Image resource limits exceed the exact JSON integer domain.")
    if total_bytes < maximum_bytes or total_pixels < maximum_pixels:
        raise ValidationError("Aggregate image limits cannot be below per-image limits.")
    return (
        minimum_count,
        maximum_count,
        decoded_types,
        maximum_bytes,
        maximum_pixels,
        total_bytes,
        total_pixels,
    )


def _references(value: JSONValue) -> ImageReferenceConstraint:
    record = require_complete_image_record(
        value, _RESOURCE_FIELDS | {"alpha", "preparation"}, "Image references"
    )
    alpha = record["alpha"]
    if alpha not in ("preserve", "reject"):
        raise ValidationError("Image reference alpha policy is invalid.")
    resources = _resources(record, minimum=0, maximum=16)
    preparation = decode_image_source_preparation(record["preparation"])
    validate_image_source_preparation(preparation, maximum_pixels=resources[4])
    return ImageReferenceConstraint(
        *resources,
        alpha="preserve" if alpha == "preserve" else "reject",
        preparation=preparation,
    )


def _outputs(value: JSONValue) -> ImageOutputConstraint:
    record = require_complete_image_record(
        value, _RESOURCE_FIELDS | {"preservation"}, "Image outputs"
    )
    preservation = record["preservation"]
    if preservation not in ("not_applicable", "guided", "exact"):
        raise ValidationError("Image preservation policy is invalid.")
    resolved_preservation: ImagePreservation = (
        "not_applicable"
        if preservation == "not_applicable"
        else "guided" if preservation == "guided" else "exact"
    )
    return ImageOutputConstraint(
        *_resources(record, minimum=1, maximum=IMAGE_MAXIMUM_OUTPUT_COUNT),
        preservation=resolved_preservation,
    )


def _prompt(value: JSONValue) -> ImagePromptConstraint:
    record = require_complete_image_record(
        value, frozenset({"semantics", "tokenizers"}), "Image prompt"
    )
    semantics = record["semantics"]
    if semantics not in ("result_description", "instruction", "none"):
        raise ValidationError("Image prompt semantics are invalid.")
    tokenizers = record["tokenizers"]
    if not isinstance(tokenizers, list):
        raise ValidationError("Image tokenizer budgets must be an array.")
    decoded: list[ImageTokenizerBudget] = []
    for tokenizer in tokenizers:
        budget = require_complete_image_record(
            tokenizer,
            frozenset({"tokenizer", "positive_tokens", "negative_tokens"}),
            "Image tokenizer",
        )
        negative = budget["negative_tokens"]
        decoded.append(
            ImageTokenizerBudget(
                require_non_empty_str(
                    budget["tokenizer"], label="tokenizer", build_error=ValidationError
                ),
                require_int_in_range_strict(
                    budget["positive_tokens"],
                    minimum=1,
                    maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
                    error_message="Image positive token budget is invalid.",
                ),
                (
                    None
                    if negative is None
                    else require_int_in_range_strict(
                        negative,
                        minimum=1,
                        maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
                        error_message="Image negative token budget is invalid.",
                    )
                ),
            )
        )
    if len({budget.tokenizer for budget in decoded}) != len(decoded):
        raise ValidationError("Image tokenizer identities must be unique.")
    if (semantics == "none") != (not decoded):
        raise ValidationError("Image prompt semantics and tokenizer budgets disagree.")
    resolved_semantics: ImagePromptSemantics = (
        "result_description"
        if semantics == "result_description"
        else "instruction" if semantics == "instruction" else "none"
    )
    return ImagePromptConstraint(resolved_semantics, tuple(decoded))


def _descriptor(value: JSONValue) -> ImageOperationDescriptor:
    record = require_complete_image_record(
        value,
        frozenset(
            {
                "operation",
                "parameter_profile_id",
                "references",
                "mask",
                "prompt",
                "size",
                "outputs",
                "upscale",
            }
        ),
        "Image operation descriptor",
    )
    operation = decode_image_operation(record["operation"])
    references = _references(record["references"])
    mask_record = require_complete_image_record(record["mask"], frozenset({"mode"}), "Image mask")
    mask_mode = mask_record["mode"]
    if mask_mode not in ("forbidden", "optional", "required"):
        raise ValidationError("Image mask policy is invalid.")
    resolved_mask: ImageMaskMode = (
        "forbidden"
        if mask_mode == "forbidden"
        else "optional" if mask_mode == "optional" else "required"
    )
    prompt = _prompt(record["prompt"])
    outputs = _outputs(record["outputs"])
    upscale = decode_image_upscale_constraint(record["upscale"])
    if operation == "image_generation":
        if (
            references.maximum_count != 0
            or mask_mode != "forbidden"
            or prompt.semantics != "result_description"
            or outputs.preservation != "not_applicable"
            or references.preparation.policy != "preserve"
        ):
            raise ValidationError("Image generation constraints contradict its operation.")
    elif operation == "image_edit":
        if (
            references.minimum_count < 1
            or prompt.semantics == "none"
            or outputs.preservation == "not_applicable"
        ):
            raise ValidationError("Image edit constraints contradict its operation.")
    else:
        single_input_and_output = (
            references.minimum_count == 1
            and references.maximum_count == 1
            and outputs.minimum_count == 1
            and outputs.maximum_count == 1
        )
        prompt_free_upscale = (
            mask_mode == "forbidden"
            and prompt.semantics == "none"
            and outputs.preservation == "guided"
        )
        aligned_preparation = references.preparation.policy == "preserve" or (
            upscale is not None and references.preparation.alignment % upscale.source_alignment == 0
        )
        if not single_input_and_output or not prompt_free_upscale or not aligned_preparation:
            raise ValidationError("Image upscale constraints contradict its operation.")
    if (operation == "image_upscale") != (upscale is not None):
        raise ValidationError("Image upscale constraints are assigned to the wrong operation.")
    return ImageOperationDescriptor(
        operation,
        require_non_empty_str(
            record["parameter_profile_id"],
            label="parameter_profile_id",
            build_error=ValidationError,
        ),
        references,
        ImageMaskConstraint(resolved_mask),
        prompt,
        decode_image_size_constraint(record["size"]),
        outputs,
        upscale,
    )


def decode_image_model_descriptor(value: JSONValue) -> ImageModelDescriptor:
    record = require_complete_image_record(
        value, frozenset({"operations"}), "Image model descriptor"
    )
    operations = record["operations"]
    if not isinstance(operations, list) or not operations:
        raise ValidationError("Image model operations must be a nonempty array.")
    decoded = tuple(_descriptor(operation) for operation in operations)
    if len({operation.operation for operation in decoded}) != len(decoded):
        raise ValidationError("Image model operations must be unique.")
    return ImageModelDescriptor(decoded)


def require_image_model_descriptor(value: JSONValue) -> ImageModelDescriptor:
    try:
        return decode_image_model_descriptor(value)
    except ValidationError as exception:
        raise build_image_request_validation_error(
            "The model's image contract is invalid. Update its plugin and rediscover the model.",
            reason="image_contract_invalid",
        ) from exception
