"""SoAI - Terminal assistant event persistence normalization [backend/database/repositories/users/message_streaming_assistant/terminal_event_normalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.serialization.json import serialize_json_compact_stable_strict
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict, is_json_dict
from core.validation.integers import is_non_negative_strict_int
from database.core.json_codec import safe_json_deserialize_required_object
from database.core.query_execution import QUERY_FETCH_BATCH_SIZE

if TYPE_CHECKING:
    from database.core.sqlite_values import SQLiteValue

__all__ = (
    "build_terminal_assistant_event_payload_json",
    "sync_normalize_terminal_assistant_events",
    "ActivityCompletions",
)

_TERMINAL_ACTIVITY_EVENT_TYPES = frozenset(
    (
        "loading_activity",
        "processing_activity",
        "wait_for_user_activity",
        "thinking_phase",
    ),
)
_RICH_ACTIVITY_EVENT_TYPES = frozenset(
    (
        "loading_activity",
        "processing_activity",
        "wait_for_user_activity",
    ),
)


class ActivityCompletions:
    def __init__(self) -> None:
        self._latest: dict[tuple[str, str, int], JSONDict] = {}

    def reconcile_earlier_snapshot(self, event_type: str, payload: JSONDict) -> bool:
        if event_type not in _TERMINAL_ACTIVITY_EVENT_TYPES:
            return False
        activity = payload.get(event_type)
        if not is_json_dict(activity):
            return False
        started = activity.get("started_at_ms")
        phase = activity.get("phase_id") if event_type == "thinking_phase" else event_type
        if not is_non_negative_strict_int(started) or not isinstance(phase, str) or not phase:
            return False
        key = (event_type, phase, started)
        completion = self._latest.get(key)
        if completion is None:
            if activity.get("status") in (
                "completed",
                "error",
                "cancelled",
            ) and is_non_negative_strict_int(activity.get("duration_ms")):
                self._latest[key] = activity
            return False
        if activity.get("status") not in ("running", "completed", "cancelled", "error"):
            return False
        changed = False
        for field in ("status", "duration_ms", "reason", "error_type"):
            if field in completion and activity.get(field) != completion[field]:
                activity[field] = completion[field]
                changed = True
            elif (
                field not in completion and field in activity and field in ("reason", "error_type")
            ):
                del activity[field]
                changed = True
        return changed

    def reconcile_serialized(self, event_type: str, payload_json: str) -> str:
        if event_type not in _TERMINAL_ACTIVITY_EVENT_TYPES:
            return payload_json
        payload = safe_json_deserialize_required_object(
            payload_json, error_message="Assistant activity must decode to an object."
        )
        if self.reconcile_earlier_snapshot(event_type, payload):
            return serialize_json_compact_stable_strict(payload)
        return payload_json


def _resolve_terminal_status(finish_reason: str | None) -> str:
    if finish_reason == "cancelled":
        return "cancelled"
    if finish_reason == "error":
        return "error"
    return "completed"


def _resolve_duration_ms(activity: JSONDict, now_ms: int) -> int:
    duration_value = activity.get("duration_ms")
    if (
        isinstance(duration_value, int)
        and not isinstance(duration_value, bool)
        and duration_value >= 0
    ):
        return duration_value
    started_at_ms = activity.get("started_at_ms")
    if (
        isinstance(started_at_ms, int)
        and not isinstance(started_at_ms, bool)
        and started_at_ms >= 0
    ):
        return max(0, now_ms - started_at_ms)
    return 0


def _normalize_activity_payload(
    *,
    payload: JSONDict,
    event_type: str,
    terminal_status: str,
    terminal_reason: str | None,
    now_ms: int,
) -> bool:
    activity_value = payload.get(event_type)
    if not is_json_dict(activity_value):
        return False
    if activity_value.get("status") != "running":
        return False
    activity_value["status"] = terminal_status
    activity_value["duration_ms"] = _resolve_duration_ms(activity_value, now_ms)
    if event_type in _RICH_ACTIVITY_EVENT_TYPES and terminal_status != "completed":
        activity_value["reason"] = terminal_reason or terminal_status
        activity_value["error_type"] = terminal_status
    return True


def _normalize_event_payload(
    *,
    payload_json: SQLiteValue,
    event_type: str,
    terminal_status: str,
    terminal_reason: str | None,
    now_ms: int,
) -> str | None:
    payload = safe_json_deserialize_required_object(
        payload_json,
        error_message="Assistant terminal activity payload_json must decode to an object.",
    )
    changed = _normalize_activity_payload(
        payload=payload,
        event_type=event_type,
        terminal_status=terminal_status,
        terminal_reason=terminal_reason,
        now_ms=now_ms,
    )
    if not changed:
        return None
    return serialize_json_compact_stable_strict(payload)


def build_terminal_assistant_event_payload_json(
    *,
    event_type: str,
    payload_json: str,
    finish_reason: str | None,
    terminal_reason: str | None,
    now_ms: int,
) -> str:
    if event_type not in _TERMINAL_ACTIVITY_EVENT_TYPES:
        return payload_json
    normalized_payload_json = _normalize_event_payload(
        payload_json=payload_json,
        event_type=event_type,
        terminal_status=_resolve_terminal_status(finish_reason),
        terminal_reason=terminal_reason,
        now_ms=now_ms,
    )
    return payload_json if normalized_payload_json is None else normalized_payload_json


def sync_normalize_terminal_assistant_events(
    conn: sqlite3.Connection,
    *,
    conv_id: str,
    assistant_at_ms: int,
    finish_reason: str | None,
    terminal_reason: str | None,
) -> None:
    now_ms = epoch_ms()
    rows: list[tuple[SQLiteValue, str, SQLiteValue]] = []
    cursor = conn.execute(
        (
            "SELECT sequence, event_type, payload_json "
            "FROM webui_assistant_message_events "
            "WHERE conv_id = ? AND assistant_at_ms = ? "
            "ORDER BY sequence ASC"
        ),
        (conv_id, assistant_at_ms),
    )
    try:
        try:
            while batch := cursor.fetchmany(QUERY_FETCH_BATCH_SIZE):
                try:
                    rows.extend(
                        (sequence, event_type, payload_json)
                        for sequence, event_type, payload_json in batch
                        if isinstance(event_type, str)
                        and event_type in _TERMINAL_ACTIVITY_EVENT_TYPES
                    )
                finally:
                    batch.clear()
        finally:
            cursor.close()

        def update(sequence: SQLiteValue, normalized_payload_json: str) -> None:
            conn.execute(
                (
                    "UPDATE webui_assistant_message_events "
                    "SET payload_json = ? "
                    "WHERE conv_id = ? AND assistant_at_ms = ? AND sequence = ?"
                ),
                (normalized_payload_json, conv_id, assistant_at_ms, sequence),
            )

        normalized: list[tuple[SQLiteValue, str, str]] = []
        for sequence, event_type, payload_json in rows:
            if not isinstance(payload_json, str):
                raise ValidationError("Assistant terminal activity payload_json must be text.")
            normalized_payload_json = build_terminal_assistant_event_payload_json(
                payload_json=payload_json,
                event_type=event_type,
                finish_reason=finish_reason,
                terminal_reason=terminal_reason,
                now_ms=now_ms,
            )
            normalized.append((sequence, event_type, normalized_payload_json))
            if normalized_payload_json != payload_json:
                update(sequence, normalized_payload_json)
        completions = ActivityCompletions()
        for sequence, event_type, payload_json in reversed(normalized):
            reconciled = completions.reconcile_serialized(event_type, payload_json)
            if reconciled != payload_json:
                update(sequence, reconciled)
    finally:
        rows.clear()
