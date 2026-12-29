"""SoAI - Image descriptor JSON serialization [backend/core/media/image_descriptor_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.media.image_contracts import (
    ImageModelDescriptor,
    ImageOperationDescriptor,
    ImageOutputConstraint,
    ImageReferenceConstraint,
)
from core.media.image_descriptor_decoding import decode_image_model_descriptor
from core.media.image_geometry import encode_image_size_constraint
from core.media.image_source_constraints import (
    encode_image_source_preparation,
    encode_image_upscale_constraint,
)
from core.types.json import JSONDict

__all__ = ("encode_image_model_descriptor", "encode_image_operation_descriptor")


def _resource_limits(value: ImageReferenceConstraint | ImageOutputConstraint) -> JSONDict:
    return {
        "minimum_count": value.minimum_count,
        "maximum_count": value.maximum_count,
        "content_types": list(value.content_types),
        "maximum_bytes": value.maximum_bytes,
        "maximum_pixels": value.maximum_pixels,
        "maximum_total_bytes": value.maximum_total_bytes,
        "maximum_total_pixels": value.maximum_total_pixels,
    }


def encode_image_operation_descriptor(value: ImageOperationDescriptor) -> JSONDict:
    references = _resource_limits(value.references)
    references["alpha"] = value.references.alpha
    references["preparation"] = encode_image_source_preparation(value.references.preparation)
    outputs = _resource_limits(value.outputs)
    outputs["preservation"] = value.outputs.preservation
    return {
        "operation": value.operation,
        "parameter_profile_id": value.parameter_profile_id,
        "references": references,
        "mask": {"mode": value.mask.mode},
        "prompt": {
            "semantics": value.prompt.semantics,
            "tokenizers": [
                {
                    "tokenizer": budget.tokenizer,
                    "positive_tokens": budget.positive_tokens,
                    "negative_tokens": budget.negative_tokens,
                }
                for budget in value.prompt.tokenizers
            ],
        },
        "size": encode_image_size_constraint(value.size),
        "outputs": outputs,
        "upscale": encode_image_upscale_constraint(value.upscale),
    }


def encode_image_model_descriptor(value: ImageModelDescriptor) -> JSONDict:
    result: JSONDict = {
        "operations": [
            encode_image_operation_descriptor(operation) for operation in value.operations
        ]
    }
    decode_image_model_descriptor(result)
    return result
