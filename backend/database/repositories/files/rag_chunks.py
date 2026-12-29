"""SoAI - Database RAG chunk operations [backend/database/repositories/files/rag_chunks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import aiosqlite

from core.errors.exceptions import StateError
from core.files.database_types import RAGChunkRecord, RAGConversationChunkPreview
from core.serialization.json import serialize_json_compact_stable_strict
from core.timing.epoch import epoch_ms
from core.validation.coercion import coerce_int_strict
from core.validation.requirements import coerce_optional_int
from database.core.query_execution import query_one_to_dict, query_to_dicts
from database.core.sqlite_numbers import (
    coerce_required_int_from_sqlite_row,
)
from database.repositories.files.rag_count_projection import (
    RAG_DOCUMENT_COUNT_FIELDS,
    parse_rag_count_row,
)
from database.repositories.files.record_parsing import (
    parse_rag_chunk_record,
    parse_rag_conversation_chunk_preview,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from database.core.sqlite_values import SQLiteValue

__all__ = (
    "get_rag_chunk_by_id_query",
    "get_rag_chunks_by_ids_completed_query",
    "get_rag_chunks_for_conversation_query",
    "get_rag_chunks_for_conversation_page_query",
    "get_rag_chunks_for_document_query",
    "get_rag_chunks_for_document_cleanup_query",
    "get_rag_chunks_for_document_page_query",
    "get_rag_counts_for_conversation_query",
    "get_rag_completed_chunk_count_query",
    "sync_create_rag_chunks",
    "sync_replace_rag_chunks_for_job",
)


def sync_create_rag_chunks(
    conn: sqlite3.Connection,
    chunks: list[JSONDict],
) -> None:
    now = epoch_ms()
    params: list[tuple[SQLiteValue, ...]] = []
    for chunk in chunks:
        metadata = chunk.get("metadata")
        params.append(
            (
                str(chunk.get("id") or ""),
                str(chunk.get("document_id") or ""),
                coerce_int_strict(chunk.get("chunk_index")),
                str(chunk.get("content") or ""),
                str(chunk.get("content_hash") or ""),
                coerce_optional_int(chunk.get("token_count")),
                coerce_optional_int(chunk.get("start_char")),
                coerce_optional_int(chunk.get("end_char")),
                (
                    serialize_json_compact_stable_strict(metadata)
                    if isinstance(metadata, dict)
                    else None
                ),
                now,
            ),
        )
    conn.executemany(
        """INSERT INTO rag_chunks (
            id, document_id, chunk_index, content, content_hash, token_count,
            start_char, end_char, metadata, created_at_ms
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        params,
    )


def sync_replace_rag_chunks_for_job(
    conn: sqlite3.Connection,
    job_id: str,
    lease_token: str,
    document_id: str,
    chunks: list[JSONDict],
) -> bool:
    now = epoch_ms()
    row = conn.execute(
        """
        SELECT 1
        FROM rag_processing_jobs
        WHERE job_id = ? AND document_id = ? AND lease_token = ? AND status = 'running'
          AND lease_expires_at_ms IS NOT NULL AND lease_expires_at_ms >= ?
        LIMIT 1
        """,
        (job_id, document_id, lease_token, now),
    ).fetchone()
    if row is None:
        return False
    conn.execute("DELETE FROM rag_chunks WHERE document_id = ?", (document_id,))
    sync_create_rag_chunks(conn, chunks)
    return True


async def get_rag_chunks_for_document_query(
    database: aiosqlite.Connection,
    document_id: str,
) -> list[RAGChunkRecord]:
    rows = await query_to_dicts(
        database,
        """SELECT c.id, c.document_id, c.chunk_index, c.content, c.content_hash,
           c.token_count, c.start_char, c.end_char, c.metadata, c.created_at_ms
           FROM rag_chunks c
           JOIN rag_documents d ON c.document_id = d.id
           WHERE c.document_id = ? AND d.status = 'completed'
           ORDER BY c.chunk_index ASC""",
        (document_id,),
    )
    return [parse_rag_chunk_record(row) for row in rows]


async def get_rag_chunks_for_document_cleanup_query(
    database: aiosqlite.Connection,
    document_id: str,
) -> list[RAGChunkRecord]:
    rows = await query_to_dicts(
        database,
        """SELECT id, document_id, chunk_index, content, content_hash, token_count,
           start_char, end_char, metadata, created_at_ms
           FROM rag_chunks WHERE document_id = ? ORDER BY chunk_index ASC""",
        (document_id,),
    )
    return [parse_rag_chunk_record(row) for row in rows]


