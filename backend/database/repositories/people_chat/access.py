"""SoAI - Snapshot authorization for People [backend/database/repositories/people_chat/access.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import NotFoundError, SecurityError, StateError
from core.people_chat.identity import InactivePeopleSession
from core.state.access import AccessAction
from core.state.human_account_actions import resolve_human_role_actions
from core.timing.epoch import epoch_ms
from database.core.query_execution import query_one_to_dict, sync_fetch_one_as_dict
from database.core.sqlite_numbers import coerce_required_int_from_sqlite_row
from database.repositories.tasks.account_access import decode_account_policy
from database.repositories.users.webui_session_queries import ACTIVE_SESSION_SQL

if TYPE_CHECKING:
    from core.people_chat.identity import PeopleSession
    from database.core.sqlite_values import SQLiteRowDict

_REQUIRED = frozenset({AccessAction.AUTH_COOKIE, AccessAction.PEOPLE_CHAT})


def unavailable() -> NotFoundError:
    return NotFoundError("People conversation unavailable.")


def _session_policy_sql() -> str:
    return f"""
    SELECT actor.is_admin, settings.value, directory.revision
    FROM ({ACTIVE_SESSION_SQL}) actor
    JOIN people_directory directory ON directory.singleton = 1
    LEFT JOIN webui_system_settings settings ON settings.key = 'access_policy_overrides'
"""


@dataclass(frozen=True, slots=True)
class PeopleAccess:
    viewer_id: int
    directory_revision: int
    eligible_roles: tuple[int, ...]
    notification_roles: tuple[int, ...]
    notifications: bool


def _authorize(session: PeopleSession, row: SQLiteRowDict | None) -> PeopleAccess:
    if row is None:
        raise InactivePeopleSession("WebUI session is no longer active.")
    roles = resolve_human_role_actions(decode_account_policy(row["value"]))
    eligible = tuple(int(role) for role, actions in roles.items() if _REQUIRED <= actions)
    actor_role = coerce_required_int_from_sqlite_row(row, "is_admin")
    if actor_role not in (0, 1):
        raise StateError("Invalid human account role.")
    if actor_role not in eligible:
        raise SecurityError("People chat is unavailable.")
    return PeopleAccess(
        session.user_id,
        coerce_required_int_from_sqlite_row(row, "revision"),
        eligible,
        tuple(role for role in eligible if AccessAction.NOTIFICATIONS in roles[bool(role)]),
        AccessAction.NOTIFICATIONS in roles[bool(actor_role)],
    )


def _parameters(session: PeopleSession) -> tuple[str, int, str, int]:
    return session.jti, session.user_id, session.username, epoch_ms()


def authorize_write(connection: sqlite3.Connection, session: PeopleSession) -> PeopleAccess:
    return _authorize(
        session,
        sync_fetch_one_as_dict(connection.execute(_session_policy_sql(), _parameters(session))),
    )


async def authorize_read(connection: aiosqlite.Connection, session: PeopleSession) -> PeopleAccess:
    return _authorize(
        session, await query_one_to_dict(connection, _session_policy_sql(), _parameters(session))
    )


__all__ = ("PeopleAccess", "authorize_write", "authorize_read", "unavailable")
