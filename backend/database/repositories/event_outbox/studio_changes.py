"""SoAI - Durable Studio deletion and creation change events [backend/database/repositories/event_outbox/studio_changes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.events.domain_event_payload import build_domain_event_payload
from core.events.types_tasks import STUDIO_CREATIONS_CHANGED_EVENT_TYPE, STUDIO_DELETION_EVENT_TYPE
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, JSONValue
from database.repositories.event_outbox.sync_ops import (
    sync_enqueue_domain_event_payload,
    sync_ensure_domain_event_payload,
)

if TYPE_CHECKING:
    import sqlite3

__all__ = ("sync_enqueue_studio_creations_changed", "sync_ensure_studio_deletion_requested")


def _build_studio_deletion_event_payload(user_id: int, request_id: str, step: int) -> JSONDict:
    return build_domain_event_payload(
        event_id=f"studio_deletion:{request_id}:{step}",
        fields={"user_id": user_id, "request_id": request_id},
    )


def sync_enqueue_studio_creations_changed(
    connection: sqlite3.Connection, user_id: int, task_ids: tuple[str, ...]
) -> None:
    created_at_ms = epoch_ms()
    task_list: list[JSONValue] = [*task_ids]
    sync_enqueue_domain_event_payload(
        connection,
        event_type=STUDIO_CREATIONS_CHANGED_EVENT_TYPE,
        payload=build_domain_event_payload(
            fields={"user_id": user_id, "task_ids": task_list},
            timestamp_unix=created_at_ms / 1000.0,
        ),
        created_at_ms=created_at_ms,
    )


def sync_ensure_studio_deletion_requested(
    connection: sqlite3.Connection, user_id: int, request_id: str, step: int, created_at_ms: int
) -> None:
    sync_ensure_domain_event_payload(
        connection,
        event_type=STUDIO_DELETION_EVENT_TYPE,
        payload=_build_studio_deletion_event_payload(user_id, request_id, step),
        created_at_ms=created_at_ms,
    )
