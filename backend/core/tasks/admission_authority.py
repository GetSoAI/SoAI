"""SoAI - Runtime authority for durable task admission [backend/core/tasks/admission_authority.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.errors.exceptions import ValidationError
from core.validation.record_fields import require_non_empty_str

if TYPE_CHECKING:
    import asyncio

__all__ = ("TaskAdmissionAuthority",)


@dataclass(frozen=True, slots=True)
class TaskAdmissionAuthority:
    runtime_id: str
    shutdown_event: asyncio.Event
    quiescent_event: asyncio.Event

    def __post_init__(self) -> None:
        require_non_empty_str(self.runtime_id, label="runtime_id", build_error=ValidationError)
        require_dependencies(
            owner="TaskAdmissionAuthority",
            shutdown_event=self.shutdown_event,
            quiescent_event=self.quiescent_event,
        )
