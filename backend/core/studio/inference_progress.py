"""SoAI - Transient Studio inference progress [backend/core/studio/inference_progress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.types.json import JSONDict
from core.validation.strict_numbers import coerce_optional_positive_int_strict

__all__ = ("StudioInferenceProgress", "read_image_step_counts")

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    type ImageStepSample = tuple[int, int] | tuple[None, None]
    type ImageStepReporter = Callable[[int | None, int | None], Awaitable[None]]


def read_image_step_counts(payload: JSONDict) -> ImageStepSample | None:
    if "completed_steps" in payload and "total_steps" in payload:
        if payload["completed_steps"] is None and payload["total_steps"] is None:
            return None, None
    completed = coerce_optional_positive_int_strict(payload.get("completed_steps"))
    total = coerce_optional_positive_int_strict(payload.get("total_steps"))
    if completed is None or total is None or not completed <= total <= 2**31 - 1:
        return None
    return completed, total


@dataclass(frozen=True, slots=True)
class StudioInferenceProgress:
    output_index: int
    revision: int
    completed_steps: int | None
    total_steps: int | None
    converting: bool = False

    def to_dict(self) -> JSONDict:
        return {
            "output_index": self.output_index,
            "revision": self.revision,
            "completed_steps": self.completed_steps,
            "total_steps": self.total_steps,
            **({"converting": True} if self.converting else {}),
        }
