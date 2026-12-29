"""SoAI - Deadline-bounded Unicode Studio search in SQLite [backend/database/repositories/tasks/studio_search.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sqlite3
from functools import partial
from typing import TYPE_CHECKING

import aiosqlite

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exceptions import StateError, ValidationError
from core.media.image_descriptor_decoding import decode_image_operation
from core.media.image_request_errors import build_image_request_validation_error
from core.state.access import AccessAction
from core.state.errors import DatabaseTimeoutError
from core.state.human_account_actions import resolve_human_account_actions
from core.studio.account_access import STUDIO_READ_ACTIONS
from core.studio.history_search import STUDIO_IMAGE_SCOPE, fold_studio_search
from core.studio.submission import is_studio_task_id_for_user
from core.studio.title import normalize_studio_title
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.types.json import JSONDict, JSONValue
from core.users.user_id import require_strict_user_id
from core.validation.strict_numbers import require_int_in_range_strict
from database.core.query_execution import query_to_dicts
from database.core.read_transaction import run_read_transaction
from database.core.sqlite_progress import sqlite_progress_handler
from database.core.sqlite_values import SQLiteRowDict, SQLiteValue
from database.repositories.tasks.account_access import read_human_account_policy
from database.schema_scripts.unified_tasks import studio_image_history_predicate

if TYPE_CHECKING:
    from database.repositories.tasks.internal_protocols import (
        DatabaseTasksCoreAndSecretsOwnerProtocol,
    )

__all__ = (
    "query_studio_matches",
    "hydrate_studio_search_page",
    "read_studio_search_term",
    "studio_history_search_predicate",
    "studio_search_from",
    "studio_search_trigram_query",
)

_COMPACT_SEARCH = "studio_history_search AS search"
_FTS_SEARCH = """studio_history_search_fts
    CROSS JOIN studio_history_search AS search
        ON search.search_id = studio_history_search_fts.rowid"""


def _search_image_operation(value: JSONValue | bytes) -> JSONValue:
    if value is None or isinstance(value, bytes):
        return None
    try:
        return decode_image_operation(value)
    except ValidationError:
        return None


def studio_search_from(trigram: bool, *, visible_only: bool = False) -> str:
    if trigram:
        return _FTS_SEARCH
    if visible_only:
        return f"{_COMPACT_SEARCH} INDEXED BY idx_studio_history_search_visible"
    return f"{_COMPACT_SEARCH} INDEXED BY idx_studio_history_search_account"


def studio_search_trigram_query(user_id: int, term: str, *, global_search: bool) -> str | None:
    if len(term) < 3 or "\x00" in term:
        return None
    escaped = term.replace('"', '""')
    phrase = f'"{escaped}"'
    if global_search:
        operation = f'"{escaped.replace("_", " ")}"'
        matches = f"(title : {phrase} OR operation_key : {operation})"
    else:
        matches = f"{{title task_key model prompt translation}} : {phrase}"
    return f'owner_key : "u{user_id}u" AND {matches}'


def studio_history_search_predicate(*, exact_task_id: bool) -> str:
    if exact_task_id:
        return " AND unified_tasks.task_id = ?2"
    return """ AND (
        instr(search.title, ?2) > 0 OR instr(search.task_key, ?2) > 0
        OR instr(search.model, ?2) > 0 OR instr(search.prompt, ?2) > 0
        OR instr(search.translation, ?2) > 0
    )"""


def read_studio_search_term(
    query: str | None, *, history_user_id: int | None = None
) -> tuple[str, bool]:
    trimmed = query.strip() if query is not None else ""
    if history_user_id is not None and is_studio_task_id_for_user(trimmed, history_user_id):
        return trimmed, True
    if trimmed and not 2 <= len(trimmed) <= 50:
        raise build_image_request_validation_error(
            "Enter between 2 and 50 characters to search Studio, or use a full task ID in History.",
            param="q",
            reason="history_query_invalid",
        )
    return fold_studio_search(trimmed), False


async def query_studio_matches(
    connection: aiosqlite.Connection,
    query: str,
    params: tuple[SQLiteValue, ...],
    deadline: MonotonicDeadline,
) -> list[SQLiteRowDict]:
    if deadline.expired():
        raise DatabaseTimeoutError("Studio history search reached its deadline.")
    async with sqlite_progress_handler(
        connection, deadline.expired, 128, cleanup_message="Studio search cleanup failed."
    ):
        try:
            rows = await query_to_dicts(connection, query, params)
        except aiosqlite.OperationalError as exception:
            if exception.sqlite_errorcode == sqlite3.SQLITE_INTERRUPT and deadline.expired():
                raise DatabaseTimeoutError(
                    "Studio history search reached its deadline."
                ) from exception
            raise
        if deadline.expired():
            raise DatabaseTimeoutError("Studio history search reached its deadline.")
        return rows


async def hydrate_studio_search_page(
    connection: aiosqlite.Connection,
    select_sql: str,
    user_id: int,
    identities: list[SQLiteRowDict],
) -> list[SQLiteRowDict]:
    if not identities:
        return []
    keys = tuple(row["task_id"] for row in identities)
    placeholders = ", ".join("?" for _ in keys)
    rows = await query_to_dicts(
        connection,
        f"""{select_sql} FROM unified_tasks WHERE user_id = ?
            AND {studio_image_history_predicate()} AND task_id IN ({placeholders})""",
        (user_id, *keys),
    )
    by_id = {row["task_id"]: row for row in rows}
    if len(by_id) != len(identities) or any(
        identity["task_id"] not in by_id
        or by_id[identity["task_id"]]["created_at_ms"] != identity["created_at_ms"]
        for identity in identities
    ):
        raise StateError("Studio search index differs from its owning task records.")
    return [by_id[key] for key in keys]


async def _search(
    connection: aiosqlite.Connection,
    *,
    user_id: int,
    term: str,
    limit: int,
    deadline: MonotonicDeadline,
) -> list[JSONDict]:
    account, policy = await read_human_account_policy(connection, user_id)
    if account is None or not (STUDIO_READ_ACTIONS | {AccessAction.SEARCH_READ}).issubset(
        resolve_human_account_actions(account, policy)
    ):
        return []
    trigram_query = studio_search_trigram_query(user_id, term, global_search=True)
    source = studio_search_from(trigram_query is not None)
    match = " AND studio_history_search_fts MATCH ?" if trigram_query is not None else ""
    bindings: tuple[SQLiteValue, ...] = (
        (user_id, term, trigram_query, limit)
        if trigram_query is not None
        else (user_id, term, limit)
    )
    identities = await query_studio_matches(
        connection,
        f"""SELECT search.creation_id AS task_id, search.created_sort_ms AS created_at_ms,
                   search.operation
            FROM {source}
            WHERE search.account_user_id = ?
              AND search.scope = '{STUDIO_IMAGE_SCOPE}'
              AND (instr(search.title, ?2) > 0 OR instr(search.operation_key, replace(?2, '_', ' ')) > 0)
              {match}
            ORDER BY search.created_sort_ms DESC, search.creation_id DESC LIMIT ?""",
        bindings,
        deadline,
    )
    rows = await hydrate_studio_search_page(
        connection, "SELECT task_id, studio_title, created_at_ms", user_id, identities
    )
    return [
        {
            "task_id": row.get("task_id"),
            "title": normalize_studio_title(row.get("studio_title")),
            "created_at_ms": row.get("created_at_ms"),
            "operation": _search_image_operation(identity.get("operation")),
        }
        for row, identity in zip(rows, identities, strict=True)
    ]


async def search_owned_studio(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol, user_id: int, query: str, limit: int
) -> list[JSONDict]:
    require_strict_user_id(user_id)
    require_int_in_range_strict(
        limit,
        minimum=1,
        maximum=20,
        error_message="Global Studio search limit must be between 1 and 20.",
    )
    term, _ = read_studio_search_term(query)
    if not term:
        return []
    deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
    try:
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            return await self.core.reader.execute_read(
                run_read_transaction,
                partial(_search, user_id=user_id, term=term, limit=limit, deadline=deadline),
            )
    except TimeoutError as exception:
        raise DatabaseTimeoutError("Studio history search reached its deadline.") from exception
