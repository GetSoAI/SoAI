"""SoAI - Size-aware discovery work and inactivity deadlines [backend/core/models/discovery_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from dataclasses import dataclass, field

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import ValidationError
from core.models.discovery_report import ModelDiscoveryReport
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC

__all__ = ("ModelDiscoveryBudget", "MODEL_DISCOVERY_TIMEOUT_MESSAGE")

MODEL_DISCOVERY_TIMEOUT_MESSAGE = (
    "Model discovery stopped making progress. Check the plugin and model storage, then retry."
)


@dataclass(slots=True)
class ModelDiscoveryBudget:
    deadline: MonotonicDeadline
    inactivity_deadline: MonotonicDeadline = field(init=False)
    _started_at: float = field(default_factory=time.monotonic, init=False)
    _verification_bytes: int = field(default=0, init=False)
    _verification_progress: dict[tuple[str, int | None], tuple[int, int]] = field(
        default_factory=dict[tuple[str, int | None], tuple[int, int]], init=False
    )
    _candidates: set[str] = field(default_factory=set[str], init=False)

    def __post_init__(self) -> None:
        self.inactivity_deadline = deadline_after(LONG_REQUEST_TIMEOUT_SEC)

    def observe(self, report: ModelDiscoveryReport) -> None:
        advanced = False
        if report.type == "candidate" and report.artifact_path not in self._candidates:
            self._candidates.add(report.artifact_path)
            advanced = True
        if report.type in {"ready", "rejected"}:
            advanced = True
        if (
            report.type == "progress"
            and report.bytes_processed is not None
            and report.total_bytes is not None
        ):
            key = (report.artifact_path, report.verification_attempt)
            previous = self._verification_progress.get(key)
            if previous is None:
                self._verification_bytes += report.total_bytes
                verification_deadline = (
                    self._started_at
                    + LONG_REQUEST_TIMEOUT_SEC
                    + self._verification_bytes / MIB_BYTES
                )
                self.deadline = MonotonicDeadline(
                    max(self.deadline.deadline_monotonic, verification_deadline)
                )
                advanced = True
            else:
                total, processed = previous
                if total != report.total_bytes or report.bytes_processed < processed:
                    raise ValidationError(
                        "Discovery verification progress changed its accepted byte range."
                    )
                advanced = report.bytes_processed > processed
            self._verification_progress[key] = (report.total_bytes, report.bytes_processed)
        if advanced:
            self.inactivity_deadline = deadline_after(LONG_REQUEST_TIMEOUT_SEC)
