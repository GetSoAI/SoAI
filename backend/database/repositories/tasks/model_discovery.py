"""SoAI - Discovery task admission checkpoints in catalog transactions [backend/database/repositories/tasks/model_discovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

from core.errors.exceptions import ConcurrencyError, StateError
from core.models.discovery_result import merge_discovery_result
from core.serialization.json_parsing import parse_json_dict
from core.tasks.status_policy import ACTIVE_TASK_STATUS_VALUES
from core.tasks.type_catalog import TASK_TYPE_MODEL_DISCOVERY
from core.types.json import JSONDict
from database.core.query_execution import sync_fetch_all_as_dicts, sync_fetch_one_as_dict
from database.core.sqlite_values import SQLiteRowDict

__all__ = (
    "sync_check_discovery_admission",
    "sync_record_discovery_admissions",
    "resolve_model_discovery_terminal_result",
)


def sync_check_discovery_admission(connection: sqlite3.Connection, task_id: str) -> bool:
    row = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT task_type, status, cancellation_requested_at_ms FROM unified_tasks WHERE task_id = ?",
            (task_id,),
        )
    )
    if row is None or row["task_type"] != TASK_TYPE_MODEL_DISCOVERY:
        raise StateError("Model discovery admission requires its accepted task.")
    if row["status"] not in ACTIVE_TASK_STATUS_VALUES:
        raise ConcurrencyError("Model discovery admission already completed.")
    return row["cancellation_requested_at_ms"] is None


def sync_record_discovery_admissions(
    connection: sqlite3.Connection,
    task_id: str,
    added_ids: tuple[str, ...],
    discarded_ids: tuple[str, ...] = (),
) -> None:
    if discarded_ids:
        connection.executemany(
            "DELETE FROM model_discovery_admissions WHERE task_id = ? AND universal_id = ?",
            ((task_id, identifier) for identifier in discarded_ids),
        )
    if added_ids:
        connection.executemany(
            """INSERT INTO model_discovery_admissions (task_id, universal_id) VALUES (?, ?)
            ON CONFLICT(task_id, universal_id) DO NOTHING""",
            ((task_id, identifier) for identifier in added_ids),
        )


def resolve_model_discovery_terminal_result(
    connection: sqlite3.Connection, task_id: str, row: SQLiteRowDict | None, result: str | None
) -> JSONDict | None:
    if row is None or row.get("task_type") != TASK_TYPE_MODEL_DISCOVERY:
        return None
    requested = parse_json_dict(result) if result is not None else {}
    requested.pop("added_universal_ids", None)
    requested.pop("new_model_count", None)
    admitted = {
        identifier
        for receipt in sync_fetch_all_as_dicts(
            connection.execute(
                "SELECT universal_id FROM model_discovery_admissions WHERE task_id = ?", (task_id,)
            )
        )
        if isinstance((identifier := receipt["universal_id"]), str)
    }
    return merge_discovery_result(requested, admitted)
