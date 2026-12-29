"""SoAI - Studio image tool service dependencies [backend/core/studio/tool_services.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies

if TYPE_CHECKING:
    from core.studio.protocols import StudioImageArtifactsProtocol, StudioImageSubmissionProtocol
    from core.studio.protocols_storage import StudioToolFollowUpPersistenceProtocol

__all__ = ("StudioToolServices",)


@dataclass(frozen=True, slots=True)
class StudioToolServices:
    submission: StudioImageSubmissionProtocol
    artifacts: StudioImageArtifactsProtocol
    follow_ups: StudioToolFollowUpPersistenceProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="StudioToolServices",
            submission=self.submission,
            artifacts=self.artifacts,
            follow_ups=self.follow_ups,
        )
