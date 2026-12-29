"""SoAI - Manual compaction logical message index resolution [backend/database/repositories/users/manual_compaction_message_index.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    import sqlite3

    from database.core.sqlite_values import SQLiteValue

__all__ = (
    "CANONICAL_COMPACTION_ASSISTANT_SQL",
    "compaction_message_count_query",
    "require_compaction_assistant_id",
    "require_compaction_message_index",
    "sync_resolve_manual_compaction_message_index",
)

CANONICAL_COMPACTION_ASSISTANT_SQL = """
    SELECT id
    FROM webui_messages
    WHERE conv_id = ?
      AND role = 'assistant'
      AND created_at_ms = ?
      AND assistant_turn_at_ms = created_at_ms
      AND model_variant_index = 0
    ORDER BY id ASC
    LIMIT 1
"""

_COMPACTION_MESSAGE_COUNT_SQL = """
    SELECT COUNT(*) AS message_index
    FROM webui_messages
    WHERE conv_id = ?
      AND message_type = 'chat'
      AND role != 'system'
      AND (role != 'assistant' OR model_variant_index = 0)
"""


def compaction_message_count_query(
    conv_id: str, before: tuple[int, int] | None
) -> tuple[str, tuple[SQLiteValue, ...]]:
    if before is None:
        return _COMPACTION_MESSAGE_COUNT_SQL, (conv_id,)
    timestamp, message_id = before
    return (
        f"{_COMPACTION_MESSAGE_COUNT_SQL} AND (created_at_ms < ? OR (created_at_ms = ? AND id < ?))",
        (conv_id, timestamp, timestamp, message_id),
    )


def require_compaction_assistant_id(value: SQLiteValue, *, found: bool) -> int:
    if not found:
        raise ValidationError("Compaction assistant message target could not be resolved.")
    if not is_strict_int(value) or value < 0:
        raise ValidationError("Compaction assistant message id is invalid.")
    return int(value)


def require_compaction_message_index(value: SQLiteValue) -> int:
    if not is_strict_int(value) or value < 0:
        raise ValidationError("Compaction message index is invalid.")
    return int(value)


def sync_resolve_manual_compaction_message_index(
    conn: sqlite3.Connection, *, conv_id: str, assistant_at_ms: int
) -> int:
    assistant = conn.execute(
        CANONICAL_COMPACTION_ASSISTANT_SQL, (conv_id, assistant_at_ms)
    ).fetchone()
    assistant_id = require_compaction_assistant_id(
        assistant[0] if assistant is not None else None, found=assistant is not None
    )
    sql, params = compaction_message_count_query(conv_id, (assistant_at_ms, assistant_id))
    row = conn.execute(sql, params).fetchone()
    return 0 if row is None else require_compaction_message_index(row[0])
