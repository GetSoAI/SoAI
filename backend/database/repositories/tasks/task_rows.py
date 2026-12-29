"""SoAI - Unified task row materialization [backend/database/repositories/tasks/task_rows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.serialization.json_parsing import parse_strict_json
from core.tasks.metadata_json import parse_task_metadata
from database.core.json_codec import safe_json_deserialize
from database.repositories.row_formatting import format_row

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from database.core.sqlite_values import SQLiteRowDict

__all__ = ("format_unified_task_row",)


def format_unified_task_row(row: SQLiteRowDict | None) -> JSONDict | None:
    formatted = format_row(row)
    if formatted is None:
        return None
    raw_metadata = row.get("metadata") if row is not None else None
    task_type = row.get("task_type") if row is not None else None
    metadata_value = (
        parse_task_metadata(
            raw_metadata, task_type=task_type if isinstance(task_type, str) else None
        )
        if isinstance(raw_metadata, str)
        else safe_json_deserialize(raw_metadata, None)
    )
    formatted["metadata"] = metadata_value
    for field in ("result", "orchestration_state"):
        value = row.get(field) if row is not None else None
        if not isinstance(value, str):
            formatted[field] = safe_json_deserialize(value)
            continue
        try:
            formatted[field] = parse_strict_json(value, field=field)
        except ValueError as exception:
            raise ValidationError(f"Failed to parse {field} as JSON.") from exception
    return formatted
