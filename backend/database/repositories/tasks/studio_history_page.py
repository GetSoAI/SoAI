"""SoAI - Studio history page cursors, digests and superseded-original filtering [backend/database/repositories/tasks/studio_history_page.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from collections.abc import Callable

import aiosqlite

from core.concurrency.deadlines import MonotonicDeadline
from core.errors.exceptions import StateError
from core.serialization.json import serialize_json_compact_stable_strict
from core.studio.history_cursor import StudioHistoryCursor
from core.studio.history_filters import StudioHistoryFilters
from core.studio.history_search import STUDIO_IMAGE_SCOPE
from core.types.json import JSONDict, is_json_dict
from database.core.query_execution import query_one_to_dict, query_to_dicts
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
    coerce_required_nonempty_str_from_sqlite_row,
)
from database.core.sqlite_values import SQLiteRowDict, SQLiteValue
from database.repositories.tasks.studio_search import (
    hydrate_studio_search_page,
    query_studio_matches,
    studio_history_search_predicate,
    studio_search_from,
    studio_search_trigram_query,
)
from database.schema_scripts.unified_tasks import (
    STUDIO_TASK_HISTORY_INDEX,
    studio_image_history_predicate,
)

__all__ = (
    "history_query_digest",
    "STUDIO_CONVERSATION_ID_SQL",
    "read_studio_history_page",
)

_STUDIO_HISTORY_TOTAL_CAP = 1000
_STUDIO_HISTORY_SCAN_LIMIT = 200
_STUDIO_HISTORY_SCAN_CHUNK = 20
STUDIO_CONVERSATION_ID_SQL = """(SELECT id FROM webui_conversations
    WHERE id = CASE WHEN json_valid(unified_tasks.metadata)
        THEN json_extract(unified_tasks.metadata, '$.image_recipe.provenance.origin.conversation_id') END
    AND user_id = unified_tasks.user_id) AS studio_conversation_id"""


def history_query_digest(
    term: str, hide_upscaled_originals: bool, filters: StudioHistoryFilters | None = None
) -> str | None:
    if filters is not None and filters.is_filtered:
        canonical = serialize_json_compact_stable_strict(
            [term, hide_upscaled_originals, filters.operation, filters.status, filters.source]
        )
        return hashlib.sha256(canonical.encode()).hexdigest()
    if hide_upscaled_originals:
        canonical = serialize_json_compact_stable_strict([term, hide_upscaled_originals])
        return hashlib.sha256(canonical.encode()).hexdigest()
    return hashlib.sha256(term.encode()).hexdigest() if term else None


def _next_history_cursor(
    user_id: int,
    cursor: StudioHistoryCursor | None,
    first: SQLiteRowDict,
    last: SQLiteRowDict,
    query_digest: str | None,
) -> StudioHistoryCursor:
    high = (
        cursor
        if cursor is not None
        else StudioHistoryCursor(
            user_id,
            coerce_required_int_from_sqlite_row(first, "created_at_ms"),
            coerce_required_nonempty_str_from_sqlite_row(first, "task_id"),
            coerce_required_int_from_sqlite_row(first, "created_at_ms"),
            coerce_required_nonempty_str_from_sqlite_row(first, "task_id"),
        )
    )
    return StudioHistoryCursor(
        user_id,
        high.high_created_at_ms,
        high.high_task_id,
        coerce_required_int_from_sqlite_row(last, "created_at_ms"),
        coerce_required_nonempty_str_from_sqlite_row(last, "task_id"),
        query_digest,
    )


async def read_studio_history_total(
    connection: aiosqlite.Connection, user_id: int, *, hide_upscaled_originals: bool
) -> int:
    query = (
        f"""SELECT count(*) AS total FROM (
            SELECT 1 FROM studio_history_search INDEXED BY idx_studio_history_search_visible
            WHERE account_user_id = ? AND scope = '{STUDIO_IMAGE_SCOPE}' AND superseded = 0 LIMIT ?
        )"""
        if hide_upscaled_originals
        else f"""SELECT count(*) AS total FROM (
            SELECT 1 FROM unified_tasks INDEXED BY {STUDIO_TASK_HISTORY_INDEX}
            WHERE user_id = ? AND {studio_image_history_predicate()} LIMIT ?
        )"""
    )
    total = await query_one_to_dict(connection, query, (user_id, _STUDIO_HISTORY_TOTAL_CAP))
    if total is None:
        raise StateError("Studio history count is unavailable.")
    return coerce_required_int_from_sqlite_row(total, "total")


async def _read_history_identities(
    connection: aiosqlite.Connection,
    user_id: int,
    limit: int,
    cursor: StudioHistoryCursor | None,
    term: str,
    *,
    exact_task_id: bool,
    operation: str | None,
    hide_upscaled_originals: bool,
    deadline: MonotonicDeadline | None,
) -> tuple[list[SQLiteRowDict], bool]:
    params: list[SQLiteValue] = [user_id, term] if term else [user_id]
    needs_projection = not exact_task_id and (
        hide_upscaled_originals or bool(term) or operation is not None
    )
    trigram_query = (
        studio_search_trigram_query(user_id, term, global_search=False)
        if term and not exact_task_id
        else None
    )
    if needs_projection:
        source = studio_search_from(trigram_query is not None, visible_only=hide_upscaled_originals)
        owner = "search.account_user_id"
        created, identity = "search.created_sort_ms", "search.creation_id"
    else:
        source = "unified_tasks"
        owner = "unified_tasks.user_id"
        created, identity = "unified_tasks.created_at_ms", "unified_tasks.task_id"
    predicate = studio_history_search_predicate(exact_task_id=exact_task_id) if term else ""
    if trigram_query is not None:
        predicate += " AND studio_history_search_fts MATCH ?"
        params.append(trigram_query)
    if needs_projection:
        predicate += f" AND search.scope = '{STUDIO_IMAGE_SCOPE}'"
    projection_filters = ""
    if hide_upscaled_originals:
        projection_filters += " AND search.superseded = 0"
    if operation is not None:
        projection_filters += " AND search.operation = ?"
        params.append(operation)
    if exact_task_id and projection_filters:
        predicate += (
            " AND EXISTS (SELECT 1 FROM studio_history_search AS search "
            f"WHERE search.creation_id = unified_tasks.task_id{projection_filters})"
        )
    else:
        predicate += projection_filters
    continuation = ""
    if cursor is not None:
        continuation = (
            f" AND ({created}, {identity}) <= (?, ?) AND ({created}, {identity}) < (?, ?)"
        )
        params.extend(
            (
                cursor.high_created_at_ms,
                cursor.high_task_id,
                cursor.before_created_at_ms,
                cursor.before_task_id,
            )
        )
    canonical = "" if needs_projection else f" AND {studio_image_history_predicate()}"
    sql = (
        f"SELECT {identity} AS task_id, {created} AS created_at_ms FROM {source} WHERE {owner} = ?{canonical}"
        f"{predicate}{continuation} ORDER BY {created} DESC, {identity} DESC LIMIT ?"
    )
    bindings = (*params, limit + 1)
    identities = (
        await query_studio_matches(connection, sql, bindings, deadline)
        if deadline is not None
        else await query_to_dicts(connection, sql, bindings)
    )
    return identities[:limit], len(identities) > limit


async def _narrow_history_identities(
    connection: aiosqlite.Connection,
    identities: list[SQLiteRowDict],
    user_id: int,
    filters: StudioHistoryFilters,
) -> list[SQLiteRowDict]:
    if filters.status is None and filters.source is None:
        return identities
    source_sql = (
        """CASE WHEN json_valid(metadata) THEN
            json_extract(metadata, '$.image_recipe.provenance.origin.type') END"""
        if filters.source is not None
        else "NULL"
    )
    rows = await hydrate_studio_search_page(
        connection,
        f"SELECT task_id, created_at_ms, status, {source_sql} AS origin_type",
        user_id,
        identities,
    )
    return [
        identity
        for identity, row in zip(identities, rows, strict=True)
        if filters.could_match(row.get("status"), row.get("origin_type"))
    ]


async def _add_history_conversations(
    connection: aiosqlite.Connection,
    user_id: int,
    matches: list[tuple[SQLiteRowDict, JSONDict]],
) -> None:
    chat = [
        (identity, origin)
        for identity, task in matches
        if is_json_dict(origin := task.get("origin")) and origin.get("type") == "chat"
    ]
    if not chat:
        return
    rows = await hydrate_studio_search_page(
        connection,
        f"SELECT task_id, created_at_ms, {STUDIO_CONVERSATION_ID_SQL}",
        user_id,
        [identity for identity, _ in chat],
    )
    for (_, origin), row in zip(chat, rows, strict=True):
        origin["conversation_id"] = row.get("studio_conversation_id")


async def read_studio_history_page(
    connection: aiosqlite.Connection,
    user_id: int,
    limit: int,
    select_sql: str,
    cursor: StudioHistoryCursor | None,
    term: str,
    query_digest: str | None,
    *,
    exact_task_id: bool,
    hide_upscaled_originals: bool,
    filters: StudioHistoryFilters,
    deadline: MonotonicDeadline | None,
    project_row: Callable[[SQLiteRowDict], JSONDict],
) -> JSONDict:
    continuation = cursor
    matches: list[tuple[SQLiteRowDict, JSONDict]] = []
    remaining = _STUDIO_HISTORY_SCAN_LIMIT if filters.is_filtered else limit
    sparse_filters = filters.status is not None or filters.source is not None
    has_more = False
    while remaining > 0 and len(matches) < limit:
        chunk_size = min(
            remaining, _STUDIO_HISTORY_SCAN_CHUNK if sparse_filters else limit - len(matches)
        )
        identities, has_more = await _read_history_identities(
            connection,
            user_id,
            chunk_size,
            continuation,
            term,
            exact_task_id=exact_task_id,
            operation=filters.operation,
            hide_upscaled_originals=hide_upscaled_originals,
            deadline=deadline,
        )
        if not identities:
            break
        candidates = await _narrow_history_identities(connection, identities, user_id, filters)
        rows = await hydrate_studio_search_page(connection, select_sql, user_id, candidates)
        rows_by_id = {row["task_id"]: row for row in rows}
        inspected = 0
        for identity in identities:
            inspected += 1
            row = rows_by_id.get(identity["task_id"])
            if row is None:
                continue
            task = project_row(row)
            if filters.matches(task):
                matches.append((identity, task))
                if len(matches) == limit:
                    break
        remaining -= inspected
        has_more = has_more or inspected < len(identities)
        continuation = _next_history_cursor(
            user_id, continuation, identities[0], identities[inspected - 1], query_digest
        )
        if not has_more:
            break
    await _add_history_conversations(connection, user_id, matches)
    response: JSONDict = {
        "tasks": [task for _, task in matches],
        "next_cursor": continuation.encode() if has_more and continuation is not None else None,
    }
    if cursor is None and not term:
        response["total"] = await read_studio_history_total(
            connection, user_id, hide_upscaled_originals=hide_upscaled_originals
        )
    return response
