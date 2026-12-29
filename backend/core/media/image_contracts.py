"""SoAI - Neutral image operation descriptors [backend/core/media/image_contracts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeGuard

from core.types.dict import FrozenJsonDict

if TYPE_CHECKING:
    from core.types.json import JSONValue

    type ImageOperation = Literal["image_generation", "image_edit", "image_upscale"]
    type ImagePromptSemantics = Literal["result_description", "instruction", "none"]
    type ImageMaskMode = Literal["forbidden", "optional", "required"]
    type ImagePreservation = Literal["not_applicable", "guided", "exact"]
    type ImageSourcePreparationPolicy = Literal["preserve", "fit"]
    type ImageSizeConstraint = ImageFixedSizes | ImageDimensionGrid
    type ImageRequest = ImageGenerationIntent | ImageEditIntent | ImageUpscaleIntent
    type ImageDeliveryFraming = Literal["center", "contain", "cover"]

__all__ = (
    "IMAGE_CONTENT_TYPES",
    "IMAGE_MAXIMUM_OUTPUT_COUNT",
    "ImageInputReference",
    "ImageFollowUpUpscale",
    "ImageGenerationIntent",
    "ImageEditIntent",
    "ImageUpscaleIntent",
    "image_runtime_extension_fields",
    "image_canonical_parameter_roles",
    "IMAGE_REQUEST_PARAMETER_ROLES",
    "image_request_parameter_role",
    "is_image_operation",
    "ImageTokenizerBudget",
    "ImageGeometry",
    "ImageFixedSizes",
    "ImageDimensionGrid",
    "ImageSourcePreparation",
    "ImageReferenceConstraint",
    "ImageMaskConstraint",
    "ImageInputConstraints",
    "ImagePromptConstraint",
    "ImageOutputConstraint",
    "ImageUpscaleConstraint",
    "ImageOperationDescriptor",
    "ImageModelDescriptor",
)

IMAGE_CONTENT_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
IMAGE_MAXIMUM_OUTPUT_COUNT = 10
_IMAGE_OPERATIONS: tuple[ImageOperation, ...] = ("image_generation", "image_edit", "image_upscale")

IMAGE_REQUEST_PARAMETER_ROLES = (
    ("width", "width"),
    ("height", "height"),
    ("n", "image_count"),
    ("num_inference_steps", "num_inference_steps"),
    ("guidance_scale", "guidance_scale"),
    ("true_cfg_scale", "true_cfg_scale"),
    ("strength", "strength"),
    ("negative_prompt", "negative_prompt"),
    ("seed", "image_seed"),
    ("scale_factor", "scale_factor"),
)


def is_image_operation(value: JSONValue) -> TypeGuard[ImageOperation]:
    return value in _IMAGE_OPERATIONS


def image_runtime_extension_fields() -> frozenset[str]:
    return frozenset(
        field
        for field, _role in IMAGE_REQUEST_PARAMETER_ROLES
        if field not in {"width", "height", "n", "scale_factor"}
    )


def image_request_parameter_role(field: str) -> str | None:
    return next((role for name, role in IMAGE_REQUEST_PARAMETER_ROLES if name == field), None)


def image_canonical_parameter_roles() -> frozenset[str]:
    return frozenset(role for _field, role in IMAGE_REQUEST_PARAMETER_ROLES)


@dataclass(frozen=True, slots=True)
class ImageGeometry:
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class ImageFixedSizes:
    sizes: tuple[ImageGeometry, ...]
    type: Literal["fixed_sizes"] = "fixed_sizes"


@dataclass(frozen=True, slots=True)
class ImageDimensionGrid:
    minimum: ImageGeometry
    maximum: ImageGeometry
    alignment: ImageGeometry
    maximum_pixels: int
    type: Literal["dimension_grid"] = "dimension_grid"


@dataclass(frozen=True, slots=True)
class ImageSourcePreparation:
    policy: ImageSourcePreparationPolicy
    maximum_source_pixels: int
    alignment: int
    aspect_tolerance_permille: int
    maximum_aspect_ratio: int | None = None


@dataclass(frozen=True, slots=True)
class ImageReferenceConstraint:
    minimum_count: int
    maximum_count: int
    content_types: tuple[str, ...]
    maximum_bytes: int
    maximum_pixels: int
    maximum_total_bytes: int
    maximum_total_pixels: int
    alpha: Literal["preserve", "reject"]
    preparation: ImageSourcePreparation


@dataclass(frozen=True, slots=True)
class ImageMaskConstraint:
    mode: ImageMaskMode


@dataclass(frozen=True, slots=True)
class ImageInputConstraints:
    references: ImageReferenceConstraint
    mask: ImageMaskConstraint
    maximum_execution_geometry: ImageGeometry | None = None
    allow_upscale_padding: bool = False


@dataclass(frozen=True, slots=True)
class ImageTokenizerBudget:
    tokenizer: str
    positive_tokens: int
    negative_tokens: int | None


@dataclass(frozen=True, slots=True)
class ImagePromptConstraint:
    semantics: ImagePromptSemantics
    tokenizers: tuple[ImageTokenizerBudget, ...]


@dataclass(frozen=True, slots=True)
class ImageOutputConstraint:
    minimum_count: int
    maximum_count: int
    content_types: tuple[str, ...]
    maximum_bytes: int
    maximum_pixels: int
    maximum_total_bytes: int
    maximum_total_pixels: int
    preservation: ImagePreservation


@dataclass(frozen=True, slots=True)
class ImageUpscaleConstraint:
    scale_factors: tuple[int, ...]
    preserve_aspect_ratio: bool
    maximum_source_pixels: int
    source_alignment: int


@dataclass(frozen=True, slots=True)
class ImageOperationDescriptor:
    operation: ImageOperation
    parameter_profile_id: str
    references: ImageReferenceConstraint
    mask: ImageMaskConstraint
    prompt: ImagePromptConstraint
    size: ImageSizeConstraint
    outputs: ImageOutputConstraint
    upscale: ImageUpscaleConstraint | None


@dataclass(frozen=True, slots=True)
class ImageModelDescriptor:
    operations: tuple[ImageOperationDescriptor, ...]


@dataclass(frozen=True, slots=True)
class ImageInputReference:
    workspace_path: str
    expected_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class ImageFollowUpUpscale:
    model: str
    output_size: ImageGeometry


@dataclass(frozen=True, slots=True)
class ImageGenerationIntent:
    model: str
    prompt: str
    parameters: FrozenJsonDict
    overrides: FrozenJsonDict
    operation: Literal["image_generation"] = "image_generation"
    output_size: ImageGeometry | None = None
    follow_up_upscale: ImageFollowUpUpscale | None = None
    noise_percent: int | None = None


@dataclass(frozen=True, slots=True)
class ImageEditIntent:
    model: str
    prompt: str
    references: tuple[ImageInputReference, ...]
    mask: ImageInputReference | None
    parameters: FrozenJsonDict
    overrides: FrozenJsonDict
    operation: Literal["image_edit"] = "image_edit"
    output_size: ImageGeometry | None = None
    follow_up_upscale: ImageFollowUpUpscale | None = None
    noise_percent: int | None = None


@dataclass(frozen=True, slots=True)
class ImageUpscaleIntent:
    model: str
    source: ImageInputReference
    target: ImageGeometry
    parameters: FrozenJsonDict
    overrides: FrozenJsonDict
    operation: Literal["image_upscale"] = "image_upscale"
    noise_percent: int | None = None
