"""SoAI - Local image quantization requirements [backend/core/media/image_quantization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.config.gpu_binding import gpu_binding_selected_device_ids
from core.config.gpu_binding_devices import (
    collect_gpu_binding_available_entries,
    resolve_gpu_binding_selected_entries,
)
from core.errors.exceptions import ValidationError
from core.hardware.native_compatibility_assessment import has_current_gpu_inventory
from core.media.image_descriptor_decoding import decode_image_operation
from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONDict, JSONValue, is_json_dict, is_str_list
from core.validation.integers import is_strict_int
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from collections.abc import Mapping

    from core.media.image_contracts import ImageOperation


__all__ = (
    "ImageQuantizationRequirements",
    "image_quantization_device_failure",
    "image_quantization_allows_operation",
    "require_image_model_quantization",
    "read_image_quantization",
)


@dataclass(frozen=True, slots=True)
class ImageQuantizationRequirements:
    format: str
    precision: str
    label: str
    source: str
    components: tuple[str, ...]
    gpu_type: str
    gpu_names: tuple[str, ...]
    minimum_free_bytes: int
    operations: tuple[ImageOperation, ...]

    def to_public_dict(self) -> JSONDict:
        return {
            "format": self.format,
            "precision": self.precision,
            "label": self.label,
            "source": self.source,
            "components": list(self.components),
            "gpu_names": list(self.gpu_names),
            "minimum_free_bytes": self.minimum_free_bytes,
        }


def read_image_quantization(value: JSONValue) -> ImageQuantizationRequirements | None:
    if not is_json_dict(value):
        return None
    format_name = coerce_optional_trimmed_str(value.get("format"))
    precision = coerce_optional_trimmed_str(value.get("precision"))
    label = coerce_optional_trimmed_str(value.get("label"))
    source = coerce_optional_trimmed_str(value.get("source"))
    components = value.get("components")
    gpu_type = coerce_optional_trimmed_str(value.get("gpu_type"))
    gpu_names = value.get("gpu_names")
    minimum = value.get("minimum_free_bytes")
    operations = value.get("operations")
    if (
        format_name is None
        or precision is None
        or label is None
        or source is None
        or any(
            len(item) > 128 or not item.isprintable()
            for item in (format_name, precision, label, source)
        )
    ):
        return None
    if (
        not is_str_list(components)
        or not components
        or not all(item.isidentifier() for item in components)
    ):
        return None
    if (
        gpu_type is None
        or not is_str_list(gpu_names)
        or not gpu_names
        or not is_strict_int(minimum)
        or minimum <= 0
    ):
        return None
    if not all(
        len(item) <= 128 and item.strip() and item.isprintable() for item in (*gpu_names, gpu_type)
    ):
        return None
    if not isinstance(operations, list) or not operations:
        return None
    try:
        qualified_operations: tuple[ImageOperation, ...] = tuple(
            decode_image_operation(operation) for operation in operations
        )
    except ValidationError:
        return None
    return ImageQuantizationRequirements(
        format_name,
        precision,
        label,
        source,
        tuple(components),
        gpu_type,
        tuple(name.strip() for name in gpu_names),
        minimum,
        qualified_operations,
    )


def require_image_model_quantization(
    model_info: JSONDict,
) -> ImageQuantizationRequirements | None:
    requirements = read_image_quantization(model_info.get("image_quantization"))
    if requirements is None and "image_quantization" in model_info:
        raise build_image_request_validation_error(
            "The selected image model has invalid quantization metadata. Rediscover the model.",
            reason="image_contract_invalid",
        )
    return requirements


def image_quantization_allows_operation(
    requirements: ImageQuantizationRequirements | None, operation: ImageOperation
) -> bool:
    return requirements is None or operation in requirements.operations


def image_quantization_device_failure(
    requirements: ImageQuantizationRequirements,
    gpu_binding: JSONValue,
    inventory: Mapping[str, JSONValue],
) -> str | None:
    if not has_current_gpu_inventory(inventory):
        return "image_quantization_hardware_unavailable"
    try:
        selected = gpu_binding_selected_device_ids(gpu_binding)
        devices = (
            resolve_gpu_binding_selected_entries(inventory, selected)
            if selected
            else [
                device
                for device in collect_gpu_binding_available_entries(inventory)
                if device.get("type") == requirements.gpu_type
            ]
        )
    except ValidationError:
        return "image_quantization_gpu"
    if not devices:
        return "image_quantization_gpu"
    if len(devices) > 1:
        return "image_quantization_select_gpu"
    device = devices[0]
    if (
        device.get("type") != requirements.gpu_type
        or device.get("name") not in requirements.gpu_names
    ):
        return "image_quantization_gpu"
    capacity = device.get("memory_total_bytes")
    if not is_strict_int(capacity) or capacity <= 0:
        return "image_quantization_hardware_unavailable"
    return "image_quantization_memory" if capacity < requirements.minimum_free_bytes else None
