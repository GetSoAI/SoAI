"""SoAI - Transactional notification recipient authorization [backend/database/repositories/users/notification_recipients.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, TypeGuard

from core.notifications.notification_source_visibility import resolve_notification_excluded_sources
from core.serialization.json_parsing import parse_json_value
from core.state.human_account_actions import resolve_human_account_actions
from core.types.json import JSONDict, JSONValue
from core.users.user_id import is_strict_user_id
from database.core.query_execution import sync_fetch_one_as_dict
from database.repositories.users.user_listing_queries import sync_query_human_users
from database.repositories.users.user_sync_queries import sync_get_human_user_by_id

if TYPE_CHECKING:
    from database.core.sqlite_values import SQLiteValue

__all__ = ("sync_list_notification_recipient_user_ids", "sync_can_receive_notification")


def _read_notification_access_policy(connection: sqlite3.Connection) -> JSONValue:
    stored = sync_fetch_one_as_dict(
        connection.execute(
            "SELECT value FROM webui_system_settings WHERE key = 'access_policy_overrides'"
        )
    )
    raw_policy = stored.get("value") if stored is not None else None
    return parse_json_value(raw_policy) if isinstance(raw_policy, str) else None


def _source_is_visible(user: JSONDict, overrides: JSONValue, source: str) -> bool:
    return source not in resolve_notification_excluded_sources(
        granted_actions=resolve_human_account_actions(user, overrides)
    )


def sync_can_receive_notification(
    user_id: SQLiteValue, connection: sqlite3.Connection, source: str
) -> TypeGuard[int]:
    if not is_strict_user_id(user_id):
        return False
    user = sync_get_human_user_by_id(connection, user_id)
    return user is not None and _source_is_visible(
        user, _read_notification_access_policy(connection), source
    )


def sync_list_notification_recipient_user_ids(
    connection: sqlite3.Connection, source: str
) -> list[int]:
    overrides = _read_notification_access_policy(connection)
    recipients: list[int] = []
    for user in sync_query_human_users(connection):
        user_id = user.get("id")
        if is_strict_user_id(user_id) and _source_is_visible(user, overrides, source):
            recipients.append(user_id)
    return recipients
