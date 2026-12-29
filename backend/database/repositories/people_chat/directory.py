"""SoAI - Bounded human recipient lookup [backend/database/repositories/people_chat/directory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import ConflictError, ValidationError
from core.people_chat.queries import PEOPLE_PAGE_SIZE
from core.runtime.boot_id import get_boot_id
from core.users.username import is_username_prefix, require_canonical_username
from database.core.query_execution import query_to_dicts
from database.core.row_materialization import sqlite_row_dicts_to_json_dicts
from database.core.sqlite_numbers import coerce_required_nonempty_str_from_sqlite_row
from database.repositories.people_chat.access import authorize_read

if TYPE_CHECKING:
    from core.people_chat.identity import DirectoryCursor, PeopleSession
    from core.types.json import JSONDict


async def query_people(
    connection: aiosqlite.Connection,
    session: PeopleSession,
    prefix: str,
    cursor: DirectoryCursor | None,
) -> JSONDict:
    access = await authorize_read(connection, session)
    if not is_username_prefix(prefix):
        raise ValidationError("Invalid username prefix.")
    normalized = prefix.lower()
    boot_id = get_boot_id()
    after = ""
    if cursor:
        after = require_canonical_username(cursor.after)
        if (
            cursor.prefix != normalized
            or not after.startswith(normalized)
            or cursor.viewer_id != access.viewer_id
            or cursor.boot_id != boot_id
            or cursor.revision != access.directory_revision
        ):
            raise ConflictError("Restart the People search.")
    rows = await query_to_dicts(
        connection,
        """SELECT id, username FROM webui_users
           WHERE username >= ? AND username < ? AND username > ?
           AND account_type = 'human' AND id != ? AND is_admin IN (?, ?)
           ORDER BY username LIMIT ?""",
        (
            normalized,
            f"{normalized}\x7f",
            after,
            access.viewer_id,
            access.eligible_roles[0],
            access.eligible_roles[-1],
            PEOPLE_PAGE_SIZE + 1,
        ),
    )
    more = len(rows) > PEOPLE_PAGE_SIZE
    if more:
        rows.pop()
    return {
        "boot_id": boot_id,
        "revision": access.directory_revision,
        "people": list(sqlite_row_dicts_to_json_dicts(rows)),
        "after": (
            coerce_required_nonempty_str_from_sqlite_row(rows[-1], "username") if more else None
        ),
    }


__all__ = ("query_people",)
