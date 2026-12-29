"""SoAI - RAG document status count projection [backend/database/repositories/files/rag_count_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from database.core.sqlite_numbers import coerce_non_negative_int_from_sqlite_numberish
from database.core.sqlite_values import SQLiteRow

__all__ = ("RAG_DOCUMENT_COUNT_FIELDS", "parse_rag_count_row")

RAG_DOCUMENT_COUNT_FIELDS = """
             COUNT(*) AS document_count,
             SUM(CASE WHEN document.status = 'queued' THEN 1 ELSE 0 END) AS queued,
             SUM(CASE WHEN document.status = 'fetching' THEN 1 ELSE 0 END) AS fetching,
             SUM(CASE WHEN document.status = 'parsing' THEN 1 ELSE 0 END) AS parsing,
             SUM(CASE WHEN document.status = 'chunking' THEN 1 ELSE 0 END) AS chunking,
             SUM(CASE WHEN document.status = 'embedding' THEN 1 ELSE 0 END) AS embedding,
             SUM(CASE WHEN document.status = 'completed' THEN 1 ELSE 0 END) AS completed,
             SUM(CASE WHEN document.status = 'error' THEN 1 ELSE 0 END) AS error
"""


def parse_rag_count_row(row: SQLiteRow) -> dict[str, int]:
    return {
        "document_count": coerce_non_negative_int_from_sqlite_numberish(row.get("document_count")),
        "chunk_count": coerce_non_negative_int_from_sqlite_numberish(row.get("chunk_count")),
        "queued": coerce_non_negative_int_from_sqlite_numberish(row.get("queued")),
        "fetching": coerce_non_negative_int_from_sqlite_numberish(row.get("fetching")),
        "parsing": coerce_non_negative_int_from_sqlite_numberish(row.get("parsing")),
        "chunking": coerce_non_negative_int_from_sqlite_numberish(row.get("chunking")),
        "embedding": coerce_non_negative_int_from_sqlite_numberish(row.get("embedding")),
        "completed": coerce_non_negative_int_from_sqlite_numberish(row.get("completed")),
        "error": coerce_non_negative_int_from_sqlite_numberish(row.get("error")),
    }
