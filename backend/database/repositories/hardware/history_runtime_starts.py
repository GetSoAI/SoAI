"""SoAI - Observed hardware history runtime starts [backend/database/repositories/hardware/history_runtime_starts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from bisect import bisect_right
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import DatabaseError
from core.logging.trace import get_logger
from core.serialization.json import serialize_json_compact_stable_strict
from core.state.errors import DatabaseTimeoutError
from core.timing.durations import hours_to_ms
from core.validation.strict_integer import is_strict_int
from core.validation.strict_numbers import require_positive_int_strict
from database.core.json_codec import safe_json_deserialize_required_list
from database.core.query_execution import query_to_dicts

if TYPE_CHECKING:
    import sqlite3

    import aiosqlite

    from core.types.json import JSONDict, JSONValue
    from database.core.sqlite_values import SQLiteValue

__all__ = (
    "include_hardware_runtime_starts",
    "read_hardware_runtime_starts",
    "sync_record_hardware_runtime_start",
)

LOGGER_NAME = "SoAI.database.repositories.history_runtime_starts"
OPERATION_READ_HISTORY_STARTS = "hardware.monitoring.read_history_runtime_starts"
SETTING_KEY = "hardware.history_runtime_starts_ms"
SELECT_STARTS = "SELECT value FROM webui_system_settings WHERE key = ?"
MAX_RUNTIME_STARTS = 4096


def _read_starts(value: SQLiteValue) -> list[int]:
    invalid_starts = "Stored hardware history runtime starts are invalid."
    starts = safe_json_deserialize_required_list(value, error_message=invalid_starts)
    timestamps = [
        require_positive_int_strict(start, error_message=invalid_starts) for start in starts
    ]
    if timestamps != sorted(set(timestamps)):
        raise DatabaseError("Stored hardware history runtime starts are out of order.")
    return timestamps


def sync_record_hardware_runtime_start(
    connection: sqlite3.Connection, started_at_ms: int, retention_hours: int
) -> None:
    require_positive_int_strict(
        started_at_ms, error_message="Hardware history runtime start timestamp is invalid."
    )
    row = connection.execute(SELECT_STARTS, (SETTING_KEY,)).fetchone()
    starts = _read_starts(row[0]) if row is not None else []
    if starts and started_at_ms <= starts[-1]:
        if started_at_ms == starts[-1]:
            return
        raise DatabaseError("Hardware history runtime start precedes its last recorded start.")
    if retention_hours > 0:
        retained_from_ms = started_at_ms - hours_to_ms(retention_hours)
        older_start = next((start for start in reversed(starts) if start < retained_from_ms), None)
        starts = [start for start in starts if start >= retained_from_ms]
        if older_start is not None:
            starts.insert(0, older_start)
    starts.append(started_at_ms)
    connection.execute(
        """INSERT INTO webui_system_settings (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
        (SETTING_KEY, serialize_json_compact_stable_strict(starts[-MAX_RUNTIME_STARTS:])),
    )


async def read_hardware_runtime_starts(connection: aiosqlite.Connection) -> list[int]:
    rows = await query_to_dicts(connection, SELECT_STARTS, (SETTING_KEY,))
    return _read_starts(rows[0]["value"]) if rows else []


async def include_hardware_runtime_starts(
    connection: aiosqlite.Connection,
    metadata: JSONDict,
    rows_by_bucket: dict[int, JSONDict],
    interval_ms: int,
) -> None:
    try:
        starts = await read_hardware_runtime_starts(connection)
    except (DatabaseTimeoutError, TimeoutError) as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message="Hardware history runtime boundaries are temporarily unavailable.",
            operation=OPERATION_READ_HISTORY_STARTS,
            level="trace",
        )
    else:
        metadata["runtime_starts_ms"] = list(starts)
        metadata["offline_gaps_ms"] = _confirmed_offline_gaps(rows_by_bucket, interval_ms, starts)


def _confirmed_offline_gaps(
    rows_by_bucket: dict[int, JSONDict], interval_ms: int, starts: list[int]
) -> list[JSONValue]:
    gaps: list[JSONValue] = []
    previous_bucket = None
    previous_last_observation = None
    for bucket, row in sorted(rows_by_bucket.items()):
        first_observation = row.get("first_metric_observed_at_ms")
        last_observation = row.get("last_metric_observed_at_ms")
        if not (is_strict_int(first_observation) and is_strict_int(last_observation)):
            continue
        if (
            previous_bucket is not None
            and previous_last_observation is not None
            and bucket - previous_bucket > interval_ms
            and bisect_right(starts, previous_last_observation)
            < bisect_right(starts, first_observation)
        ):
            gaps.append([previous_bucket, bucket])
        previous_bucket = bucket
        previous_last_observation = last_observation
    return gaps
