"""SoAI - Preset SQL row reading and projection [backend/database/repositories/users/preset_rows.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import StateError, ValidationError
from core.presets.stored_projection import PresetStoredIntegrityError, project_stored_preset
from core.types.json import JSONDict
from database.core.query_execution import query_to_dicts
from database.core.row_materialization import sqlite_row_dict_to_json_dict
from database.repositories.row_formatting import format_row

if TYPE_CHECKING:
    from core.presets.catalog import PresetCatalog
    from core.presets.contracts import PresetListResult, PresetProjectedRecord

__all__ = (
    "list_preset_rows",
    "project_preset_row",
    "read_owned_preset_row",
)

_SELECT_FIELDS = """
    id, user_id, name, name_key, sections_json, revision,
    created_at_ms, modified_at_ms
"""


def project_preset_row(row: JSONDict, catalog: PresetCatalog) -> PresetProjectedRecord:
    try:
        return project_stored_preset(row, catalog)
    except (TypeError, ValueError) as exception:
        raise StateError("Preset row projection failed.") from exception


def read_owned_preset_row(
    conn: sqlite3.Connection,
    catalog: PresetCatalog,
    *,
    user_id: int,
    preset_id: str,
) -> JSONDict | None:
    row = conn.execute(
        f"""
        SELECT {_SELECT_FIELDS}
        FROM webui_presets
        WHERE id = ? AND user_id = ? AND scope = ?
        """,
        (preset_id, user_id, catalog.scope),
    ).fetchone()
    return format_row(dict(row)) if row is not None else None


async def list_preset_rows(
    database: aiosqlite.Connection,
    catalog: PresetCatalog,
    *,
    user_id: int,
) -> PresetListResult:
    rows = await query_to_dicts(
        database,
        f"""
        SELECT {_SELECT_FIELDS}
        FROM webui_presets
        WHERE user_id = ? AND scope = ?
        ORDER BY modified_at_ms DESC, name_key ASC, id ASC
        """,
        (user_id, catalog.scope),
    )
    presets: list[PresetProjectedRecord] = []
    structurally_invalid_count = 0
    for row in rows:
        try:
            presets.append(project_preset_row(sqlite_row_dict_to_json_dict(row), catalog))
        except (PresetStoredIntegrityError, StateError, ValidationError):
            structurally_invalid_count += 1
    return {
        "presets": presets,
        "structurally_invalid_count": structurally_invalid_count,
    }
