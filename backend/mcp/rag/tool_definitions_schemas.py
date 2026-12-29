"""SoAI - MCP RAG tool schema builders [backend/mcp/rag/tool_definitions_schemas.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.mcp.schema import build_search_results_schema

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "build_fetch_result_properties",
    "build_ingest_limits_schema",
    "build_output_limits_schema",
    "build_rag_search_schema",
)


def build_rag_search_schema(*, include_retrieval_strategy: bool = False) -> JSONDict:
    extra_properties: JSONDict = {
        "reranking": {
            "type": "object",
            "properties": {
                "status": {"const": "degraded"},
                "code": {"type": "string"},
                "message": {"type": "string"},
                "trace_id": {"type": "string"},
            },
            "required": ["status", "code", "message"],
            "additionalProperties": False,
        },
    }
    if include_retrieval_strategy:
        extra_properties["retrieval_strategy"] = {"type": "string"}
    return build_search_results_schema(
        {
            "content": {"type": "string"},
            "similarity": {"type": "number"},
            "document_id": {"type": "string"},
            "chunk_index": {"type": "integer"},
            "source_type": {"type": "string"},
            "source_url": {"type": "string"},
        },
        extra_properties=extra_properties,
    )


def build_output_limits_schema() -> JSONDict:
    return {
        "type": "object",
        "properties": {
            "max_passage_chars": {"type": "integer"},
            "max_total_chars": {"type": "integer"},
            "truncated": {"type": "boolean"},
        },
    }


def build_ingest_limits_schema() -> JSONDict:
    return {
        "type": "object",
        "properties": {
            "original_chars": {"type": "integer"},
            "ingested_chars": {"type": "integer"},
            "max_content_chars": {"type": "integer"},
            "truncated": {"type": "boolean"},
        },
    }


def build_fetch_result_properties(
    *,
    immediate_context_schema: JSONDict,
    output_limits_schema: JSONDict,
    ingest_limits_schema: JSONDict,
) -> JSONDict:
    return {
        "chunks_created": {"type": "integer"},
        "processing_time_ms": {"type": "integer"},
        "fetched_content_type": {"type": "string"},
        "fetched_title": {"type": "string"},
        "fetched_source_url": {"type": "string"},
        "content": {"type": "string"},
        "content_type": {"type": "string"},
        "extract_mode": {"type": "string"},
        "truncated": {"type": "boolean"},
        "max_chars": {"type": "integer"},
        "length": {"type": "integer"},
        "raw_length": {"type": "integer"},
        "page_count": {"type": ["integer", "null"]},
        "immediate_context": immediate_context_schema,
        "output_limits": output_limits_schema,
        "ingest_limits": ingest_limits_schema,
    }
