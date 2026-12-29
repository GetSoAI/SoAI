"""SoAI - Independent admission of animation expansions [backend/core/media/vision_animation_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.media.vision_encoded_allowance import VisionEncodedAllowance
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from core.media.vision_image_contracts import PreparedVisionImage, VisionPreparationOptions

__all__ = ("VisionAnimationBudget",)


@dataclass(slots=True)
class VisionAnimationBudget:
    remaining_frames: int = 12
    remaining_pixels: int = 24_000_000
    remaining_encoded_chars: int = 16_777_216
    encoded_allowance: VisionEncodedAllowance = field(init=False)

    def __post_init__(self) -> None:
        self.encoded_allowance = VisionEncodedAllowance(self.remaining_encoded_chars, ())
        for limit in (self.remaining_frames, self.remaining_pixels, self.remaining_encoded_chars):
            require_non_negative_int_strict(
                limit, error_message="Animation allowances must be nonnegative."
            )

    def constrain(self, options: VisionPreparationOptions) -> VisionPreparationOptions:
        encoded_limit = options.maximum_animation_encoded_chars
        return replace(
            options,
            maximum_animation_frames=min(options.maximum_animation_frames, self.remaining_frames),
            maximum_animation_pixels=min(options.maximum_animation_pixels, self.remaining_pixels),
            maximum_animation_encoded_chars=min(
                self.remaining_encoded_chars,
                encoded_limit if encoded_limit is not None else options.maximum_encoded_chars,
            ),
        )

    def accept(self, prepared: PreparedVisionImage) -> None:
        if prepared.total_frames == 1:
            return
        frame_count = len(prepared.frames)
        pixels = sum(frame.geometry.width * frame.geometry.height for frame in prepared.frames)
        encoded_chars = sum(4 * ((len(frame.data) + 2) // 3) for frame in prepared.frames)
        if (
            frame_count > self.remaining_frames
            or pixels > self.remaining_pixels
            or encoded_chars > self.remaining_encoded_chars
        ):
            raise StateError("Animation admission exceeded its retained allowance.")
        self.encoded_allowance = VisionEncodedAllowance(
            self.encoded_allowance.maximum_encoded_chars,
            self.encoded_allowance.member_sha256 + tuple(frame.sha256 for frame in prepared.frames),
        )
        self.remaining_frames -= frame_count
        self.remaining_pixels -= pixels
        self.remaining_encoded_chars -= encoded_chars
