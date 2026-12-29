"""SoAI - Core-owned built-in image resize models, identities and contracts [backend/core/media/built_in_image_runtime.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib

import numpy
import PIL

from core.media.built_in_image_identity import BuiltInImageModel
from core.media.image_contracts import (
    ImageDimensionGrid,
    ImageGeometry,
    ImageMaskConstraint,
    ImageModelDescriptor,
    ImageOperationDescriptor,
    ImageOutputConstraint,
    ImagePromptConstraint,
    ImageReferenceConstraint,
    ImageSourcePreparation,
    ImageUpscaleConstraint,
)
from core.media.image_descriptor_encoding import encode_image_model_descriptor
from core.media.image_geometry import encode_image_size_constraint
from core.media.image_local_execution import LocalImageExecutionDeclaration
from core.media.image_source_constraints import (
    MAXIMUM_FITTED_SOURCE_PIXELS,
    encode_image_source_preparation,
    encode_image_upscale_constraint,
)
from core.serialization.json import serialize_json_compact_stable_strict
from core.state.state_names import PLUGIN_STATE_PERSISTENT_READY
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict

__all__ = (
    "BUILT_IN_IMAGE_RUNTIME_STATE",
    "BUILT_IN_IMAGE_SCALE_PARAMETER",
    "built_in_image_execution_declaration",
    "built_in_image_model_descriptor",
    "built_in_image_model_record",
    "built_in_image_parameter_schema",
)

BUILT_IN_IMAGE_RUNTIME_STATE = PLUGIN_STATE_PERSISTENT_READY
BUILT_IN_IMAGE_SCALE_PARAMETER = "image-scale"
_CONTENT_TYPES = ("image/png", "image/jpeg", "image/webp")
_EXECUTION_PIXELS = 4096 * 4096
_EXECUTION_BYTES = _EXECUTION_PIXELS * 4
_MAXIMUM_SIDE = 16384


def _roles(model: BuiltInImageModel) -> tuple[tuple[str, str, int, int, str], ...]:
    return (
        ("image-width", "width", 1, _MAXIMUM_SIDE, "Resize execution width."),
        ("image-height", "height", 1, _MAXIMUM_SIDE, "Resize execution height."),
        ("image-count", "image_count", 1, 1, "Resize output count."),
        (
            BUILT_IN_IMAGE_SCALE_PARAMETER,
            "scale_factor",
            1,
            max(model.scale_factors),
            "Resize scale factor.",
        ),
    )


def _upscale(model: BuiltInImageModel) -> ImageUpscaleConstraint:
    return ImageUpscaleConstraint(model.scale_factors, True, _EXECUTION_PIXELS, 1)


def _operation(model: BuiltInImageModel) -> ImageOperationDescriptor:
    return ImageOperationDescriptor(
        operation="image_upscale",
        parameter_profile_id=model.profile_id,
        references=ImageReferenceConstraint(
            minimum_count=1,
            maximum_count=1,
            content_types=_CONTENT_TYPES,
            maximum_bytes=_EXECUTION_BYTES,
            maximum_pixels=_EXECUTION_PIXELS,
            maximum_total_bytes=_EXECUTION_BYTES,
            maximum_total_pixels=_EXECUTION_PIXELS,
            alpha="preserve",
            preparation=ImageSourcePreparation("fit", MAXIMUM_FITTED_SOURCE_PIXELS, 1, 1000),
        ),
        mask=ImageMaskConstraint("forbidden"),
        prompt=ImagePromptConstraint("none", ()),
        size=ImageDimensionGrid(
            ImageGeometry(1, 1),
            ImageGeometry(_MAXIMUM_SIDE, _MAXIMUM_SIDE),
            ImageGeometry(1, 1),
            _EXECUTION_PIXELS,
        ),
        outputs=ImageOutputConstraint(
            minimum_count=1,
            maximum_count=1,
            content_types=_CONTENT_TYPES,
            maximum_bytes=_EXECUTION_BYTES,
            maximum_pixels=_EXECUTION_PIXELS,
            maximum_total_bytes=_EXECUTION_BYTES,
            maximum_total_pixels=_EXECUTION_PIXELS,
            preservation="guided",
        ),
        upscale=_upscale(model),
    )


def built_in_image_model_descriptor(model: BuiltInImageModel) -> ImageModelDescriptor:
    return ImageModelDescriptor((_operation(model),))


def built_in_image_parameter_schema(model: BuiltInImageModel) -> JSONDict:
    operation = _operation(model)
    roles = _roles(model)
    return {
        "parameters": {
            name: {
                "category": "generation",
                "description": description,
                "group": "inference",
                "has_default": True,
                "default": minimum,
                "minimum": minimum,
                "maximum": maximum,
                "request_fields": {},
                "requires_reload": False,
                "semantic_role": role,
                "type": "integer",
            }
            for name, role, minimum, maximum, description in roles
        },
        "image_operation_profiles": {
            model.profile_id: {
                "operation": operation.operation,
                "parameter_refs": [name for name, *_rest in roles],
                "parameter_overrides": {},
                "preparation": encode_image_source_preparation(operation.references.preparation),
                "size": encode_image_size_constraint(operation.size),
                "upscale": encode_image_upscale_constraint(_upscale(model)),
            }
        },
    }


def built_in_image_execution_declaration(
    model: BuiltInImageModel,
) -> LocalImageExecutionDeclaration:
    definition: JSONDict = {
        "model": model.model_id,
        "scale_factors": list(model.scale_factors),
        "settings": model.settings,
        "pillow": PIL.__version__,
        "numpy": numpy.__version__,
    }
    return LocalImageExecutionDeclaration(
        artifact_revision=f"pillow-{PIL.__version__}-numpy-{numpy.__version__}",
        artifact_checksums=freeze_json_dict(
            {
                "definition": hashlib.sha256(
                    serialize_json_compact_stable_strict(definition).encode()
                ).hexdigest()
            }
        ),
        pipeline_implementation=f"core.{model.model_id}",
    )


def built_in_image_model_record(model: BuiltInImageModel) -> JSONDict:
    return {
        "universal_id": model.universal_id,
        "plugin": model.runtime,
        "plugin_catalog_state": BUILT_IN_IMAGE_RUNTIME_STATE,
        "model_id": model.model_id,
        "source_model_id": model.model_id,
        "display_name": model.display_name,
        "description": None,
        "provider_id": None,
        "status": "active",
        "is_enabled": True,
        "parameter_version": 0,
        "capabilities": [],
        "tags": [],
        "modalities": ["vision"],
        "image_descriptor": encode_image_model_descriptor(built_in_image_model_descriptor(model)),
        "local_image_execution": built_in_image_execution_declaration(model).to_dict(),
    }
