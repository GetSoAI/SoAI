"""SoAI - Automation run terminal transitions [backend/database/repositories/users/automation_run_terminal_transitions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.notifications.notification_contracts import NotificationType
from core.types.json import JSONDict
from database.repositories.users.automation_run_completion_notification_delivery import (
    sync_create_automation_run_completion_notification,
)
from database.repositories.users.automation_run_events import (
    enqueue_run_updated_event,
)
from database.repositories.users.automation_run_row_formatter import (
    format_automation_run_row,
)
from database.repositories.users.automation_sql_support import fetch_run_row_by_id

__all__ = ("sync_complete_run_terminal",)

if TYPE_CHECKING:
    from typing import Literal

    type AutomationRunTerminalStatus = Literal["completed", "cancelled", "abandoned", "error"]


def sync_complete_run_terminal(
    conn: sqlite3.Connection,
    run_id: str,
    user_id: int,
    finished_at_ms: int,
    final_status: AutomationRunTerminalStatus,
    status_message: str | None,
    result_excerpt: str | None,
    notification_max_per_user: int | None = None,
) -> JSONDict | None:
    if final_status not in {"completed", "cancelled", "abandoned", "error"}:
        raise StateError("Automation run terminal status is invalid.")
    resolved_status_message = None if final_status == "completed" else status_message
    if (
        conn.execute(
            (
                "UPDATE automation_runs SET status = ?, finished_at_ms = ?, "
                "status_message = ?, result_excerpt = ? "
                "WHERE id = ? AND user_id = ? AND status = 'running'"
            ),
            (
                final_status,
                finished_at_ms,
                resolved_status_message,
                result_excerpt,
                run_id,
                user_id,
            ),
        ).rowcount
        != 1
    ):
        return None
    formatted = format_automation_run_row(fetch_run_row_by_id(conn, run_id=run_id, user_id=user_id))
    if not isinstance(formatted, dict):
        return None
    enqueue_run_updated_event(
        conn,
        formatted=formatted,
        created_at_ms=finished_at_ms,
        run_id=run_id,
    )
    if notification_max_per_user is not None:
        notification_type = (
            NotificationType.SUCCESS
            if final_status == "completed"
            else NotificationType.ERROR if final_status == "error" else NotificationType.WARNING
        )
        sync_create_automation_run_completion_notification(
            conn,
            formatted,
            notification_type=notification_type,
            status_message=resolved_status_message,
            created_at_ms=finished_at_ms,
            max_per_user=notification_max_per_user,
        )
    return formatted
