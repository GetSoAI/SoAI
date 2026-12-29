"""SoAI - Studio history filters over owned task projections [backend/core/studio/history_filters.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.studio.image_operations import studio_image_operations
from core.tasks.enums import TaskStatus
from core.types.json import JSONDict, JSONValue, is_json_dict

__all__ = ("StudioHistoryFilters",)


def _status_bucket(task: JSONDict) -> str:
    status = task.get("status")
    if status == TaskStatus.COMPLETED:
        progress = task.get("output_progress")
        if is_json_dict(progress) and progress.get("saved") != progress.get("total"):
            return "failed"
        return "completed"
    if status == TaskStatus.FAILED:
        return "failed"
    if status == TaskStatus.CANCELLED:
        return "cancelled"
    return "active"


@dataclass(frozen=True, slots=True)
class StudioHistoryFilters:
    operation: str | None = None
    status: str | None = None
    source: str | None = None

    def __post_init__(self) -> None:
        if self.operation is not None and self.operation not in studio_image_operations():
            raise ValidationError("Studio history operation filter is invalid.")
        if self.status not in (None, "active", "completed", "failed", "cancelled"):
            raise ValidationError("Studio history status filter is invalid.")
        if self.source not in (None, "studio", "chat", "tool"):
            raise ValidationError("Studio history source filter is invalid.")

    @property
    def is_filtered(self) -> bool:
        return self.operation is not None or self.status is not None or self.source is not None

    def could_match(self, status: JSONValue, source: JSONValue) -> bool:
        if self.source is not None and self.source != source:
            return False
        if self.status == "failed":
            return status in (TaskStatus.FAILED, TaskStatus.COMPLETED)
        if self.status == "cancelled":
            return status == TaskStatus.CANCELLED
        if self.status == "active":
            return status not in (TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.COMPLETED)
        return self.status is None or status == TaskStatus.COMPLETED

    def matches(self, task: JSONDict) -> bool:
        origin = task.get("origin")
        return (
            (self.operation is None or self.operation == task.get("operation"))
            and (self.status is None or self.status == _status_bucket(task))
            and (
                self.source is None or (is_json_dict(origin) and self.source == origin.get("type"))
            )
        )
