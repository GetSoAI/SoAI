"""SoAI - Studio inference admission request and receipt [backend/core/studio/inference_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.database.task_requests import CreateDurableInferenceTaskRequest

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = (
    "StudioInferenceAdmissionRequest",
    "StudioInferenceAdmissionResult",
)


@dataclass(frozen=True, slots=True)
class StudioInferenceAdmissionRequest:
    inference: CreateDurableInferenceTaskRequest
    user_identity_revision: int
    workspace_path: str
    admission_deadline: MonotonicDeadline
    cancellation: CancellationTokenProtocol


@dataclass(frozen=True, slots=True)
class StudioInferenceAdmissionResult:
    task_id: str
    created: bool
    accepted_at_ms: int
    follow_up_linked: bool = False
