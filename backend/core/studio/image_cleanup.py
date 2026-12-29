"""SoAI - Studio image cleanup results [backend/core/studio/image_cleanup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.studio.input_assets import validate_image_release_result

if TYPE_CHECKING:
    from core.errors.exceptions import SoAIError
    from core.studio.input_assets import ImageTaskAssets

__all__ = (
    "ImageInputReleaseResult",
    "ImagePrivateReleaseResult",
)


@dataclass(frozen=True, slots=True)
class ImageInputReleaseResult:
    assets: ImageTaskAssets
    complete: bool
    failure: SoAIError | None = None

    def __post_init__(self) -> None:
        validate_image_release_result(self.complete, self.failure)


@dataclass(frozen=True, slots=True)
class ImagePrivateReleaseResult:
    released: frozenset[int]
    complete: bool
    failure: SoAIError | None = None

    def __post_init__(self) -> None:
        validate_image_release_result(self.complete, self.failure, self.released)
