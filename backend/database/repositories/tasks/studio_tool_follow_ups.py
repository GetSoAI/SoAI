"""SoAI - Owned tool follow-up reads and cancellation [backend/database/repositories/tasks/studio_tool_follow_ups.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.studio.submission import build_studio_follow_up_request_id, build_studio_task_id
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.timing.epoch import epoch_ms
from database.core.query_execution import query_one_to_dict, sync_fetch_one_as_dict
from database.core.sqlite_numbers import coerce_required_nonempty_str_from_sqlite_row
from database.repositories.tasks.lifecycle import sync_update_cancellation_requested_at_ms
from database.repositories.tasks.studio_follow_ups import (
    decode_studio_follow_up_row,
    notify_studio_follow_up_dispatch,
    sync_settle_studio_follow_up,
)

if TYPE_CHECKING:
    from core.studio.follow_up_upscale import StudioFollowUpState
    from database.core.sqlite_values import SQLiteRowDict
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = ("cancel_studio_tool_follow_up", "read_studio_tool_follow_up")

_OWNED_FOLLOW_UP = """
    SELECT follow_up.output_index, follow_up.state, follow_up.child_task_id, follow_up.error,
           child.status AS child_status, child.cancellation_id AS child_cancellation_id,
           child.cancellation_requested_at_ms AS child_cancelled_at
    FROM studio_follow_up_upscales AS follow_up
    JOIN unified_tasks AS parent ON parent.task_id = follow_up.task_id
    LEFT JOIN unified_tasks AS child
      ON child.task_id = follow_up.child_task_id AND child.user_id = parent.user_id
    WHERE parent.user_id = ? AND parent.task_id = ? AND follow_up.output_index = 0
      AND json_extract(parent.metadata, '$.studio_submission.namespace') = 'studio_tool'
"""


def _owned_state(row: SQLiteRowDict, user_id: int, task_id: str) -> StudioFollowUpState:
    state = decode_studio_follow_up_row(row)
    if state.child_task_id is not None and state.child_task_id != build_studio_task_id(
        user_id, build_studio_follow_up_request_id(task_id, state.index), "studio_follow_up"
    ):
        raise StateError("Studio tool follow-up has a conflicting child identity.")
    return state


async def read_studio_tool_follow_up(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, task_id: str
) -> StudioFollowUpState | None:
    row = await self.core.reader.execute_read(
        query_one_to_dict, _OWNED_FOLLOW_UP, (user_id, task_id)
    )
    return _owned_state(row, user_id, task_id) if row is not None else None


def _cancel(connection: sqlite3.Connection, user_id: int, task_id: str) -> tuple[str | None, bool]:
    row = sync_fetch_one_as_dict(connection.execute(_OWNED_FOLLOW_UP, (user_id, task_id)))
    if row is None:
        return None, False
    state = _owned_state(row, user_id, task_id)
    if state.state == "pending":
        return None, sync_settle_studio_follow_up(
            connection, task_id, state.index, "cancelled", None, None
        )
    if state.child_task_id is None or state.child_status not in ACTIVE_TASK_STATUS_VALUES:
        return None, False
    if row["child_cancelled_at"] is None:
        sync_update_cancellation_requested_at_ms(connection, state.child_task_id, epoch_ms())
    return coerce_required_nonempty_str_from_sqlite_row(row, "child_cancellation_id"), False


async def cancel_studio_tool_follow_up(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, task_id: str
) -> str | None:
    cancellation_id, settled = await self.core.writer.queue_write_operation(
        _cancel, user_id, task_id, return_committed_result=True
    )
    if settled:
        notify_studio_follow_up_dispatch(self)
    return cancellation_id
