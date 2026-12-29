"""SoAI - Studio image operations and public task types [backend/core/studio/image_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.media.image_contracts import ImageEditIntent
from core.tasks.type_catalog import TASK_TYPE_IMAGE_EDIT, TASK_TYPE_IMAGE_GENERATION

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation, ImageRequest
    from core.tasks.type_catalog import TaskTypeId

__all__ = ("IMAGE_OPERATION_TASK_TYPES", "studio_image_operations", "studio_noise_percent")

IMAGE_OPERATION_TASK_TYPES: tuple[tuple[ImageOperation, TaskTypeId], ...] = (
    ("image_generation", TASK_TYPE_IMAGE_GENERATION),
    ("image_edit", TASK_TYPE_IMAGE_EDIT),
    ("image_upscale", TASK_TYPE_IMAGE_EDIT),
)


def studio_image_operations() -> tuple[ImageOperation, ...]:
    return tuple(operation for operation, _ in IMAGE_OPERATION_TASK_TYPES)


def studio_noise_percent(request: ImageRequest) -> int | None:
    if (
        request.noise_percent is not None
        and isinstance(request, ImageEditIntent)
        and request.mask is not None
    ):
        return 0
    return request.noise_percent
