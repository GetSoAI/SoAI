"""SoAI - Studio deletion claim and tombstone predicates [backend/database/repositories/tasks/studio_deletion_claims.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

import aiosqlite

from core.errors.exceptions import ConflictError, NotFoundError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.serialization.json_parsing import parse_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from database.core.query_execution import query_one_to_dict, sync_fetch_one_scalar
from database.core.sqlite_values import SQLiteValue
from database.schema_scripts.studio_deletions import studio_deletion_active_predicate

__all__ = (
    "STUDIO_DELETION_PROJECTION_SQL",
    "active_studio_deletion_claim_sql",
    "build_studio_creation_deleted_error",
    "build_studio_deletion_conflict",
    "decode_studio_deletion_projection",
    "is_studio_task_tombstoned",
    "project_studio_deletion_error",
    "sync_has_active_studio_deletion_claim",
    "studio_original_reclaim_authority_sql",
    "sync_is_studio_task_tombstoned",
)

_TOMBSTONE_QUERY = "SELECT 1 FROM studio_deletion_tombstones WHERE user_id = ? AND task_id = ?"


def active_studio_deletion_claim_sql(task_column: str) -> str:
    return f"""EXISTS (SELECT 1 FROM studio_deletion_targets AS claim
        WHERE claim.task_id = {task_column} AND claim.{studio_deletion_active_predicate()})"""


def studio_original_reclaim_authority_sql() -> str:
    return f"""(NOT EXISTS (SELECT 1 FROM webui_users WHERE id = ?)
        OR {active_studio_deletion_claim_sql("?")})"""


STUDIO_DELETION_PROJECTION_SQL = """(SELECT json_object(
        'request_id', target.request_id, 'phase', target.phase, 'error', json(target.error),
        'updated_at_ms', target.updated_at_ms)
    FROM studio_deletion_targets AS target WHERE target.task_id = unified_tasks.task_id
    ORDER BY target.updated_at_ms DESC, target.request_id DESC LIMIT 1) AS studio_deletion"""


def project_studio_deletion_error(error: JSONValue, *, read_files: bool) -> JSONDict | None:
    if not is_json_dict(error):
        return None
    if read_files:
        return error
    projected = {
        key: value
        for key, value in error.items()
        if key in {"type", "code", "message", "param", "trace_id"}
    }
    if is_json_dict(details := error.get("details")):
        projected["details"] = {
            field: details[field] for field in ("reason", "removed_count") if field in details
        }
    return projected


def decode_studio_deletion_projection(
    value: SQLiteValue | None, *, read_files: bool
) -> JSONDict | None:
    if not isinstance(value, str):
        return None
    projection = parse_json_dict(value, field="studio_deletion", reject_duplicate_keys=True)
    projection["error"] = project_studio_deletion_error(
        projection.get("error"), read_files=read_files
    )
    return projection


def sync_has_active_studio_deletion_claim(connection: sqlite3.Connection, task_id: str) -> bool:
    return (
        sync_fetch_one_scalar(
            connection.execute(f"SELECT {active_studio_deletion_claim_sql('?')}", (task_id,))
        )
        == 1
    )


def sync_is_studio_task_tombstoned(
    connection: sqlite3.Connection, user_id: int, task_id: str
) -> bool:
    return connection.execute(_TOMBSTONE_QUERY, (user_id, task_id)).fetchone() is not None


async def is_studio_task_tombstoned(
    connection: aiosqlite.Connection, user_id: int, task_id: str
) -> bool:
    return await query_one_to_dict(connection, _TOMBSTONE_QUERY, (user_id, task_id)) is not None


def build_studio_deletion_conflict(task_ids: tuple[str, ...]) -> ConflictError:
    failure = ConflictError("A Studio creation is being deleted.")
    apply_public_error_payload(
        failure,
        ErrorPublicPayload(
            code=failure.code,
            message=(
                "This creation is being deleted, so it cannot be changed. "
                "Wait for the deletion to finish or retry it from Studio."
            ),
            details={"reason": "studio_deletion_in_progress", "task_ids": list(task_ids)},
            http_status=409,
        ),
    )
    return failure


def build_studio_creation_deleted_error(param: str) -> NotFoundError:
    failure = NotFoundError("The Studio creation was deleted.")
    apply_public_error_payload(
        failure,
        ErrorPublicPayload(
            code=failure.code,
            message="This creation was deleted. Start a new creation instead.",
            param=param,
            details={"reason": "studio_creation_deleted"},
            http_status=410,
        ),
    )
    return failure
