"""SoAI - Durable Studio follow-up upscale state and outbox intents [backend/database/repositories/tasks/studio_follow_ups.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Literal

import aiosqlite

from core.errors.exceptions import StateError, ValidationError
from core.events.domain_event_payload import build_domain_event_payload
from core.events.types_tasks import STUDIO_FOLLOW_UP_EVENT_TYPE
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.studio.follow_up_upscale import (
    StudioFollowUpObsoleteError,
    StudioFollowUpState,
    studio_follow_up_fields_are_consistent,
)
from core.studio.output_count import require_studio_output_index
from core.studio.submission import (
    StudioSubmissionRecord,
    build_studio_follow_up_request_id,
    build_studio_task_id,
)
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.users.user_id import require_strict_user_id
from core.validation.strict_integer import is_strict_int
from core.validation.strict_numbers import require_non_negative_int_strict
from core.validation.strings import require_canonical_trimmed_json_text
from database.core.query_execution import query_to_dicts, sync_fetch_one_as_dict
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.repositories.event_outbox.studio_changes import sync_enqueue_studio_creations_changed
from database.repositories.event_outbox.sync_ops import sync_ensure_domain_event_payload
from database.repositories.tasks.studio_deletion_claims import (
    sync_has_active_studio_deletion_claim,
    sync_is_studio_task_tombstoned,
)
from database.repositories.tasks.studio_notifications import sync_notify_studio_delivery
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)

if TYPE_CHECKING:
    from database.core.sqlite_values import SQLiteRowDict
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "attach_studio_follow_ups",
    "decode_studio_follow_up_row",
    "notify_studio_follow_up_dispatch",
    "settle_studio_follow_up",
    "sync_enqueue_studio_follow_up",
    "sync_require_pending_studio_follow_up",
    "sync_settle_studio_follow_up",
)


def sync_enqueue_studio_follow_up(
    connection: sqlite3.Connection, task_id: str, user_id: int, output_index: int
) -> None:
    require_non_negative_int_strict(
        output_index, error_message="Follow-up output index is invalid."
    )
    if sync_has_active_studio_deletion_claim(connection, task_id):
        return
    now = epoch_ms()
    inserted = connection.execute(
        """INSERT OR IGNORE INTO studio_follow_up_upscales
           (task_id, output_index, state, child_task_id, error, updated_at_ms)
           VALUES (?, ?, 'pending', NULL, NULL, ?)""",
        (task_id, output_index, now),
    ).rowcount
    if inserted != 1:
        return
    sync_ensure_domain_event_payload(
        connection,
        event_type=STUDIO_FOLLOW_UP_EVENT_TYPE,
        payload=build_domain_event_payload(
            event_id=f"studio_follow_up_upscale:{task_id}:{output_index}",
            timestamp_unix=now / 1000.0,
            fields={
                "user_id": require_strict_user_id(user_id),
                "task_id": task_id,
                "output_index": output_index,
            },
        ),
        created_at_ms=now,
    )


def notify_studio_follow_up_dispatch(self: DatabaseTasksCoreAndSecretsOwnerProtocol) -> None:
    notify_domain_event_outbox_dispatch_requested(self.event_bus)


def _pending_follow_up_parent(
    connection: sqlite3.Connection, task_id: str, output_index: int
) -> SQLiteRowDict | None:
    return sync_fetch_one_as_dict(
        connection.execute(
            """SELECT task.user_id, task.cancellation_requested_at_ms
           FROM studio_follow_up_upscales AS follow_up
           JOIN unified_tasks AS task ON task.task_id = follow_up.task_id
           WHERE follow_up.task_id = ? AND follow_up.output_index = ? AND follow_up.state = 'pending'""",
            (task_id, output_index),
        )
    )


def sync_require_pending_studio_follow_up(
    connection: sqlite3.Connection,
    user_id: int,
    submission: StudioSubmissionRecord,
    source: JSONValue,
) -> tuple[str, int]:
    if not is_json_dict(source):
        raise ValidationError("Studio follow-up admission requires source provenance.")
    task_id = require_canonical_trimmed_json_text(
        source.get("task_id"), error_message="Studio follow-up parent is invalid."
    )
    output_index = require_studio_output_index(
        source.get("index"), error_message="Studio follow-up output index is invalid."
    )
    if submission.request_id != build_studio_follow_up_request_id(task_id, output_index):
        raise ValidationError("Studio follow-up identity differs from its source.")
    parent = _pending_follow_up_parent(connection, task_id, output_index)
    if (
        parent is None
        or parent["user_id"] != user_id
        or parent["cancellation_requested_at_ms"] is not None
        or sync_has_active_studio_deletion_claim(connection, task_id)
    ):
        raise StudioFollowUpObsoleteError()
    return task_id, output_index


def sync_settle_studio_follow_up(
    connection: sqlite3.Connection,
    task_id: str,
    output_index: int,
    state: Literal["admitted", "failed", "cancelled"],
    child_task_id: str | None,
    error: JSONDict | None,
) -> bool:
    if not studio_follow_up_fields_are_consistent(state, child_task_id, error):
        raise StateError("Studio follow-up settlement fields contradict its state.")
    now = epoch_ms()
    cursor = connection.execute(
        """UPDATE studio_follow_up_upscales
           SET state = ?, child_task_id = ?, error = ?, updated_at_ms = ?
           WHERE task_id = ? AND output_index = ? AND state = 'pending'""",
        (
            state,
            child_task_id,
            serialize_json_compact_stable(error) if error is not None else None,
            now,
            task_id,
            output_index,
        ),
    )
    if cursor.rowcount != 1:
        return False
    owner = connection.execute(
        "SELECT user_id FROM unified_tasks WHERE task_id = ?", (task_id,)
    ).fetchone()
    if owner is None:
        raise StateError("A changed Studio follow-up has no parent.")
    sync_enqueue_studio_creations_changed(connection, require_strict_user_id(owner[0]), (task_id,))
    if state != "admitted":
        sync_notify_studio_delivery(connection, task_id, now)
    return True


def _reconcile_and_settle(
    connection: sqlite3.Connection,
    task_id: str,
    output_index: int,
    state: Literal["admitted", "failed", "cancelled"] | None,
    child_task_id: str | None,
    error: JSONDict | None,
) -> bool:
    parent = _pending_follow_up_parent(connection, task_id, output_index)
    if parent is None:
        return False
    user_id = require_strict_user_id(parent["user_id"])
    request_id = build_studio_follow_up_request_id(task_id, output_index)
    expected_child = build_studio_task_id(user_id, request_id, "studio_follow_up")
    child = sync_fetch_one_as_dict(
        connection.execute(
            """SELECT child.user_id, child.metadata, lineage.source_task_id, lineage.source_output_index
               FROM unified_tasks AS child
               LEFT JOIN studio_input_lineage AS lineage
                 ON lineage.task_id = child.task_id AND lineage.input_index = 0
               WHERE child.task_id = ?""",
            (expected_child,),
        )
    )
    if child_task_id is not None and child_task_id != expected_child:
        raise StateError("Studio follow-up receipt differs from its deterministic child.")
    if child is not None:
        metadata = child["metadata"]
        if not isinstance(metadata, str):
            raise StateError("Studio follow-up child has no accepted metadata.")
        submission = StudioSubmissionRecord.from_dict(
            parse_json_dict(metadata, reject_duplicate_keys=True).get("studio_submission")
        )
        if (
            child["user_id"] != user_id
            or submission.namespace != "studio_follow_up"
            or submission.request_id != request_id
            or child["source_task_id"] != task_id
            or child["source_output_index"] != output_index
        ):
            raise StateError("Studio follow-up child conflicts with its accepted lineage.")
    if sync_is_studio_task_tombstoned(connection, user_id, expected_child):
        return sync_settle_studio_follow_up(
            connection, task_id, output_index, "cancelled", None, None
        )
    if child is not None:
        return sync_settle_studio_follow_up(
            connection, task_id, output_index, "admitted", expected_child, None
        )
    if state == "admitted":
        raise StateError("Studio follow-up receipt has no committed child.")
    if parent["cancellation_requested_at_ms"] is not None or sync_has_active_studio_deletion_claim(
        connection, task_id
    ):
        state, error = "cancelled", None
    return state is not None and sync_settle_studio_follow_up(
        connection, task_id, output_index, state, None, error
    )


async def settle_studio_follow_up(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    task_id: str,
    output_index: int,
    state: Literal["admitted", "failed", "cancelled"] | None,
    *,
    child_task_id: str | None = None,
    error: JSONDict | None = None,
) -> bool:
    changed = await self.core.writer.queue_write_operation(
        _reconcile_and_settle,
        task_id,
        output_index,
        state,
        child_task_id,
        error,
        return_committed_result=True,
    )
    if changed:
        notify_studio_follow_up_dispatch(self)
    return changed


async def attach_studio_follow_ups(
    connection: aiosqlite.Connection, task_id: str, outputs: JSONValue
) -> None:
    if not isinstance(outputs, list):
        return
    indexed: dict[int, JSONDict] = {}
    for output in outputs:
        if is_json_dict(output) and output.get("type") == "produced":
            index = output.get("index")
            if is_strict_int(index):
                indexed[index] = output
    if not indexed:
        return
    rows = await query_to_dicts(
        connection,
        f"""SELECT follow_up.output_index, follow_up.state, follow_up.child_task_id,
                   follow_up.error, child.status AS child_status
            FROM studio_follow_up_upscales AS follow_up
            LEFT JOIN unified_tasks AS child ON child.task_id = follow_up.child_task_id
            WHERE follow_up.task_id = ?
                AND follow_up.output_index IN ({", ".join("?" for _ in indexed)})""",
        (task_id, *indexed),
    )
    for row in rows:
        state = decode_studio_follow_up_row(row)
        if (output := indexed.get(state.index)) is not None:
            output["follow_up"] = state.to_dict()


def decode_studio_follow_up_row(row: SQLiteRowDict) -> StudioFollowUpState:
    return StudioFollowUpState.from_record(
        coerce_required_int_from_sqlite_row(row, "output_index"),
        coerce_required_nonempty_str_from_sqlite_row(row, "state"),
        row["child_task_id"] if isinstance(row["child_task_id"], str) else None,
        (
            parse_json_dict(row["error"], reject_duplicate_keys=True)
            if isinstance(row["error"], str)
            else None
        ),
        row["child_status"] if isinstance(row["child_status"], str) else None,
    )
