"""SoAI - Qualified image capture candidate facts [backend/core/studio/capture_candidate.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_contracts import ImageInputConstraints, ImageOperationDescriptor
from core.media.image_execution_binding import ImageExecutionBinding
from core.media.image_local_execution import LocalImageExecutionDeclaration
from core.media.image_source_constraints import resolve_image_input_constraints

if TYPE_CHECKING:
    from core.models.image_parameter_profile import ImageParameterProfile

__all__ = ("ImageCaptureCandidate", "validate_image_capture_candidates")


@dataclass(frozen=True, slots=True)
class ImageCaptureCandidate:
    universal_id: str
    plugin_name: str
    operation: ImageOperationDescriptor
    binding: ImageExecutionBinding
    local_execution: LocalImageExecutionDeclaration
    profile: ImageParameterProfile
    studio_edit_canvas: bool = False

    @property
    def constraints(self) -> ImageInputConstraints:
        return resolve_image_input_constraints(
            self.operation, studio_edit_canvas=self.studio_edit_canvas
        )


def validate_image_capture_candidates(candidates: tuple[ImageCaptureCandidate, ...]) -> None:
    if not candidates:
        raise ValidationError("Image capture preparation requires a qualified candidate.")
