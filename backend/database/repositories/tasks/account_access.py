"""SoAI - Transactional task account policy reads [backend/database/repositories/tasks/account_access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3

import aiosqlite

from core.errors.exceptions import StateError
from core.serialization.json_parsing import parse_json_value
from core.types.json import JSONDict, JSONValue
from database.core.query_execution import query_one_to_dict, sync_fetch_one_as_dict
from database.core.sqlite_values import SQLiteValue
from database.repositories.users.user_row_normalization import normalize_user_row
from database.repositories.users.user_sync_queries import sync_get_human_user_by_id

__all__ = ("decode_account_policy", "load_human_account_policy", "read_human_account_policy")


def load_human_account_policy(
    connection: sqlite3.Connection, user_id: int
) -> tuple[JSONDict | None, JSONValue]:
    user = sync_get_human_user_by_id(connection, user_id)
    settings = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT value FROM webui_system_settings WHERE key = ?", ("access_policy_overrides",)
        )
    )
    raw = settings.get("value") if settings else None
    return user, decode_account_policy(raw)


def decode_account_policy(raw: SQLiteValue) -> JSONValue:
    if raw is not None and not isinstance(raw, str):
        raise StateError("Stored human account policy requires canonical JSON.")
    return parse_json_value(raw, reject_duplicate_keys=True) if raw is not None else None


async def read_human_account_policy(
    connection: aiosqlite.Connection, user_id: int
) -> tuple[JSONDict | None, JSONValue]:
    row = await query_one_to_dict(
        connection,
        """SELECT webui_users.*, webui_system_settings.value AS account_access_policy
        FROM webui_users LEFT JOIN webui_system_settings ON webui_system_settings.key = 'access_policy_overrides'
        WHERE webui_users.id = ? AND webui_users.account_type = 'human'""",
        (user_id,),
    )
    raw = row.pop("account_access_policy", None) if row else None
    return normalize_user_row(row), decode_account_policy(raw)