async def get_rag_chunks_for_document_page_query(
    database: aiosqlite.Connection,
    document_id: str,
    *,
    after_chunk_index: int | None,
    limit: int,
) -> list[RAGChunkRecord]:
    params: list[SQLiteValue] = [document_id]
    after_clause = ""
    if after_chunk_index is not None:
        after_clause = "AND c.chunk_index > ?"
        params.append(after_chunk_index)
    params.append(max(1, int(limit)))
    rows = await query_to_dicts(
        database,
        f"""SELECT c.id, c.document_id, c.chunk_index, c.content, c.content_hash,
           c.token_count, c.start_char, c.end_char, c.metadata, c.created_at_ms
           FROM rag_chunks c
           JOIN rag_documents d ON c.document_id = d.id
           WHERE c.document_id = ? AND d.status = 'completed' {after_clause}
           ORDER BY c.chunk_index ASC
           LIMIT ?""",
        tuple(params),
    )
    return [parse_rag_chunk_record(row) for row in rows]


async def get_rag_chunk_by_id_query(
    database: aiosqlite.Connection,
    chunk_id: str,
) -> RAGChunkRecord | None:
    rows = await query_to_dicts(
        database,
        """SELECT c.id, c.document_id, c.chunk_index, c.content, c.content_hash,
           c.token_count, c.start_char, c.end_char, c.metadata, c.created_at_ms
           FROM rag_chunks c
           JOIN rag_documents d ON c.document_id = d.id
           WHERE c.id = ? AND d.status = 'completed'""",
        (chunk_id,),
    )
    if not rows:
        return None
    return parse_rag_chunk_record(rows[0])


async def get_rag_chunks_by_ids_completed_query(
    database: aiosqlite.Connection,
    chunk_ids: list[str],
) -> list[RAGChunkRecord]:
    if not chunk_ids:
        return []
    placeholders = ",".join("?" for _ in chunk_ids)
    rows = await query_to_dicts(
        database,
        f"""SELECT c.id, c.document_id, c.chunk_index, c.content, c.content_hash,
           c.token_count, c.start_char, c.end_char, c.metadata, c.created_at_ms
           FROM rag_chunks c
           JOIN rag_documents d ON c.document_id = d.id
           WHERE c.id IN ({placeholders}) AND d.status = 'completed'""",
        tuple(chunk_ids),
    )
    return [parse_rag_chunk_record(row) for row in rows]


async def get_rag_chunks_for_conversation_query(
    database: aiosqlite.Connection,
    conv_id: str,
) -> list[RAGConversationChunkPreview]:
    rows = await query_to_dicts(
        database,
        """SELECT c.id, c.document_id, c.chunk_index, c.content, c.token_count,
           c.start_char, c.end_char
           FROM rag_chunks c
           JOIN rag_documents d ON c.document_id = d.id
           WHERE d.conv_id = ? AND d.status = 'completed'
           ORDER BY d.created_at_ms DESC, c.document_id ASC, c.chunk_index ASC""",
        (conv_id,),
    )
    return [parse_rag_conversation_chunk_preview(row) for row in rows]


async def get_rag_chunks_for_conversation_page_query(
    database: aiosqlite.Connection,
    conv_id: str,
    *,
    after_document_id: str | None,
    after_chunk_index: int | None,
    limit: int,
) -> list[RAGConversationChunkPreview]:
    params: list[SQLiteValue] = [conv_id]
    after_clause = ""
    if after_document_id is not None and after_chunk_index is not None:
        after_clause = "AND (c.document_id > ? OR (c.document_id = ? AND c.chunk_index > ?))"
        params.extend((after_document_id, after_document_id, after_chunk_index))
    params.append(max(1, int(limit)))
    rows = await query_to_dicts(
        database,
        f"""SELECT c.id, c.document_id, c.chunk_index, c.content, c.token_count,
           c.start_char, c.end_char
           FROM rag_chunks c
           JOIN rag_documents d ON c.document_id = d.id
           WHERE d.conv_id = ? AND d.status = 'completed' {after_clause}
           ORDER BY c.document_id ASC, c.chunk_index ASC
           LIMIT ?""",
        tuple(params),
    )
    return [parse_rag_conversation_chunk_preview(row) for row in rows]


_COMPLETED_RAG_CHUNK_COUNT_SQL = """
    SELECT COUNT(*) AS chunk_count
      FROM rag_chunks c
      JOIN rag_documents d ON c.document_id = d.id
     WHERE d.conv_id = ? AND d.status = 'completed'
"""


async def get_rag_completed_chunk_count_query(database: aiosqlite.Connection, conv_id: str) -> int:
    row = await query_one_to_dict(database, _COMPLETED_RAG_CHUNK_COUNT_SQL, (conv_id,))
    if row is None:
        raise StateError("Completed RAG chunk count query returned no row.")
    return coerce_required_int_from_sqlite_row(row, "chunk_count")


async def get_rag_counts_for_conversation_query(
    database: aiosqlite.Connection,
    conv_id: str,
) -> dict[str, int]:
    rows = await query_to_dicts(
        database,
        f"""SELECT
             {RAG_DOCUMENT_COUNT_FIELDS},
             ({_COMPLETED_RAG_CHUNK_COUNT_SQL}) AS chunk_count
           FROM rag_documents document
           WHERE document.conv_id = ?""",
        (conv_id, conv_id),
    )
    return parse_rag_count_row(rows[0] if rows else {})
