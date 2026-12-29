"""SoAI - Durable Studio creation file removal evidence [backend/core/studio/deletion_journal.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from core.errors.exceptions import ValidationError
from core.files.commit_receipt import FileCommitReceipt
from core.filesystem.path_coercion import require_direct_entry_name
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_int

__all__ = (
    "StudioRemovalEntry",
    "StudioRemovalRetention",
    "StudioRemovalState",
)


class StudioRemovalState(StrEnum):
    PENDING = "pending"
    MOVING = "moving"
    CAPTURED = "captured"
    REMOVED = "removed"
    ABSENT = "absent"
    RETAINED = "retained"


class StudioRemovalRetention(StrEnum):
    CHANGED = "changed"
    REPLACED = "replaced"
    ROOT_CHANGED = "root_changed"
    UNAVAILABLE = "unavailable"
    RESTORE_COLLISION = "restore_collision"
    UNSUPPORTED = "unsupported"


_ENTRY_FIELDS = frozenset({"index", "receipt", "state", "capture_name", "retention"})


@dataclass(frozen=True, slots=True)
class StudioRemovalEntry:
    index: int
    receipt: FileCommitReceipt
    state: StudioRemovalState = StudioRemovalState.PENDING
    capture_name: str | None = None
    retention: StudioRemovalRetention | None = None

    def __post_init__(self) -> None:
        require_int(self.index, label="index", minimum=0, build_error=ValidationError)
        if self.capture_name is not None:
            require_direct_entry_name(self.capture_name)
        if (self.state is StudioRemovalState.RETAINED) != (self.retention is not None):
            raise ValidationError("Only retained Studio files carry a retention reason.")
        captured = self.state in {StudioRemovalState.MOVING, StudioRemovalState.CAPTURED}
        if captured and self.capture_name is None:
            raise ValidationError("Studio file capture requires its protected entry name.")
        if self.retention is StudioRemovalRetention.RESTORE_COLLISION and self.capture_name is None:
            raise ValidationError("A Studio restore collision requires its protected capture.")
        if (
            self.state is StudioRemovalState.RETAINED
            and self.capture_name is not None
            and (
                self.retention
                not in {StudioRemovalRetention.CHANGED, StudioRemovalRetention.RESTORE_COLLISION}
            )
        ):
            raise ValidationError("This Studio retention reason cannot carry a protected capture.")
        if self.state in {StudioRemovalState.REMOVED, StudioRemovalState.ABSENT} and (
            self.capture_name is not None
        ):
            raise ValidationError("Settled Studio file removals retain no protected capture.")

    def transition(
        self,
        state: StudioRemovalState,
        *,
        capture_name: str | None = None,
        retention: StudioRemovalRetention | None = None,
    ) -> StudioRemovalEntry:
        return replace(self, state=state, capture_name=capture_name, retention=retention)

    def to_dict(self) -> JSONDict:
        return {
            "index": self.index,
            "receipt": self.receipt.to_dict(),
            "state": self.state.value,
            "capture_name": self.capture_name,
            "retention": self.retention.value if self.retention is not None else None,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> StudioRemovalEntry:
        if not is_json_dict(value) or set(value) != _ENTRY_FIELDS:
            raise ValidationError("Studio file removal evidence is invalid.")
        capture_name = value["capture_name"]
        retention = value["retention"]
        state = value["state"]
        if (
            not isinstance(state, str)
            or (capture_name is not None and not isinstance(capture_name, str))
            or (retention is not None and not isinstance(retention, str))
        ):
            raise ValidationError("Studio file removal evidence is invalid.")
        try:
            return cls(
                index=require_int(
                    value["index"], label="index", minimum=0, build_error=ValidationError
                ),
                receipt=FileCommitReceipt.from_dict(value["receipt"]),
                state=StudioRemovalState(state),
                capture_name=capture_name,
                retention=StudioRemovalRetention(retention) if retention is not None else None,
            )
        except ValueError as exception:
            raise ValidationError("Studio file removal evidence is invalid.") from exception
