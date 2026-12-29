"""SoAI - Inspected image runtime outcomes [backend/core/media/image_runtime_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from core.errors.payload import ErrorPublicPayload
from core.media.image_contracts import ImageGeometry

if TYPE_CHECKING:
    type ImageRuntimeOutcome = ImageProducedOutput | ImageBlockedOutput | ImageFailedOutput

__all__ = (
    "ImageExecutionProvenance",
    "ImageProducedOutput",
    "ImageBlockedOutput",
    "ImageFailedOutput",
    "ImageRuntimeResult",
)


@dataclass(frozen=True, slots=True)
class ImageExecutionProvenance:
    model: str
    parameter_profile_id: str


@dataclass(frozen=True, slots=True)
class ImageProducedOutput:
    index: int
    image_bytes: bytes
    content_type: str
    geometry: ImageGeometry
    sha256_hex: str
    actual_seed: str | None
    type: Literal["produced"] = "produced"


@dataclass(frozen=True, slots=True)
class ImageBlockedOutput:
    index: int
    reason: Literal["content_filter"] = "content_filter"
    type: Literal["blocked"] = "blocked"


@dataclass(frozen=True, slots=True)
class ImageFailedOutput:
    index: int
    error: ErrorPublicPayload
    type: Literal["failed"] = "failed"


@dataclass(frozen=True, slots=True)
class ImageRuntimeResult:
    outcomes: tuple[ImageRuntimeOutcome, ...]
    provenance: ImageExecutionProvenance
