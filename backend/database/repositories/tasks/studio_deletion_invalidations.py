"""SoAI - Bounded durable Studio source invalidations [backend/database/repositories/tasks/studio_deletion_invalidations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import sqlite3

from core.events.domain_event_payload import build_domain_event_payload
from core.events.types_tasks import STUDIO_DELETION_INVALIDATIONS_EVENT_TYPE
from core.serialization.json import serialize_json_compact_stable_strict
from core.timing.epoch import epoch_ms
from database.repositories.event_outbox.studio_changes import sync_enqueue_studio_creations_changed
from database.repositories.event_outbox.sync_ops import sync_ensure_domain_event_payload

__all__ = ("sync_begin_studio_source_invalidations", "sync_advance_studio_source_invalidations")

_DEPENDENTS = """FROM studio_input_lineage AS lineage
    CROSS JOIN unified_tasks AS child ON child.task_id = lineage.task_id
    WHERE child.user_id = ? AND lineage.source_task_id = ?"""
_PAGE_SIZE = 100


def _enqueue_page(
    connection: sqlite3.Connection, user_id: int, task_id: str, after_task_id: str
) -> None:
    scope = serialize_json_compact_stable_strict([user_id, task_id, after_task_id])
    digest = hashlib.sha256(scope.encode()).hexdigest()
    sync_ensure_domain_event_payload(
        connection,
        event_type=STUDIO_DELETION_INVALIDATIONS_EVENT_TYPE,
        payload=build_domain_event_payload(
            event_id=f"studio_source_invalidations:{digest}",
            fields={"user_id": user_id, "task_id": task_id, "after_task_id": after_task_id},
        ),
        created_at_ms=epoch_ms(),
    )


def sync_begin_studio_source_invalidations(
    connection: sqlite3.Connection, user_id: int, task_id: str
) -> None:
    inserted = connection.execute(
        f"""INSERT INTO studio_deletion_invalidations (user_id, task_id, after_task_id)
            SELECT ?, ?, '' WHERE EXISTS (
                SELECT 1 {_DEPENDENTS}
            )""",
        (user_id, task_id, user_id, task_id),
    ).rowcount
    if inserted:
        _enqueue_page(connection, user_id, task_id, "")


def sync_advance_studio_source_invalidations(
    connection: sqlite3.Connection, user_id: int, task_id: str, after_task_id: str
) -> None:
    owned = connection.execute(
        """SELECT 1 FROM studio_deletion_invalidations
            WHERE user_id = ? AND task_id = ? AND after_task_id = ?""",
        (user_id, task_id, after_task_id),
    ).fetchone()
    if owned is None:
        return
    rows = connection.execute(
        f"""SELECT DISTINCT lineage.task_id {_DEPENDENTS}
            AND lineage.task_id > ? ORDER BY lineage.task_id LIMIT ?""",
        (user_id, task_id, after_task_id, _PAGE_SIZE + 1),
    ).fetchall()
    if rows:
        page = tuple(str(row[0]) for row in rows[:_PAGE_SIZE])
        sync_enqueue_studio_creations_changed(connection, user_id, page)
    if len(rows) > _PAGE_SIZE:
        next_after = str(rows[_PAGE_SIZE - 1][0])
        connection.execute(
            """UPDATE studio_deletion_invalidations SET after_task_id = ?
                WHERE user_id = ? AND task_id = ?""",
            (next_after, user_id, task_id),
        )
        _enqueue_page(connection, user_id, task_id, next_after)
    else:
        connection.execute(
            "DELETE FROM studio_deletion_invalidations WHERE user_id = ? AND task_id = ?",
            (user_id, task_id),
        )
