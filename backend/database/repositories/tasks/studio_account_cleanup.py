"""SoAI - Deleted-account Studio retention boundaries [backend/database/repositories/tasks/studio_account_cleanup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.events.domain_event_payload import build_domain_event_payload
from core.events.types_tasks import STUDIO_ACCOUNT_CLEANUP_EVENT_TYPE
from core.serialization.json_parsing import parse_json_dict
from core.studio.deletion_work import StudioDeletionPurge
from core.tasks.identifiers import require_task_id
from core.timing.epoch import epoch_ms
from core.users.user_id import require_strict_user_id
from database.core.query_execution import query_to_dicts, sync_fetch_one_as_dict
from database.repositories.event_outbox.sync_ops import (
    sync_enqueue_domain_event_payload,
    sync_ensure_domain_event_payload,
)
from database.repositories.tasks.studio_deletion_claims import (
    studio_original_reclaim_authority_sql,
)
from database.repositories.tasks.studio_output_records import (
    resolve_owned_studio_image,
    sync_purge_studio_output_archive_batch,
)
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)
from database.schema_scripts.unified_tasks import (
    STUDIO_ACCOUNT_CLEANUP_INDEX,
    STUDIO_TASK_HISTORY_INDEX,
    STUDIO_TASK_HISTORY_PREDICATE,
    studio_account_cleanup_predicate,
    studio_image_recovery_predicate,
)

if TYPE_CHECKING:
    import aiosqlite

    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "list_deleted_account_studio_tasks",
    "can_reclaim_deleted_studio_original",
    "purge_deleted_account_studio_task",
    "enqueue_orphaned_studio_cleanup",
    "continue_deleted_account_studio_cleanup",
)


def _image_account_cleanup_predicate() -> str:
    return f"{studio_account_cleanup_predicate()} AND {studio_image_recovery_predicate()}"


async def _list(connection: aiosqlite.Connection, user_id: int, after_task_id: str) -> list[str]:
    rows = await query_to_dicts(
        connection,
        f"""SELECT task_id FROM unified_tasks INDEXED BY {STUDIO_ACCOUNT_CLEANUP_INDEX}
            WHERE user_id = ? AND {_image_account_cleanup_predicate()} AND task_id > ?
                AND NOT EXISTS (SELECT 1 FROM webui_users WHERE id = ?) ORDER BY task_id LIMIT 100""",
        (user_id, after_task_id, user_id),
    )
    return [str(row["task_id"]) for row in rows]


async def list_deleted_account_studio_tasks(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, *, after_task_id: str = ""
) -> list[str]:
    require_strict_user_id(user_id)
    return await self.core.reader.execute_read(_list, user_id, after_task_id)


async def _can_reclaim_original(
    connection: aiosqlite.Connection, user_id: int, task_id: str
) -> bool:
    rows = await query_to_dicts(
        connection,
        f"""SELECT task_id FROM unified_tasks WHERE task_id = ? AND user_id = ?
            AND {_image_account_cleanup_predicate()}
            AND {studio_original_reclaim_authority_sql()}""",
        (task_id, user_id, user_id, task_id),
    )
    return bool(rows)


async def can_reclaim_deleted_studio_original(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, task_id: str
) -> bool:
    return await self.core.reader.execute_read(_can_reclaim_original, user_id, task_id)


def _purge(connection: sqlite3.Connection, user_id: int, task_id: str) -> StudioDeletionPurge:
    if (
        connection.execute("SELECT 1 FROM webui_users WHERE id = ?", (user_id,)).fetchone()
        is not None
    ):
        return StudioDeletionPurge.BLOCKED
    row = sync_fetch_one_as_dict(
        connection.execute(
            f"""SELECT * FROM unified_tasks
                WHERE user_id = ? AND task_id = ? AND {_image_account_cleanup_predicate()}""",
            (user_id, task_id),
        )
    )
    if (
        connection.execute(
            "SELECT 1 FROM studio_deletion_evidence WHERE task_id = ?", (task_id,)
        ).fetchone()
        is not None
    ):
        return StudioDeletionPurge.BLOCKED
    if row is None:
        exists = connection.execute(
            "SELECT 1 FROM unified_tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        return StudioDeletionPurge.PURGED if exists is None else StudioDeletionPurge.BLOCKED
    owned = resolve_owned_studio_image(row, allow_missing_scope=True)
    if owned is None or not owned.private_resources_released_for_purge:
        return StudioDeletionPurge.BLOCKED
    if owned.execution.archived_outputs is not None and not sync_purge_studio_output_archive_batch(
        connection, task_id
    ):
        return StudioDeletionPurge.CONTINUE
    removed = connection.execute(
        "DELETE FROM unified_tasks WHERE task_id = ? AND user_id = ?", (task_id, user_id)
    ).rowcount
    return StudioDeletionPurge.PURGED if removed == 1 else StudioDeletionPurge.BLOCKED


async def purge_deleted_account_studio_task(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, task_id: str
) -> StudioDeletionPurge:
    require_strict_user_id(user_id)
    return await self.core.writer.queue_write_operation(_purge, user_id, task_id)


async def _orphaned_accounts(
    connection: aiosqlite.Connection, after_user_id: int
) -> tuple[int, tuple[int, ...]]:
    rows = await query_to_dicts(
        connection,
        f"""WITH RECURSIVE owners(user_id) AS (
            VALUES (?)
            UNION ALL
            SELECT (SELECT min(task.user_id) FROM unified_tasks AS task INDEXED BY {STUDIO_TASK_HISTORY_INDEX}
                    WHERE {STUDIO_TASK_HISTORY_PREDICATE} AND task.user_id > owners.user_id)
            FROM owners WHERE owners.user_id IS NOT NULL LIMIT 101
        )
        SELECT owners.user_id,
               CASE WHEN EXISTS (SELECT 1 FROM webui_users WHERE id = owners.user_id) THEN 0
                    ELSE EXISTS (SELECT 1 FROM unified_tasks INDEXED BY {STUDIO_ACCOUNT_CLEANUP_INDEX}
                        WHERE user_id = owners.user_id AND {_image_account_cleanup_predicate()})
               END AS orphaned
        FROM owners WHERE owners.user_id > ? ORDER BY owners.user_id""",
        (after_user_id, after_user_id),
    )
    return (
        require_strict_user_id(rows[-1]["user_id"]) if rows else after_user_id,
        tuple(require_strict_user_id(row["user_id"]) for row in rows if row["orphaned"] == 1),
    )


def _enqueue_orphans(connection: sqlite3.Connection, user_ids: tuple[int, ...]) -> int:
    placeholders = ", ".join("?" for _ in user_ids)
    accounts = ", ".join("(?)" for _ in user_ids)
    current = connection.execute(
        f"""WITH candidate(user_id) AS (VALUES {accounts})
            SELECT candidate.user_id FROM candidate
            WHERE NOT EXISTS (
                SELECT 1 FROM webui_users WHERE webui_users.id = candidate.user_id
            ) AND EXISTS (
                SELECT 1 FROM unified_tasks AS task INDEXED BY {STUDIO_ACCOUNT_CLEANUP_INDEX}
                WHERE task.user_id = candidate.user_id AND {_image_account_cleanup_predicate()}
            )""",
        user_ids,
    ).fetchall()
    pending = {
        row[0]
        for row in connection.execute(
            f"""SELECT DISTINCT json_extract(payload_json, '$.user_id')
                FROM webui_domain_event_outbox
                WHERE event_type = ? AND status IN ('pending', 'processing')
                  AND json_extract(payload_json, '$.user_id') IN ({placeholders})""",
            (STUDIO_ACCOUNT_CLEANUP_EVENT_TYPE, *user_ids),
        )
    }
    enqueued = 0
    for row in current:
        user_id = require_strict_user_id(row[0])
        if user_id in pending:
            continue
        sync_enqueue_domain_event_payload(
            connection,
            event_type=STUDIO_ACCOUNT_CLEANUP_EVENT_TYPE,
            payload=build_domain_event_payload(fields={"user_id": user_id}),
            created_at_ms=epoch_ms(),
        )
        enqueued += 1
    return enqueued


async def enqueue_orphaned_studio_cleanup(self: DatabaseTasksCoreAndSecretsOwnerProtocol) -> int:
    after_user_id, total = 0, 0
    while True:
        last, user_ids = await self.core.reader.execute_read(_orphaned_accounts, after_user_id)
        if last == after_user_id:
            return total
        if user_ids:
            count = await self.core.writer.queue_write_operation(_enqueue_orphans, user_ids)
            total += count
            if count:
                notify_domain_event_outbox_dispatch_requested(self.event_bus)
        after_user_id = last


def _enqueue_cleanup_continuation(
    connection: sqlite3.Connection,
    user_id: int,
    after_task_id: str,
    event_id: str,
    timestamp_unix: float,
) -> None:
    digest = hashlib.sha256(f"{event_id}:{after_task_id}".encode()).hexdigest()
    continuation_id = f"studio_account_cleanup:{digest}"
    existing = connection.execute(
        "SELECT event_type, payload_json FROM webui_domain_event_outbox WHERE event_id = ?",
        (continuation_id,),
    ).fetchone()
    if existing is not None:
        recorded = parse_json_dict(
            existing[1], field="Studio cleanup continuation", reject_duplicate_keys=True
        )
        timestamp = recorded.get("timestamp")
        if (
            existing[0] != STUDIO_ACCOUNT_CLEANUP_EVENT_TYPE
            or isinstance(timestamp, bool)
            or not isinstance(timestamp, int | float)
        ):
            raise StateError("The durable Studio cleanup continuation conflicts with its cursor.")
        timestamp_unix = float(timestamp)
    sync_ensure_domain_event_payload(
        connection,
        event_type=STUDIO_ACCOUNT_CLEANUP_EVENT_TYPE,
        payload=build_domain_event_payload(
            event_id=continuation_id,
            timestamp_unix=timestamp_unix,
            fields={"user_id": user_id, "after_task_id": after_task_id},
        ),
        created_at_ms=epoch_ms(),
    )


async def continue_deleted_account_studio_cleanup(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    user_id: int,
    after_task_id: str,
    event_id: str,
    timestamp_unix: float,
) -> None:
    await self.core.writer.queue_write_operation(
        _enqueue_cleanup_continuation,
        require_strict_user_id(user_id),
        require_task_id(after_task_id, error_message="The Studio cleanup cursor is invalid."),
        event_id,
        timestamp_unix,
    )
    notify_domain_event_outbox_dispatch_requested(self.event_bus)
