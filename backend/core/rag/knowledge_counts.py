"""SoAI - RAG count interpretation [backend/core/rag/knowledge_counts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.types.json import JSONDict
from core.validation.integers import is_strict_int

__all__ = ("read_knowledge_count", "count_processing_knowledge_documents")


def read_knowledge_count(counts: JSONDict, key: str) -> int:
    value = counts.get(key)
    return int(value) if is_strict_int(value) else 0


def count_processing_knowledge_documents(counts: JSONDict) -> int:
    return sum(
        read_knowledge_count(counts, key)
        for key in ("fetching", "parsing", "chunking", "embedding")
    )
