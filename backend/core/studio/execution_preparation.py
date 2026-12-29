"""SoAI - Studio image execution preparation records [backend/core/studio/execution_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.media.image_contracts import ImageInputConstraints
from core.studio.capture_candidate import ImageCaptureCandidate, validate_image_capture_candidates

if TYPE_CHECKING:
    from core.studio.accepted_candidate import ImageAcceptedCandidate
    from core.studio.input_assets import ImageTaskAssets
    from core.tasks.orchestration_context import OrchestrationContext
    from core.tasks.task import Task

__all__ = (
    "ImageCapturePreparation",
    "ImagePreparedExecution",
)


@dataclass(frozen=True, slots=True)
class ImagePreparedExecution:
    task: Task
    accepted_candidates: tuple[ImageAcceptedCandidate, ...]
    assets: ImageTaskAssets


@dataclass(frozen=True, slots=True)
class ImageCapturePreparation:
    candidates: tuple[ImageCaptureCandidate, ...]
    context: OrchestrationContext

    def __post_init__(self) -> None:
        validate_image_capture_candidates(self.candidates)

    @property
    def policies(self) -> tuple[ImageInputConstraints, ...]:
        return tuple(dict.fromkeys(candidate.constraints for candidate in self.candidates))
